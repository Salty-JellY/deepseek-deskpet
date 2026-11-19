"""pipeline 编排单测：用替身把 ASR/意图/TTS 换掉，验证动作与消息顺序。

覆盖：todo_add（落库 + ui.confirm + ui.todo + 播报）、意图失败兜底、ASR 空结果兜底、chitchat。
"""
import asyncio

import pytest

from app import audio_ops, llm, pipeline, todos, tts, ws as ws_mod
from app.config import AUDIO_DOWN_RATE
from app.llm import TZ, Intent
from app.protocol import ErrorCode
from datetime import datetime


class FakeWS:
    def __init__(self) -> None:
        self.json_messages: list[dict] = []
        self.binary_frames: list[bytes] = []

    async def send_json(self, message: dict) -> None:
        self.json_messages.append(message)

    async def send_bytes(self, data: bytes) -> None:
        self.binary_frames.append(data)


def make_session(device_id: str, payloads: list[bytes] | None = None) -> ws_mod.AudioSession:
    session = ws_mod.AudioSession(device_id=device_id, session_id="sid", protocol_version=3)
    session.payloads = [b"\x01\x02"] if payloads is None else payloads
    return session


@pytest.fixture()
def fakes(monkeypatch):
    calls = {"pushed": [], "spoken": []}

    def fake_decode(packets, rate=16000):   # 同步函数：audio_ops 是同步 API
        return b"\x00\x00" * rate  # 1 秒静音

    async def fake_wav(_wav, filename="speech.wav"):
        return "明天下午三点开会"

    async def fake_intent(_text, now=None):
        return Intent(
            intent="todo_add",
            title="开会",
            when=datetime(2026, 11, 19, 15, 0, tzinfo=TZ),
            reply="记下了，明天三点开会",
        )

    async def fake_tts(text, **kw):
        calls["spoken"].append(text)
        return b"\x00\x00" * (AUDIO_DOWN_RATE // 2)  # 0.5 秒 24k

    async def fake_speak(ws, session, packets):
        calls["spoken_packets"] = list(packets)
        return len(packets)

    async def fake_send_control(device_id, message):
        calls["pushed"].append((device_id, message))
        return True

    monkeypatch.setattr(pipeline.audio_ops, "decode_opus_packets", fake_decode)
    monkeypatch.setattr(pipeline.asr, "transcribe_wav", fake_wav)
    monkeypatch.setattr(pipeline.llm, "parse_intent", fake_intent)
    monkeypatch.setattr(pipeline.tts, "synthesize_pcm", fake_tts)
    monkeypatch.setattr(ws_mod, "speak_packets", fake_speak)
    monkeypatch.setattr(pipeline.hub, "send_control", fake_send_control)
    return calls


@pytest.mark.asyncio
async def test_todo_add_writes_confirm_and_speaks(fakes):
    device = "dev-pipeline-add"
    fake_ws = FakeWS()
    session = make_session(device)

    result = await pipeline.handle_utterance(fake_ws, session)

    assert result.text == "明天下午三点开会"
    assert result.intent == "todo_add"
    assert result.todo_id is not None
    assert result.error is None

    # 字幕走音频通道
    assert {"type": "stt", "text": "明天下午三点开会"} in fake_ws.json_messages
    # 确认卡 + 待办快照走控制通道
    types = [msg["type"] for _dev, msg in fakes["pushed"]]
    assert "ui.confirm" in types and "ui.todo" in types
    confirm = next(msg for _dev, msg in fakes["pushed"] if msg["type"] == "ui.confirm")
    assert confirm["id"] == f"todo-{result.todo_id}"
    assert confirm["ttl_ms"] == 5000
    assert confirm["what"] == "开会"
    # 落库了
    assert [t["title"] for t in todos.list_open(device)] == ["开会"]
    # 播报走过 TTS，且下行包非空
    assert fakes["spoken"] == ["记下了，明天三点开会"]
    assert fakes["spoken_packets"]


@pytest.mark.asyncio
async def test_asr_empty_falls_back_without_writing(fakes, monkeypatch):
    device = "dev-pipeline-empty"

    async def empty_asr(_wav, filename="speech.wav"):
        raise pipeline.asr.AsrError(ErrorCode.ASR_EMPTY, "empty")

    monkeypatch.setattr(pipeline.asr, "transcribe_wav", empty_asr)
    fake_ws = FakeWS()
    result = await pipeline.handle_utterance(fake_ws, make_session(device))

    assert result.error is ErrorCode.ASR_EMPTY
    assert todos.list_open(device) == []
    assert fakes["spoken"] == [pipeline.CANNED_ASR_EMPTY]
    assert any(msg["type"] == "error" for _d, msg in fakes["pushed"])


@pytest.mark.asyncio
async def test_intent_error_reports_and_does_not_write(fakes, monkeypatch):
    device = "dev-pipeline-intent"

    async def bad_intent(_text, now=None):
        raise pipeline.llm.IntentError(ErrorCode.INTENT_LOW_CONF, "cannot parse")

    monkeypatch.setattr(pipeline.llm, "parse_intent", bad_intent)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))

    assert result.error is ErrorCode.INTENT_LOW_CONF
    assert todos.list_open(device) == []
    assert fakes["spoken"] == ["没太明白，再说一次"]


@pytest.mark.asyncio
async def test_chitchat_uses_intent_reply(fakes, monkeypatch):
    async def chat_intent(_text, now=None):
        return Intent(intent="chitchat", reply="你好呀")

    monkeypatch.setattr(pipeline.llm, "parse_intent", chat_intent)
    result = await pipeline.handle_utterance(FakeWS(), make_session("dev-pipeline-chat"))
    assert result.reply == "你好呀"
    assert fakes["spoken"] == ["你好呀"]


@pytest.mark.asyncio
async def test_no_audio_packets_speaks_prompt(fakes):
    session = make_session("dev-pipeline-silent", payloads=[])
    result = await pipeline.handle_utterance(FakeWS(), session)
    assert result.text == ""
    assert fakes["spoken"] == [pipeline.CANNED_ASR_EMPTY]


@pytest.mark.asyncio
async def test_human_when_labels():
    today = Intent(intent="todo_add", when=datetime.now(TZ))
    assert pipeline._human_when(today).startswith("今天")
    tomorrow = Intent(intent="todo_add", when=datetime.now(TZ).replace(hour=9) + __import__("datetime").timedelta(days=1))
    assert pipeline._human_when(tomorrow).startswith("明天")
    assert pipeline._human_when(Intent(intent="todo_add")) == "未定时间"
