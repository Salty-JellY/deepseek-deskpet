"""连接注册表：控制通道的推送目标 + 当前在线状态。

一个设备可以有：
  - 0..1 条控制通道（常连；重连时旧连接先被顶掉）
  - 0..1 条音频通道（PTT 期间才有）

这里是纯内存状态，进程重启即丢；真源永远在 SQLite / 设备 NVS。
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


def now_local_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


@dataclass
class DeviceState:
    device_id: str
    battery: int | None = None
    charging: bool | None = None
    rssi: int | None = None
    screen: str | None = None
    fw: str | None = None
    board: str | None = None
    caps: list[str] = field(default_factory=list)
    last_seen: str = field(default_factory=now_local_iso)


class Hub:
    """进程内连接表。所有方法都是线程/协程安全的（用锁串行化注册表变更）。"""

    def __init__(self) -> None:
        self._controls: dict[str, WebSocket] = {}
        self._devices: dict[str, DeviceState] = {}
        self._lock = asyncio.Lock()

    # ---------------- 控制通道 ----------------
    async def register_control(self, device_id: str, ws: WebSocket) -> None:
        async with self._lock:
            old = self._controls.get(device_id)
            self._controls[device_id] = ws
        if old is not None and old is not ws:
            logger.info("device %s: replacing previous control channel", device_id)
            try:
                await old.close(code=4000, reason="replaced by new connection")
            except RuntimeError:
                pass

    async def unregister_control(self, device_id: str, ws: WebSocket) -> None:
        async with self._lock:
            if self._controls.get(device_id) is ws:
                self._controls.pop(device_id, None)

    def control_online(self, device_id: str) -> bool:
        return device_id in self._controls

    def control_socket(self, device_id: str):
        return self._controls.get(device_id)

    async def send_control(self, device_id: str, message: dict[str, Any]) -> bool:
        """给设备的控制通道发一条 JSON；不在线返回 False（不排队）。"""
        ws = self._controls.get(device_id)
        if ws is None:
            return False
        try:
            await ws.send_json(message)
            return True
        except (RuntimeError, ConnectionError) as exc:
            logger.warning("device %s: control send failed: %s", device_id, exc)
            await self.unregister_control(device_id, ws)
            return False

    # ---------------- 设备状态 ----------------
    async def touch(self, device_id: str, **fields: Any) -> DeviceState:
        async with self._lock:
            state = self._devices.setdefault(device_id, DeviceState(device_id=device_id))
            for key, value in fields.items():
                if hasattr(state, key) and value is not None:
                    setattr(state, key, value)
            state.last_seen = now_local_iso()
            return state

    def snapshot_state(self, device_id: str) -> DeviceState | None:
        return self._devices.get(device_id)

    def online_devices(self) -> list[str]:
        return sorted(self._controls)


hub = Hub()
