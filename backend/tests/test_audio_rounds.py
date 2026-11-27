"""音频轮次生命周期回归：重复消息、跨轮隔离、取消与断线回收。"""
import asyncio
import json

import pytest

from app import pipeline, protocol, ws as audio


START = {"type": "listen", "state": "start", "mode": "manual"}
STOP = {"type": "listen", "state": "stop"}


def session():
    return audio.AudioSession("round-test", "sid", 3)


@pytest.mark.asyncio
async def test_duplicate_stop_runs_pipeline_once(monkeypatch):
    calls = []

    async def process(ws, utterance):
        calls.append(utterance)
        return pipeline.UtteranceResult()

    monkeypatch.setattr(pipeline, "handle_utterance", process)
    current = session()
    await audio._handle_json(None, current, STOP)  # 无 start 的 stop 同样不能提交
    assert current.speaking_task is None
    await audio._handle_json(None, current, START)
    current.add_packet(b"first")
    await audio._handle_json(None, current, STOP)
    task = current.speaking_task
    await audio._handle_json(None, current, STOP)
    assert current.speaking_task is task
    await asyncio.wait_for(task, 1)
    assert len(calls) == 1
    assert calls[0].payloads == [b"first"]
    await audio._cancel_playback(current)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [START, {"type": "abort", "reason": "wake_word_detected"}])
async def test_cancel_joins_old_round_before_next_action_and_preserves_its_audio(monkeypatch, action):
    started = asyncio.Event()
    cleaned = asyncio.Event()
    captured = []

    async def process(ws, utterance):
        captured.append(utterance)
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)  # 回收不是同步完成，调用者必须 await
            cleaned.set()

    monkeypatch.setattr(pipeline, "handle_utterance", process)
    current = session()
    await audio._handle_json(None, current, START)
    original_payloads = current.payloads
    current.add_packet(b"first")
    await audio._handle_json(None, current, STOP)
    task = current.speaking_task
    await asyncio.wait_for(started.wait(), 1)
    current.add_packet(b"late")  # stop 之后不再接收
    await audio._handle_json(None, current, action)
    assert cleaned.is_set()
    assert task.done() and task.cancelled()
    assert current.speaking_task is None
    assert current.active_utterance is None
    old = captured[0]
    assert old.payloads is original_payloads  # 转移所有权，不复制录音
    assert old.payloads == [b"first"]
    assert old.cancel_event.is_set()
    if action == START:
        assert current.listening
        assert current.cancel_event is not old.cancel_event
        assert not current.cancel_event.is_set()
        current.add_packet(b"second")
        assert current.payloads == [b"second"]
        assert old.payloads == [b"first"]
        assert current.round_id == old.round_id + 1
    else:
        assert not current.listening
        await audio._handle_json(None, current, STOP)
        assert current.speaking_task is None


def test_audio_outside_recording_is_ignored_and_storage_stays_bounded():
    current = session()
    current.add_packet(b"before")
    assert current.packets == 0 and current.payloads == []
    current.listening = True
    for _ in range(1001):
        current.add_packet(b"opus")
    assert len(current.payloads) == 1000
    assert len(current.frame_sizes) == 8
    current.listening = False
    current.add_packet(b"after")
    assert current.packets == 1001
    assert b"after" not in current.payloads


@pytest.mark.asyncio
async def test_handler_cancellation_during_old_round_cleanup_is_not_swallowed(monkeypatch):
    started = asyncio.Event()
    cleanup_started = asyncio.Event()

    async def process(ws, utterance):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleanup_started.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "handle_utterance", process)
    current = session()
    await audio._handle_json(None, current, START)
    await audio._handle_json(None, current, STOP)
    task = current.speaking_task
    await asyncio.wait_for(started.wait(), 1)
    restarting = asyncio.create_task(audio._handle_json(None, current, START))
    await asyncio.wait_for(cleanup_started.wait(), 1)
    restarting.cancel()  # 模拟服务端正在关闭此连接
    with pytest.raises(asyncio.CancelledError):
        await restarting
    assert task.done()
    assert not current.listening  # 不能吞掉连接取消后继续开始下一轮
    assert current.speaking_task is None
    assert current.active_utterance is None


@pytest.mark.asyncio
async def test_repeated_start_discards_unsubmitted_recording(monkeypatch):
    async def unexpected(*args):
        pytest.fail("restart before stop must not submit audio")

    monkeypatch.setattr(pipeline, "handle_utterance", unexpected)
    current = session()
    await audio._handle_json(None, current, START)
    current.add_packet(b"abandoned")
    old_cancel = current.cancel_event
    await audio._handle_json(None, current, START)
    assert current.payloads == [] and current.packets == 0
    assert old_cancel.is_set()
    assert not current.cancel_event.is_set()
    assert current.speaking_task is None


@pytest.mark.asyncio
@pytest.mark.parametrize("disconnect", ["message", "exception", "protocol_error"])
async def test_disconnect_cancels_and_joins_inflight_work_before_return(monkeypatch, disconnect):
    from fastapi import WebSocketDisconnect

    started = asyncio.Event()
    finished = asyncio.Event()
    jobs = []

    async def process(ws, utterance):
        jobs.append((asyncio.current_task(), utterance))
        started.set()
        try:
            await asyncio.Event().wait()  # 模拟未完成的 ASR/LLM HTTP 请求
        finally:
            await asyncio.sleep(0)
            finished.set()

    monkeypatch.setattr(pipeline, "handle_utterance", process)

    class Socket:
        query_params = {"device_id": "disconnect-test"}
        headers = {}

        def __init__(self):
            self.messages = [
                {"text": json.dumps(START)},
                {"bytes": protocol.build_audio_frame(b"audio")},
                {"text": json.dumps(STOP)},
            ]

        async def accept(self):
            pass

        async def send_json(self, data):
            pass

        async def receive_text(self):
            return json.dumps({"type": "hello", "version": 3, "transport": "websocket", "audio_params": {}})

        async def receive(self):
            if self.messages:
                return self.messages.pop(0)
            await started.wait()
            if disconnect == "exception":
                raise WebSocketDisconnect()
            if disconnect == "protocol_error":
                return {"text": "invalid-json"}
            return {"type": "websocket.disconnect"}

    await asyncio.wait_for(audio.handle_audio(Socket()), 1)
    assert finished.is_set()
    assert len(jobs) == 1
    task, utterance = jobs[0]
    assert task.done() and task.cancelled()
    assert utterance.cancel_event.is_set()
