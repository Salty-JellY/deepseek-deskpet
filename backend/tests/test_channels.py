"""T3 验收：两条通道能连、握手契约正确、心跳与快照按 ADR-002 工作。"""
import pytest
from fastapi.testclient import TestClient

from app.main import app

DEVICE_HELLO = {
    "type": "hello",
    "version": 3,
    "features": {"mcp": True},
    "transport": "websocket",
    "audio_params": {"format": "opus", "sample_rate": 16000, "channels": 1, "frame_duration": 60},
}


@pytest.fixture()
def client(monkeypatch):
    """传输层测试：把 pipeline 换成"只走 tts 状态机"的替身。

    真正的编排逻辑由 tests/test_pipeline.py 覆盖；这里只验证 WS 协议与握手。
    """
    import app.ws as ws_mod

    async def fake_pipeline(ws, session):
        await ws.send_json({"type": "tts", "state": "start"})
        await ws.send_json({"type": "tts", "state": "stop"})

    monkeypatch.setattr(ws_mod, "_run_pipeline", fake_pipeline)
    with TestClient(app) as c:
        yield c


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "dafeiyu-deskpet-backend"
    assert body["auth_enabled"] is False  # 测试环境关鉴权


def test_audio_handshake(client):
    with client.websocket_connect("/ws?device_id=dev1") as ws:
        ws.send_json(DEVICE_HELLO)
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["transport"] == "websocket"
        # 决策 (a)：下行 24k / 20ms
        assert hello["audio_params"]["sample_rate"] == 24000
        assert hello["audio_params"]["frame_duration"] == 20
        assert hello["session_id"]


def test_audio_listen_cycle(client):
    with client.websocket_connect("/ws?device_id=dev1") as ws:
        ws.send_json(DEVICE_HELLO)
        ws.receive_json()
        ws.send_json({"type": "listen", "state": "start", "mode": "manual"})
        # 两个上行 Opus 包（v3 帧）
        from app import protocol

        ws.send_bytes(protocol.build_audio_frame(b"\x01" * 40))
        ws.send_bytes(protocol.build_audio_frame(b"\x02" * 40))
        ws.send_json({"type": "listen", "state": "stop"})
        start = ws.receive_json()
        stop = ws.receive_json()
        assert start == {"type": "tts", "state": "start"}
        assert stop == {"type": "tts", "state": "stop"}


def test_audio_rejects_missing_device_id(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()


def test_ctrl_snapshot_and_ping(client):
    with client.websocket_connect("/api/v1/device/ctrl?device_id=dev1") as ws:
        ws.send_json({"type": "hello", "fw": "0.1.0", "board": "ws216", "caps": ["ui", "ptt"], "tz": "Asia/Shanghai"})
        types = [ws.receive_json()["type"] for _ in range(5)]
        assert types == ["ui.prompt", "ui.todo", "ui.calendar", "ui.weather", "alarm.sync"]

        ws.send_json({"type": "ping", "ts": 99})
        pong = ws.receive_json()
        assert pong == {"type": "pong", "ts": 99}

        ws.send_json({"type": "state", "battery": 88, "charging": False, "rssi": -55, "screen": "home"})
        # 状态上报后可通过调试接口看到
        resp = client.get("/api/v1/devices")
        assert "dev1" in resp.json()["online"]
        assert resp.json()["state"]["dev1"]["battery"] == 88


def test_ctrl_requires_hello_first(client):
    with client.websocket_connect("/api/v1/device/ctrl?device_id=dev2") as ws:
        ws.send_json({"type": "ping", "ts": 1})
        # 第一条不是 hello → 服务端回 error 并断开
        msg = ws.receive_json()
        assert msg["type"] == "error"
def test_audio_accepts_device_id_from_header(client):
    """上游固件不带查询参数，用 Device-Id 请求头标识设备（真机实测 2026-11-21）。"""
    with client.websocket_connect("/ws", headers={"Device-Id": "44:bd:8d:79:b2:08"}) as ws:
        ws.send_json(DEVICE_HELLO)
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["session_id"]
        assert hello["audio_params"]["sample_rate"] == 24000

def test_ctrl_todo_set_writes_truth_and_pushes_ui(client):
    """设备双击勾选 → 控制通道 todo.set → 真源更新 + 推回 ui.todo（勾选不被快照冲掉）。"""
    from app import todos

    device = "dev-ctrl-todo"
    item = todos.add(device, "买牛奶", "2026-11-21T18:30:00+08:00")
    with client.websocket_connect(
        f"/api/v1/device/ctrl?device_id={device}"
    ) as ws:
        ws.send_json({"type": "hello", "fw": "test", "board": "b", "caps": ["todo"], "tz": "Asia/Shanghai"})
        # 首屏快照
        for _ in range(5):
            ws.receive_json()
        ws.send_json({"type": "todo.set", "id": item["id"], "done": True})
        pushed = []
        for _ in range(4):
            msg = ws.receive_json()
            pushed.append(msg)
            if msg["type"] == "ui.todo":
                break
        ui_todo = next(m for m in pushed if m["type"] == "ui.todo")
        row = next(r for r in ui_todo["items"] if r["id"] == item["id"])
        assert row["done"] is True, "服务端真源必须已勾选"
    assert todos.get(device, item["id"])["done"] == 1


def test_ctrl_todo_set_rejects_bad_payload(client):
    device = "dev-ctrl-bad"
    with client.websocket_connect(f"/api/v1/device/ctrl?device_id={device}") as ws:
        ws.send_json({"type": "hello", "fw": "t", "board": "b", "caps": [], "tz": "Asia/Shanghai"})
        for _ in range(5):
            ws.receive_json()
        ws.send_json({"type": "todo.set", "id": "oops", "done": "yes"})
        # 不应崩溃；连接仍可用（发 ping 能收到 pong）
        ws.send_json({"type": "ping", "ts": 7})
        pong = ws.receive_json()
        assert pong["type"] == "pong"