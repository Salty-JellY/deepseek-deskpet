"""耗时观测不能改变业务、取消或下行；不使用真实时间等待或外部 API。"""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app import asr, latency, llm, pipeline, profiles, tts, ws as ws_mod
from app.conversation import ConversationMemory
from app.protocol import ErrorCode


class Clock:
    def __init__(self):
        self.value = .1

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class Sink:
    def __init__(self, clock):
        self.clock = clock
        self.frames = []
        self.json = []

    async def send_json(self, message):
        self.json.append(message)

    async def send_bytes(self, frame):
        self.clock.advance(.01)
        self.frames.append(frame)


def session(name="timed"):
    return ws_mod.AudioUtterance(name, "sid", 3, payloads=[b"opus"], round_id=7, submitted_at=0.0)


def summaries(caplog):
    return [json.loads(record.message.split("voice timing: ", 1)[1]) for record in caplog.records
            if record.name == "app.latency" and record.message.startswith("voice timing: ")]


@pytest.fixture
def measured(monkeypatch, caplog):
    clock = Clock()
    monkeypatch.setattr(latency, "clock", clock)
    monkeypatch.setattr(profiles, "get", lambda device: profiles.ProfileState())
    monkeypatch.setattr(profiles, "is_current", lambda *a: True)
    monkeypatch.setattr(pipeline, "conversations", ConversationMemory())
    caplog.set_level("INFO", logger="app.latency")

    def decode(*a, **kw):
        clock.advance(.01)
        return b"\0\0" * 100

    async def recognize(*a, **kw):
        clock.advance(.2)
        return "独有识别词，解释一下"

    async def classify(*a, **kw):
        clock.advance(.3)
        return llm.Intent("chitchat")

    async def answer(*a, **kw):
        clock.advance(.4)
        return "独有回答内容"

    async def synthesize(*a, **kw):
        clock.advance(.1)
        latency.first_tts_chunk()
        clock.advance(.5)
        return b"\0\0" * 100

    def encode(*a, **kw):
        clock.advance(.02)
        return [b"opus"] * 3

    monkeypatch.setattr(pipeline.audio_ops, "decode_opus_packets", decode)
    monkeypatch.setattr(asr, "transcribe_wav", recognize)
    monkeypatch.setattr(llm, "parse_intent", classify)
    monkeypatch.setattr(llm, "answer", answer)
    monkeypatch.setattr(tts, "synthesize_pcm", synthesize)
    monkeypatch.setattr(pipeline.audio_ops, "encode_opus_packets", encode)
    return clock


@pytest.mark.asyncio
async def test_first_audio_and_stage_wall_times_are_distinct_and_content_free(measured, caplog):
    sink = Sink(measured)
    result = await pipeline.handle_utterance(sink, session())
    fields = result.extra["timing"]
    assert fields["queue_ms"] == 100
    assert fields["asr_ms"] == 200 and fields["intent_ms"] == 300
    assert fields["answer_ms"] == 400 and fields["tts_ms"] == 600
    assert fields["tts_first_chunk_ms"] == 100
    assert fields["first_audio_ms"] == 1640 and fields["total_ms"] == 1660
    assert fields["downlink_ms"] == 30 and fields["encode_ms"] == 20
    assert fields["outcome"] == "ok" and len(sink.frames) == 3
    assert [item["state"] for item in sink.json if item["type"] == "tts"] == ["start", "stop"]
    timing_logs = [item.message for item in caplog.records if item.name == "app.latency"]
    assert len(timing_logs) == 2 and summaries(caplog) == [fields]
    assert all("独有识别词" not in line and "独有回答" not in line for line in timing_logs)
    assert latency._active.get() is None


@pytest.mark.asyncio
async def test_cancellation_records_partial_stage_and_propagates(measured, monkeypatch, caplog):
    reached = asyncio.Event()
    async def wait(*a, **kw):
        measured.advance(.2)
        reached.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(asr, "transcribe_wav", wait)
    task = asyncio.create_task(pipeline.handle_utterance(Sink(measured), session()))
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    fields = summaries(caplog)[0]
    assert fields["outcome"] == "cancelled" and fields["asr_ms"] == 200
    assert "first_audio_ms" not in fields and "tts_ms" not in fields
    assert latency._active.get() is None


@pytest.mark.asyncio
async def test_fallback_audio_does_not_make_error_round_successful(measured, monkeypatch):
    async def failed(*a, **kw):
        measured.advance(.2)
        raise asr.AsrError(ErrorCode.UPSTREAM_TIMEOUT, "upstream unavailable")
    async def send(*a):
        return False
    monkeypatch.setattr(asr, "transcribe_wav", failed)
    monkeypatch.setattr(pipeline.hub, "send_control", send)
    result = await pipeline.handle_utterance(Sink(measured), session())
    assert result.error == ErrorCode.UPSTREAM_TIMEOUT
    assert result.extra["timing"]["outcome"] == "error"
    assert "first_audio_ms" in result.extra["timing"]
    assert "intent_ms" not in result.extra["timing"]


@pytest.mark.asyncio
async def test_zero_packets_and_failed_send_never_report_first_audio(measured, monkeypatch, caplog):
    monkeypatch.setattr(pipeline.audio_ops, "encode_opus_packets", lambda *a, **kw: [])
    result = await pipeline.handle_utterance(Sink(measured), session())
    assert result.extra["timing"]["outcome"] == "no_audio"
    assert "first_audio_ms" not in result.extra["timing"]
    monkeypatch.setattr(pipeline.audio_ops, "encode_opus_packets", lambda *a, **kw: [b"opus"])
    class FailedSink(Sink):
        async def send_bytes(self, frame):
            raise ConnectionError("gone")
    with pytest.raises(ConnectionError):
        await pipeline.handle_utterance(FailedSink(measured), session("failed-send"))
    fields = summaries(caplog)[-1]
    assert fields["outcome"] == "crashed" and "first_audio_ms" not in fields
    assert latency._active.get() is None


@pytest.mark.asyncio
async def test_context_isolated_between_concurrent_rounds(measured, caplog):
    entered = asyncio.Event()
    released = asyncio.Event()
    @latency.trace_round
    async def worker(ws, utterance):
        with latency.stage("answer"):
            if utterance.device_id == "a":
                entered.set()
                await released.wait()
            else:
                measured.advance(.1)
                released.set()
        latency.first_audio()
        return pipeline.UtteranceResult(packets=1)
    first = asyncio.create_task(worker(None, session("a")))
    await entered.wait()
    second = await worker(None, session("b"))
    first_result = await first
    a, b = first_result.extra["timing"], second.extra["timing"]
    assert a["device"] == "a" and b["device"] == "b" and a["trace"] != b["trace"]
    assert len(summaries(caplog)) == 2 and latency._active.get() is None


@pytest.mark.asyncio
async def test_real_tts_iterator_marks_first_nonempty_chunk_only(monkeypatch, caplog):
    clock = Clock()
    monkeypatch.setattr(latency, "clock", clock)
    monkeypatch.setattr(tts.settings, "deepseek_api_key", "test-key")
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            clock.advance(.02)
            yield b""
            clock.advance(.1)
            yield b"a" * 8192
            clock.advance(.3)
            yield b"b" * 8192
    real_client = httpx.AsyncClient
    monkeypatch.setattr(tts.httpx, "AsyncClient", lambda *a, **kw: real_client(*a, **{**kw, "transport": httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"content-type": "audio/pcm"}, stream=Stream()))}))
    @latency.trace_round
    async def worker(ws, utterance):
        with latency.stage("tts"):
            assert len(await tts.synthesize_pcm("公开短句")) == 16384
        return pipeline.UtteranceResult()
    result = await worker(None, session())
    fields = result.extra["timing"]
    assert fields["tts_first_chunk_ms"] == 120 and fields["tts_ms"] == 420
    # 管理页/非语音轮次调用不创建新测量上下文。
    assert await tts.synthesize_pcm("公开短句")
    assert latency._active.get() is None


@pytest.mark.asyncio
async def test_stop_timestamp_is_captured_when_recording_is_submitted(monkeypatch):
    captured = []
    async def run(ws, utterance):
        captured.append(utterance.submitted_at)
    monkeypatch.setattr(ws_mod, "time", SimpleNamespace(monotonic=lambda: 12.5))
    monkeypatch.setattr(ws_mod, "_run_pipeline", run)
    recording = ws_mod.AudioSession("stamp", "sid", 3)
    await ws_mod._handle_json(None, recording, {"type": "listen", "state": "start"})
    recording.add_packet(b"opus")
    await ws_mod._handle_json(None, recording, {"type": "listen", "state": "stop"})
    await recording.speaking_task
    assert captured == [12.5]
