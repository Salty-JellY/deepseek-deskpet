"""有限的短期对话，仅在后端内存保存，不是长期记忆或业务真源。"""
from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field
from threading import RLock
from typing import Callable

MAX_TURNS = 6
MAX_CHARS = 6000
IDLE_TTL_S = 10 * 60
MAX_DEVICES = 16


@dataclass
class _Conversation:
    turns: list[tuple[str, str]] = field(default_factory=list)
    updated_at: float = 0.0


class ConversationMemory:
    """按设备隔离，整轮淘汰，限制轮数/字符数/闲置时间/设备总数。"""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._devices: OrderedDict[str, _Conversation] = OrderedDict()
        self._lock = RLock()

    def _expire(self, now: float) -> None:
        for device, value in list(self._devices.items()):
            if now - value.updated_at >= IDLE_TTL_S:
                del self._devices[device]

    def history(self, device_id: str) -> list[dict[str, str]]:
        with self._lock:
            self._expire(self._clock())
            value = self._devices.get(device_id)
            if value is None:
                return []
            # 返回独立消息；调用方不能修改存储的轮次。
            return [
                message
                for user, assistant in value.turns
                for message in (
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": assistant},
                )
            ]

    def remember(self, device_id: str, user: str, assistant: str) -> None:
        if not user.strip() or not assistant.strip() or len(user) + len(assistant) > MAX_CHARS:
            return
        with self._lock:
            now = self._clock()
            self._expire(now)
            value = self._devices.pop(device_id, _Conversation())
            value.turns.append((user, assistant))
            value.updated_at = now
            while len(value.turns) > MAX_TURNS or sum(len(u) + len(a) for u, a in value.turns) > MAX_CHARS:
                value.turns.pop(0)
            self._devices[device_id] = value
            while len(self._devices) > MAX_DEVICES:
                self._devices.popitem(last=False)

    def clear(self, device_id: str) -> None:
        with self._lock:
            self._devices.pop(device_id, None)


conversations = ConversationMemory()
