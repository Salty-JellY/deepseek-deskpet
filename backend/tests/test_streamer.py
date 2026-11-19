"""下行节流器单测：节奏、预缓冲、取消。

背景：设备解码队列只有 20 包（400ms），满队列时静默丢包
（firmware/main/audio/audio_service.cc:612 + application.cc:556）。
"""
import asyncio

import pytest

from app.streamer import DEFAULT_BURST_PACKETS, DEFAULT_FRAME_MS, PacedSender


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.mark.asyncio
async def test_burst_then_paced():
    clock = FakeClock()
    sent_times: list[float] = []

    async def send(_packet: bytes) -> None:
        sent_times.append(clock.now)

    packets = [b"p"] * 60  # 60 包 = 1200ms
    sender = PacedSender(send=send, frame_ms=20, burst_packets=10, clock=clock, sleep=clock.sleep)
    count = await sender.run(packets)

    assert count == 60
    # 前 10 包在 t=0 连发（不等待）
    assert sent_times[:10] == [0.0] * 10
    # 之后每 20ms 一包
    for i in range(10, 60):
        assert sent_times[i] == pytest.approx((i - 10 + 1) * 0.02)
    # 总时长 ≈ (60-10)*20ms = 1.0s（预缓冲那 200ms 不额外等待）
    assert clock.now == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_no_drift_on_long_stream():
    """绝对时刻排包：长流下累计漂移应为 0（不是每包 sleep 累积）。"""
    clock = FakeClock()

    async def send(_packet: bytes) -> None:
        return None

    sender = PacedSender(send=send, frame_ms=20, burst_packets=5, clock=clock, sleep=clock.sleep)
    await sender.run([b"p"] * 500)  # 10 秒
    assert clock.now == pytest.approx((500 - 5) * 0.02)


@pytest.mark.asyncio
async def test_cancel_stops_sending():
    clock = FakeClock()
    cancel = asyncio.Event()
    sent = 0

    async def send(_packet: bytes) -> None:
        nonlocal sent
        sent += 1
        if sent == 12:
            cancel.set()

    sender = PacedSender(
        send=send, frame_ms=20, burst_packets=5, cancel=cancel, clock=clock, sleep=clock.sleep
    )
    count = await sender.run([b"p"] * 100)
    assert sender.cancelled is True
    assert count == 12
    assert sent == 12


@pytest.mark.asyncio
async def test_queue_budget_never_exceeded():
    """模拟设备队列：消费速率 = 1 包/20ms，发送侧队列深度必须远低于 20 包上限。

    设备侧模型按"时间流逝"消费（而不是按 sleep 次数），才等价于真实的解码线程。
    """
    clock = FakeClock()
    depth = {"now": 0, "max": 0}
    drained_until = {"t": 0.0}

    def drain() -> None:
        # 每 20ms 消费 1 包
        while drained_until["t"] + 0.02 <= clock.now + 1e-9:
            drained_until["t"] += 0.02
            depth["now"] = max(0, depth["now"] - 1)

    async def send(_packet: bytes) -> None:
        drain()
        depth["now"] += 1
        depth["max"] = max(depth["max"], depth["now"])

    sender = PacedSender(send=send, frame_ms=20, burst_packets=10, clock=clock, sleep=clock.sleep)
    await sender.run([b"p"] * 200)  # 4 秒

    assert depth["max"] <= DEFAULT_BURST_PACKETS, f"queue depth peaked at {depth['max']}"
    assert depth["max"] < 20, "would overflow device decode queue (20 packets)"


def test_defaults_match_device_budget():
    assert DEFAULT_FRAME_MS == 20
    # 设备队列 20 包；预缓冲必须留出抖动余量
    assert 2 <= DEFAULT_BURST_PACKETS <= 15
