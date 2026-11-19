"""对运行中的后端做端到端冒烟：/health、音频通道握手、控制通道快照+心跳。

用法（后端已监听 8000）：backend\\.venv\\Scripts\\python.exe backend\\checks\\live_smoke.py
"""
import asyncio
import json
import sys

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS_BASE = "ws://127.0.0.1:8000"

DEVICE_HELLO = {
    "type": "hello",
    "version": 3,
    "features": {"mcp": True},
    "transport": "websocket",
    "audio_params": {"format": "opus", "sample_rate": 16000, "channels": 1, "frame_duration": 60},
}


def v3_frame(payload: bytes, ftype: int = 0) -> bytes:
    import struct

    return struct.pack(">BBH", ftype, 0, len(payload)) + payload


async def main() -> int:
    failures = []

    async with httpx.AsyncClient(timeout=5.0) as client:
        health = await client.get(f"{BASE}/health")
        print("/health ->", health.status_code, health.json())
        if health.status_code != 200 or health.json()["status"] != "ok":
            failures.append("health")

    # 音频通道
    async with websockets.connect(f"{WS_BASE}/ws?device_id=smoke-dev") as ws:
        await ws.send(json.dumps(DEVICE_HELLO))
        hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        print("audio hello ->", hello)
        if hello.get("transport") != "websocket":
            failures.append("audio transport")
        if hello["audio_params"]["sample_rate"] != 24000 or hello["audio_params"]["frame_duration"] != 20:
            failures.append("audio params (expect 24000/20)")

        await ws.send(json.dumps({"type": "listen", "state": "start", "mode": "manual"}))
        for _ in range(3):
            await ws.send(v3_frame(b"\x01" * 60))
        await ws.send(json.dumps({"type": "listen", "state": "stop"}))
        start = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        stop = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        print("tts ->", start, stop)
        if start.get("state") != "start" or stop.get("state") != "stop":
            failures.append("tts state machine")

    # 控制通道
    async with websockets.connect(f"{WS_BASE}/api/v1/device/ctrl?device_id=smoke-dev") as ws:
        await ws.send(json.dumps({
            "type": "hello", "fw": "0.1.0", "board": "ws216",
            "caps": ["ui", "ptt"], "tz": "Asia/Shanghai",
        }))
        snapshots = [json.loads(await asyncio.wait_for(ws.recv(), timeout=5)) for _ in range(5)]
        print("ctrl snapshot ->", [m["type"] for m in snapshots])
        expected = ["ui.prompt", "ui.todo", "ui.calendar", "ui.weather", "alarm.sync"]
        if [m["type"] for m in snapshots] != expected:
            failures.append("ctrl snapshot order/content")

        await ws.send(json.dumps({"type": "ping", "ts": 123}))
        pong = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        print("ctrl ping ->", pong)
        if pong != {"type": "pong", "ts": 123}:
            failures.append("ctrl pong")

    print("\nRESULT:", "PASS" if not failures else "FAIL " + ", ".join(failures))
    return 0 if not failures else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
