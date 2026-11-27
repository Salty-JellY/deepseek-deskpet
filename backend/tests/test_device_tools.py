import asyncio
import json

import pytest

from app import device_tools as d, ws
from app.tool_contracts import DeviceSet, Empty


class Device:
    def __init__(self):
        self.rpc = d.McpClient(self, supported=True)
        self.calls = []
        self.tools = list(d.ALLOWED)
        self.volume = 40
        self.brightness = 60
        self.silent = False
        self.error = False
        self.false_ack = False
        self.last_message = None

    async def send_json(self, message):
        self.last_message = message
        p = message["payload"]
        self.calls.append((p["method"], p["params"]))
        if self.silent:
            return
        if p["method"] == "initialize":
            result = {"capabilities": {"tools": {}}}
        elif p["method"] == "tools/list":
            result = {"tools": [{"name": name} for name in self.tools]}
        else:
            name, args = p["params"]["name"], p["params"]["arguments"]
            if name == d.STATUS:
                value = {"audio_speaker": {"volume": self.volume}, "screen": {"brightness": self.brightness}, "battery": {"level": 85}}
            else:
                if name == d.VOLUME:
                    self.volume = args["volume"]
                else:
                    self.brightness = args["brightness"]
                value = not self.false_ack
            result = {"isError": False, "content": [{"type": "text", "text": json.dumps(value)}]}
        response = {"jsonrpc": "2.0", "id": p["id"], "result": result}
        if self.error:
            response["error"] = {"code": -32603}
        self.rpc.receive(response)

    def session(self):
        return ws.AudioUtterance(device_id="mcp-test", session_id="s", protocol_version=3, mcp=self.rpc)


@pytest.mark.asyncio
async def test_status_and_relative_volume_use_device_state_and_real_receipt():
    dev = Device()
    result = await d.execute("device_status", Empty(), dev.session())
    assert "音量40" in result["reply"] and "亮度60" in result["reply"]
    result = await d.execute("device_volume", DeviceSet(delta=10), dev.session())
    assert result["changed"] == 1 and "50" in result["reply"] and dev.volume == 50
    assert len([c for c in dev.calls if c[0] == "initialize"]) == 1
    assert dev.calls[-2][1]["name"] == d.STATUS and dev.calls[-1][1]["name"] == d.VOLUME


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args,expected", [
    ("device_volume", DeviceSet(value=100), 80),
    ("device_volume", DeviceSet(delta=-100), 0),
    ("device_brightness", DeviceSet(value=0), 10),
    ("device_brightness", DeviceSet(delta=90), 100),
])
async def test_control_range_limits_are_enforced(name, args, expected):
    dev = Device()
    result = await d.execute(name, args, dev.session())
    assert "允许范围" in result["reply"]
    assert (dev.volume if name == "device_volume" else dev.brightness) == expected


@pytest.mark.asyncio
async def test_missing_capability_false_receipt_and_unknown_tools_never_report_success():
    dev = Device()
    dev.tools = [d.STATUS, "self.reboot"]
    with pytest.raises(ValueError, match="没有提供"):
        await d.execute("device_volume", DeviceSet(value=60), dev.session())
    assert dev.volume == 40
    with pytest.raises(ValueError):
        await dev.rpc.call("self.reboot", {})
    dev = Device()
    dev.false_ack = True
    with pytest.raises(ValueError, match="没有确认"):
        await d.execute("device_volume", DeviceSet(value=60), dev.session())


@pytest.mark.asyncio
async def test_timeout_does_not_retry_and_late_reply_does_not_resolve_next(monkeypatch):
    dev = Device()
    dev.silent = True
    monkeypatch.setattr(d, "REQUEST_TIMEOUT", .02)
    with pytest.raises(ValueError, match="超时"):
        await dev.rpc.request("tools/call", {})
    assert len(dev.calls) == 1 and dev.rpc.pending is None
    task = asyncio.create_task(dev.rpc.request("tools/list", {}))
    await asyncio.sleep(0)
    dev.rpc.receive({"jsonrpc": "2.0", "id": 1, "result": {"old": True}})
    assert not task.done()
    dev.rpc.receive({"jsonrpc": "2.0", "id": 2, "result": {"tools": []}})
    assert await task == {"tools": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["cancel", "disconnect"])
async def test_owned_request_cleanup(mode):
    dev = Device()
    dev.silent = True
    task = asyncio.create_task(dev.rpc.request("tools/list", {}))
    await asyncio.sleep(0)
    with pytest.raises(ValueError, match="上一条"):
        await dev.rpc.request("tools/list", {})
    if mode == "cancel":
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        dev.rpc.close()
        with pytest.raises(ValueError, match="断开"):
            await task
    assert dev.rpc.pending is None


@pytest.mark.asyncio
async def test_audio_receiver_routes_mcp_without_starting_or_modifying_recording():
    dev = Device()
    dev.silent = True
    session = ws.AudioSession(device_id="test", session_id="s", protocol_version=3, mcp=dev.rpc)
    task = asyncio.create_task(dev.rpc.request("tools/list", {}))
    await asyncio.sleep(0)
    await ws._handle_json(dev, session, {"type": "mcp", "payload": {"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}})
    assert await task == {"tools": []}
    assert not session.listening and session.speaking_task is None


@pytest.mark.asyncio
async def test_cancelled_round_never_sends_setting():
    dev = Device()
    session = dev.session()
    session.cancel_event.set()
    with pytest.raises(asyncio.CancelledError):
        await d.execute("device_volume", DeviceSet(delta=10), session)
    assert dev.volume == 40


@pytest.mark.asyncio
async def test_false_or_malformed_status_cannot_be_used_as_zero():
    dev = Device()
    dev.volume = False
    with pytest.raises(ValueError, match="当前数值"):
        await d.execute("device_volume", DeviceSet(delta=10), dev.session())
    dev = Device()
    dev.error = True
    with pytest.raises(ValueError, match="拒绝"):
        await dev.rpc.discover()


@pytest.mark.asyncio
async def test_full_audio_receive_loop_handles_mcp_requests_while_pipeline_waits(monkeypatch):
    from app import pipeline, protocol

    completed = asyncio.Event()
    outcome = []

    class Socket:
        query_params = {"device_id": "mcp-loop-test"}
        headers = {}

        def __init__(self):
            self.incoming = asyncio.Queue()
            self.methods = []
            self.volume = 40
            for message in [
                {"text": json.dumps({"type": "listen", "state": "start"})},
                {"bytes": protocol.build_audio_frame(b"audio")},
                {"text": json.dumps({"type": "listen", "state": "stop"})},
            ]:
                self.incoming.put_nowait(message)

        async def accept(self):
            pass

        async def receive_text(self):
            return json.dumps({"type": "hello", "version": 3, "features": {"mcp": True}, "transport": "websocket", "audio_params": {}})

        async def receive(self):
            return await self.incoming.get()

        async def send_json(self, msg):
            if msg["type"] != "mcp":
                return
            payload = msg["payload"]
            self.methods.append(payload["method"])
            if payload["method"] == "initialize":
                result = {"capabilities": {"tools": {}}}
            elif payload["method"] == "tools/list":
                result = {"tools": [{"name": name} for name in d.ALLOWED]}
            else:
                if payload["params"]["name"] == d.STATUS:
                    value = {"audio_speaker": {"volume": self.volume}}
                else:
                    self.volume = payload["params"]["arguments"]["volume"]
                    value = True
                result = {"isError": False, "content": [{"type": "text", "text": json.dumps(value)}]}
            self.incoming.put_nowait({"text": json.dumps({"type": "mcp", "payload": {"jsonrpc": "2.0", "id": payload["id"], "result": result}})})

    async def process(socket, utterance):
        outcome.append(await d.execute("device_volume", DeviceSet(delta=10), utterance))
        completed.set()
        return pipeline.UtteranceResult()

    monkeypatch.setattr(pipeline, "handle_utterance", process)
    socket = Socket()
    handler = asyncio.create_task(ws.handle_audio(socket))
    await asyncio.wait_for(completed.wait(), 1)
    socket.incoming.put_nowait({"type": "websocket.disconnect"})
    await asyncio.wait_for(handler, 1)
    assert socket.volume == 50 and outcome[0]["changed"] == 1
    assert socket.methods == ["initialize", "tools/list", "tools/call", "tools/call"]


@pytest.mark.asyncio
async def test_discovery_rejects_malformed_capabilities_and_repeated_cursor():
    dev = Device()
    async def malformed(method, params):
        return {"capabilities": []}
    dev.rpc.request = malformed
    with pytest.raises(ValueError, match="没有提供"):
        await dev.rpc.discover()

    async def repeated(method, params):
        if method == "initialize":
            return {"capabilities": {"tools": {}}}
        return {"tools": [{"name": []}], "nextCursor": "same"}
    dev.rpc.request = repeated
    with pytest.raises(ValueError, match="分页无效"):
        await dev.rpc.discover()
