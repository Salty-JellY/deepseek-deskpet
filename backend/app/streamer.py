"""下行音频节流器：按设备真实消费速率发 Opus 包。

为什么必须节流（2026-11-18 核对固件源码）：
  - 设备 `MAX_DECODE_PACKETS_IN_QUEUE = 1200 / OPUS_FRAME_DURATION_MS`
    = 1200/60 = **20 包**（编译期常量，按"包"计数，不按毫秒）。
  - 下行改 20ms/包后，20 包只等于 **400ms** 抖动缓冲；播放队列另只有 2 包（40ms）。
  - `application.cc:556` 调用 `PushPacketToDecodeQueue(packet)`，默认 `wait=false`，
    队列满时**静默丢包**（不是阻塞）→ 一次性灌 3 秒音频会直接丢一半。
对应验收：T2「20ms 下行连续 30s 无欠载」；回退方案见 docs/adr/README.md H10。
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

DEFAULT_FRAME_MS = 20
DEFAULT_BURST_PACKETS = 10   # 200ms 预缓冲：留给 WiFi 抖动，仍远低于 400ms 上限


@dataclass
class PacedSender:
    """把一批包按 frame_ms 的节奏推给设备。

    节奏：先连发 burst_packets 个（建立 ~200ms 缓冲），之后每 frame_ms 发一个。
    用绝对时刻（t0 + i*interval）排出包，避免逐包 sleep 累积漂移。
    """

    send: Callable[[bytes], Awaitable[None]]
    frame_ms: int = DEFAULT_FRAME_MS
    burst_packets: int = DEFAULT_BURST_PACKETS
    cancel: asyncio.Event | None = None
    # 便于单测注入
    clock: Callable[[], float] = field(default=time.monotonic)
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)

    sent: int = 0
    cancelled: bool = False
    start_ts: float | None = None
    _deadline: float = 0.0

    async def run(self, packets: Iterable[bytes]) -> int:
        """发送全部包，返回实际发出数量。被取消时提前返回。"""
        interval = self.frame_ms / 1000.0
        self.start_ts = self.clock()
        self._deadline = self.start_ts
        self.sent = 0
        self.cancelled = False
        burst = max(0, self.burst_packets)

        for index, packet in enumerate(packets):
            if self._is_cancelled():
                self.cancelled = True
                break
            if index >= burst:
                # 第 index 个包的发送时刻 = 起点 + (index - burst + 1) * interval
                self._deadline += interval
                wait = self._deadline - self.clock()
                if wait > 0:
                    await self.sleep(wait)
                if self._is_cancelled():
                    self.cancelled = True
                    break
            await self.send(packet)
            self.sent += 1

        elapsed = self.clock() - self.start_ts
        logger.info(
            "downlink paced: sent=%d frame_ms=%d burst=%d elapsed=%.2fs",
            self.sent,
            self.frame_ms,
            burst,
            elapsed,
        )
        return self.sent

    def _is_cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    @property
    def expected_ms(self) -> int:
        return self.sent * self.frame_ms
