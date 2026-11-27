"""下行取消不复活旧轮次；新录音独占新的取消位（ADR-012）。"""
import asyncio
from types import SimpleNamespace

import pytest

from app import protocol, ws as ws_module


class FakeWs:
    def __init__(self):
        self.json_messages = []
        self.binary = []

    async def send_json(self, payload):
        self.json_messages.append(payload)

    async def send_bytes(self, payload):
        self.binary.append(payload)


def _session():
    # 只需要 speak_packets 用到的字段
    return SimpleNamespace(
        device_id="dev-test",
        cancel_event=asyncio.Event(),
    )


@pytest.mark.asyncio
async def test_speak_packets_never_revives_cancelled_round():
    session = _session()
    session.cancel_event.set()
    fake = FakeWs()
    packets = [b"\x01" * 40] * 5

    sent = await ws_module.speak_packets(fake, session, packets)

    assert sent == 0
    assert fake.binary == []
    assert fake.json_messages == []


@pytest.mark.asyncio
async def test_new_recording_has_fresh_cancel_event_and_can_speak():
    session = ws_module.AudioSession("fresh-round", "sid", 3)
    old_cancel = session.cancel_event
    old_cancel.set()
    await ws_module._handle_json(None, session, {"type": "listen", "state": "start"})
    assert session.cancel_event is not old_cancel
    fake = FakeWs()
    assert await ws_module.speak_packets(fake, session, [b"opus"] * 2) == 2
    assert [msg["state"] for msg in fake.json_messages] == ["start", "stop"]
    assert old_cancel.is_set()


@pytest.mark.asyncio
async def test_speak_packets_still_cancellable_midway():
    session = _session()
    fake = FakeWs()
    packets = [b"\x02" * 40] * 40

    async def cancel_soon():
        await asyncio.sleep(0.02)
        session.cancel_event.set()

    task = asyncio.create_task(cancel_soon())
    sent = await ws_module.speak_packets(fake, session, packets)
    await task

    assert sent < len(packets), "播放中途被取消应停止下发"
