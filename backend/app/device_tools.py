"""只桥接固件现有的三个 MCP 工具；连接拥有请求，回执才能确认结果。"""
from __future__ import annotations

import asyncio
import json
import logging

logger = logging.getLogger(__name__)
STATUS = "self.get_device_status"
VOLUME = "self.audio_speaker.set_volume"
BRIGHTNESS = "self.screen.set_brightness"
ALLOWED = frozenset((STATUS, VOLUME, BRIGHTNESS))
REQUEST_TIMEOUT = 5.0


class McpClient:
    def __init__(self, ws, *, supported: bool):
        self.ws = ws
        self.supported = supported
        self.closed = False
        self.sequence = 0
        self.pending: tuple[int, asyncio.Future] | None = None
        self.available: set[str] | None = None
        self.device_id = ""

    def receive(self, payload) -> None:
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            return
        response_id = payload.get("id")
        if (type(response_id) is not int or self.pending is None
                or self.pending[0] != response_id or self.pending[1].done()):
            return
        if len(json.dumps(payload)) > 32768:
            self.pending[1].set_exception(ValueError("设备回执过大，未确认结果"))
        else:
            self.pending[1].set_result(payload)

    def close(self) -> None:
        self.closed = True
        if self.pending and not self.pending[1].done():
            self.pending[1].set_exception(ValueError("设备连接已断开，执行结果未确认"))

    async def request(self, method: str, params: dict) -> dict:
        if self.closed or not self.supported:
            raise ValueError("当前设备未连接或未声明MCP能力，没有执行")
        if self.pending is not None:
            raise ValueError("设备正在处理上一条指令，请稍后再试")
        self.sequence += 1
        request_id = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending = request_id, future
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                await self.ws.send_json({"type": "mcp", "payload": {
                    "jsonrpc": "2.0", "id": request_id, "method": method, "params": params,
                }})
                response = await future
            if "error" in response or not isinstance(response.get("result"), dict):
                raise ValueError("设备拒绝了指令，未确认执行成功")
            return response["result"]
        except TimeoutError as exc:
            raise ValueError("设备回执超时，结果未确认；没有自动重试") from exc
        except (ConnectionError, RuntimeError) as exc:
            raise ValueError("设备通信中断，结果未确认") from exc
        finally:
            if not future.done():
                future.cancel()
            self.pending = None

    async def discover(self) -> set[str]:
        if self.available is not None:
            return self.available
        result = await self.request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "dafeiyu-backend", "version": "1"},
        })
        capabilities = result.get("capabilities")
        if not isinstance(capabilities, dict) or not isinstance(capabilities.get("tools"), dict):
            raise ValueError("设备没有提供工具能力")
        names, seen = set(), set()
        cursor = None
        for _ in range(4):
            page = await self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools = page.get("tools")
            if not isinstance(tools, list) or len(tools) > 64:
                raise ValueError("设备工具清单无效")
            names.update(item["name"] for item in tools if isinstance(item, dict)
                         and isinstance(item.get("name"), str) and item["name"] in ALLOWED)
            cursor = page.get("nextCursor")
            if not cursor:
                self.available = names
                return names
            if not isinstance(cursor, str) or len(cursor) > 160 or cursor in seen:
                raise ValueError("设备工具分页无效")
            seen.add(cursor)
        raise ValueError("设备工具分页超过限制，没有执行")

    async def call(self, name: str, arguments: dict):
        if name not in ALLOWED or name not in await self.discover():
            raise ValueError("当前设备没有提供这项控制能力，没有执行")
        result = await self.request("tools/call", {"name": name, "arguments": arguments})
        content = result.get("content")
        if result.get("isError") is not False or not isinstance(content, list) or len(content) != 1:
            raise ValueError("设备返回失败或无效回执，结果未确认")
        item = content[0]
        if not isinstance(item, dict) or item.get("type") != "text" or not isinstance(item.get("text"), str):
            raise ValueError("设备回执格式无效，结果未确认")
        try:
            value = json.loads(item["text"])
        except ValueError as exc:
            raise ValueError("设备回执数据无效，结果未确认") from exc
        logger.info("device tool receipt: device=%s id=%s name=%s valid=True", self.device_id, self.sequence, name)
        return value


def _number(state: dict, group: str, key: str) -> int | None:
    data = state.get(group)
    value = data.get(key) if isinstance(data, dict) else None
    return value if type(value) is int and 0 <= value <= 100 else None


async def execute(name: str, args, session) -> dict:
    rpc = getattr(session, "mcp", None)
    if rpc is None:
        raise ValueError("当前音频连接没有设备控制能力，没有执行")
    if session.cancel_event.is_set():
        raise asyncio.CancelledError
    # Lazy discovery adds no handshake traffic to ordinary conversations.
    async with asyncio.timeout(25):
        state = await rpc.call(STATUS, {})
        if not isinstance(state, dict):
            raise ValueError("设备状态格式无效，没有执行设置")
        volume = _number(state, "audio_speaker", "volume")
        brightness = _number(state, "screen", "brightness")
        if name == "device_status":
            parts = []
            if volume is not None:
                parts.append(f"音量{volume}")
            if brightness is not None:
                parts.append(f"亮度{brightness}")
            battery = _number(state, "battery", "level")
            if battery is not None:
                parts.append(f"电量百分之{battery}")
            return {"changed": 0, "reply": "设备当前" + "，".join(parts) + "。" if parts else "设备没有提供可用的音量、亮度或电量数据。"}
        is_volume = name == "device_volume"
        current = volume if is_volume else brightness
        if current is None:
            raise ValueError("设备未返回当前数值，没有执行设置")
        requested = args.value if args.value is not None else current + args.delta
        low, high = (0, 80) if is_volume else (10, 100)
        target = max(low, min(high, requested))
        label, key, tool = ("音量", "volume", VOLUME) if is_volume else ("亮度", "brightness", BRIGHTNESS)
        if target == current:
            return {"changed": 0, "reply": f"当前{label}已是{target}，无需调整。"}
        if session.cancel_event.is_set():
            raise asyncio.CancelledError
        ack = await rpc.call(tool, {key: target})
        if ack is not True:
            raise ValueError("设备没有确认设置成功，请查询当前状态")
        suffix = f"，已按允许范围{low}到{high}限制" if target != requested else ""
        return {"changed": 1, "reply": f"设备已确认{label}设为{target}{suffix}。"}
