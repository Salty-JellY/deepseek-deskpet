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
    from app.conversation import ConversationMemory

    calls = {"pushed": [], "spoken": [], "answers": [], "voices": [], "profiles": []}
    monkeypatch.setattr(pipeline, "conversations", ConversationMemory())

    def fake_decode(packets, rate=16000):   # 同步函数：audio_ops 是同步 API
        return b"\x00\x00" * rate  # 1 秒静音

    async def fake_wav(_wav, filename="speech.wav"):
        return "明天下午三点开会"

    async def fake_intent(_text, now=None, history=None):
        return Intent(
            intent="todo_add",
            title="开会",
            when=datetime(2026, 11, 19, 15, 0, tzinfo=TZ),
            reply="记下了，明天三点开会",
        )

    async def fake_tts(text, **kw):
        calls["spoken"].append(text)
        calls["voices"].append(kw.get("voice_id"))
        return b"\x00\x00" * (AUDIO_DOWN_RATE // 2)  # 0.5 秒 24k

    async def fake_speak(ws, session, packets):
        calls["spoken_packets"] = list(packets)
        return len(packets)

    async def fake_send_control(device_id, message):
        calls["pushed"].append((device_id, message))
        return True

    async def fake_answer(text, *, extra_context="", history=None, profile=None):
        calls["answers"].append((text, history))
        calls["profiles"].append(profile)
        return "你好呀，有什么想聊的？"

    monkeypatch.setattr(pipeline.audio_ops, "decode_opus_packets", fake_decode)
    monkeypatch.setattr(pipeline.asr, "transcribe_wav", fake_wav)
    monkeypatch.setattr(pipeline.llm, "parse_intent", fake_intent)
    monkeypatch.setattr(pipeline.tts, "synthesize_pcm", fake_tts)
    monkeypatch.setattr(ws_mod, "speak_packets", fake_speak)
    monkeypatch.setattr(pipeline.hub, "send_control", fake_send_control)
    monkeypatch.setattr(pipeline.llm, "answer", fake_answer)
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

    async def bad_intent(_text, now=None, history=None):
        raise pipeline.llm.IntentError(ErrorCode.INTENT_LOW_CONF, "cannot parse")

    monkeypatch.setattr(pipeline.llm, "parse_intent", bad_intent)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))

    assert result.error is ErrorCode.INTENT_LOW_CONF
    assert todos.list_open(device) == []
    assert fakes["spoken"] == ["没太明白，再说一次"]


@pytest.mark.asyncio
async def test_chitchat_uses_full_answer_instead_of_classifier_reply(fakes, monkeypatch):
    async def chat_intent(_text, now=None, history=None):
        return Intent(intent="chitchat", reply="简短的分类确认")

    monkeypatch.setattr(pipeline.llm, "parse_intent", chat_intent)
    result = await pipeline.handle_utterance(FakeWS(), make_session("dev-pipeline-chat"))
    assert result.reply == "你好呀，有什么想聊的？"
    assert fakes["spoken"] == [result.reply]
    assert len(fakes["answers"]) == 1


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


@pytest.mark.asyncio
@pytest.mark.parametrize("title", ["无关待办", "牛奶", ""])
async def test_todo_done_rejects_missing_or_ambiguous_without_changes(fakes, title):
    device = "dev-rejected-" + title
    todos.add(device, "买牛奶")
    todos.add(device, "送牛奶")
    reply = await pipeline._dispatch(device, Intent("todo_done", title=title, reply="完成了"), pipeline.UtteranceResult())
    assert todos.count_open(device) == 2
    assert fakes["pushed"] == []
    assert reply == ("有多条待办符合，请说完整标题" if title == "牛奶" else "没找到这条待办")


@pytest.mark.asyncio
async def test_todo_done_unique_match_reports_actual_title_and_pushes(fakes):
    device = "dev-complete-unique"
    target = todos.add(device, "交数据库报告")
    other = todos.add(device, "买牛奶")
    reply = await pipeline._dispatch(device, Intent("todo_done", title="数据库", reply="买牛奶完成了"), pipeline.UtteranceResult())
    assert todos.get(device, target["id"])["done"] == 1
    assert todos.get(device, other["id"])["done"] == 0
    assert reply == "好，交数据库报告 完成了"
    assert [msg["type"] for _, msg in fakes["pushed"]] == ["ui.prompt", "ui.todo"]


@pytest.mark.asyncio
async def test_alarm_set_is_explicitly_unsupported_and_never_writes(fakes):
    from app import alarms

    device = "dev-unsupported-alarm"
    result = pipeline.UtteranceResult()
    reply = await pipeline._dispatch(device, Intent("alarm_set", title="起床", repeat="daily", reply="闹钟设置好了"), result)
    assert reply == "闹钟还没接通，暂时不能设置"
    assert result.todo_id is None
    assert todos.list_all(device) == []
    assert alarms.list_items(device) == []
    assert fakes["pushed"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 1, 3, 8, 25])
async def test_spoken_count_uses_all_open_items_and_at_most_three_titles(fakes, count):
    device = f"dev-count-{count}"
    for i in range(count):
        todos.add(device, f"事项{i:02}")
    done = todos.add(device, "已完成事项")
    todos.mark_done(device, done["id"])
    todos.add("other-device-count", "别人的事")
    reply = await pipeline._dispatch(device, Intent("todo_list"), pipeline.UtteranceResult())
    if not count:
        assert reply == "没有未完成待办，躺平"
    else:
        assert f"还有 {count} 件待办：" in reply
        assert reply.count("事项") == min(count, 3)
        assert "已完成" not in reply


@pytest.mark.asyncio
async def test_duplicate_stop_writes_one_todo_through_real_pipeline(fakes):
    device = "dev-real-duplicate-stop"
    session = make_session(device, payloads=[])
    ws = FakeWS()
    await ws_mod._handle_json(ws, session, {"type": "listen", "state": "start"})
    session.add_packet(b"opus")
    await ws_mod._handle_json(ws, session, {"type": "listen", "state": "stop"})
    await ws_mod._handle_json(ws, session, {"type": "listen", "state": "stop"})
    await asyncio.wait_for(session.speaking_task, 1)
    assert todos.count_open(device) == 1
    assert len(fakes["spoken"]) == 1
    await ws_mod._cancel_playback(session)


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["asr", "intent", "tts"])
async def test_abort_cancels_real_pipeline_at_network_await(fakes, monkeypatch, stage):
    device = "dev-abort-at-" + stage
    reached = asyncio.Event()
    cleaned = asyncio.Event()

    async def pending(*args, **kwargs):
        reached.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    module, method = {
        "asr": (pipeline.asr, "transcribe_wav"),
        "intent": (pipeline.llm, "parse_intent"),
        "tts": (pipeline.tts, "synthesize_pcm"),
    }[stage]
    monkeypatch.setattr(module, method, pending)
    session = make_session(device, payloads=[])
    ws = FakeWS()
    await ws_mod._handle_json(ws, session, {"type": "listen", "state": "start"})
    session.add_packet(b"opus")
    await ws_mod._handle_json(ws, session, {"type": "listen", "state": "stop"})
    task = session.speaking_task
    await asyncio.wait_for(reached.wait(), 1)
    await ws_mod._handle_json(ws, session, {"type": "abort"})
    assert cleaned.is_set() and task.cancelled()
    # 到 TTS 时写入已提交，取消不能谎称撤销；识别/意图阶段则绝不能写库。
    assert todos.count_open(device) == (1 if stage == "tts" else 0)
    assert "spoken_packets" not in fakes


@pytest.mark.asyncio
async def test_followup_has_previous_completed_turn_after_new_audio_session(fakes, monkeypatch):
    device = "dev-brain-followup"
    utterances = iter(["有3支红笔2支蓝笔", "拿走蓝色的还剩什么"])
    histories = []

    async def asr(_wav):
        return next(utterances)

    async def classify(text, *, history=None):
        histories.append(history)
        return Intent("chitchat", reply="分类器的短句不播报")

    monkeypatch.setattr(pipeline.asr, "transcribe_wav", asr)
    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    first = await pipeline.handle_utterance(FakeWS(), make_session(device))
    second = await pipeline.handle_utterance(FakeWS(), make_session(device))
    expected = [{"role": "user", "content": first.text}, {"role": "assistant", "content": first.reply}]
    assert histories == [[], expected]
    assert fakes["answers"][1] == (second.text, expected)
    assert len(pipeline.conversations.history(device)) == 4
    assert todos.count_open(device) == 0


@pytest.mark.asyncio
async def test_history_context_does_not_reexecute_previous_todo_add(fakes, monkeypatch):
    device = "dev-brain-no-replay"
    first = await pipeline.handle_utterance(FakeWS(), make_session(device))

    async def classify(text, *, history=None):
        assert history[1]["content"] == first.reply
        return Intent("chitchat")

    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert todos.count_open(device) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["answer", "tts", "zero_downlink", "action"])
async def test_failed_turn_is_not_added_to_history(fakes, monkeypatch, stage):
    device = "dev-brain-failed-" + stage

    async def classify(text, *, history=None):
        return Intent("chitchat")

    async def answer_error(*args, **kwargs):
        raise llm.IntentError(ErrorCode.UPSTREAM_TIMEOUT, "budget exhausted")

    async def tts_error(*args, **kwargs):
        raise tts.TtsError(ErrorCode.UPSTREAM_TIMEOUT, "timeout")

    async def no_packets(*args, **kwargs):
        return 0

    async def action_error(*args, **kwargs):
        raise ValueError("action failed")

    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    if stage == "answer":
        monkeypatch.setattr(pipeline.llm, "answer", answer_error)
    elif stage == "tts":
        monkeypatch.setattr(pipeline.tts, "synthesize_pcm", tts_error)
    elif stage == "action":
        monkeypatch.setattr(pipeline, "_dispatch", action_error)
    else:
        monkeypatch.setattr(ws_mod, "speak_packets", no_packets)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert pipeline.conversations.history(device) == []
    assert todos.count_open(device) == 0
    if stage == "action":
        assert result.error is ErrorCode.STORAGE_ERROR
    elif stage != "zero_downlink":
        assert result.error is ErrorCode.UPSTREAM_TIMEOUT


@pytest.mark.asyncio
async def test_cancelled_thinking_is_not_remembered_and_does_not_write(fakes, monkeypatch):
    device = "dev-brain-cancelled"
    reached = asyncio.Event()

    async def classify(text, *, history=None):
        return Intent("chitchat")

    async def thinking(*args, **kwargs):
        reached.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    monkeypatch.setattr(pipeline.llm, "answer", thinking)
    session = make_session(device, payloads=[])
    await ws_mod._handle_json(FakeWS(), session, {"type": "listen", "state": "start"})
    session.add_packet(b"opus")
    await ws_mod._handle_json(FakeWS(), session, {"type": "listen", "state": "stop"})
    await asyncio.wait_for(reached.wait(), 1)
    await ws_mod._handle_json(FakeWS(), session, {"type": "abort"})
    assert pipeline.conversations.history(device) == []
    assert todos.count_open(device) == 0
    assert fakes["spoken"] == []


@pytest.mark.asyncio
async def test_only_capped_spoken_reply_is_retained(fakes, monkeypatch):
    device = "dev-brain-bounded-reply"

    async def classify(text, *, history=None):
        return Intent("chitchat")

    async def answer(*args, **kwargs):
        return "长回答" * 1000

    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    monkeypatch.setattr(pipeline.llm, "answer", answer)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert len(result.reply) <= 400
    assert fakes["spoken"] == [result.reply]
    assert pipeline.conversations.history(device)[1]["content"] == result.reply


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["todo_add", "todo_done", "todo_list"])
async def test_disabled_voice_todo_capabilities_have_no_side_effect(fakes, kind):
    from app.profiles import AssistantProfile

    device = "dev-disabled-" + kind
    target = todos.add(device, "买牛奶")
    profile = AssistantProfile(todo_read=False, todo_write=False)
    reply = await pipeline._dispatch(device, Intent(kind, title="买牛奶"), pipeline.UtteranceResult(), profile=profile)
    assert "已关闭" in reply
    assert todos.count_open(device) == 1
    assert not todos.get(device, target["id"])["done"]
    assert fakes["pushed"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["save_profile", "clear_memory"])
async def test_inflight_profile_is_consistent_and_cannot_restore_invalidated_memory(fakes, monkeypatch, change):
    from app import profiles

    device = "dev-live-profile-" + change
    old = profiles.save(device, profiles.AssistantProfile(name="旧伙伴", voice_id="tide", reply_limit=100), 0)
    started = asyncio.Event()
    proceed = asyncio.Event()
    seen = []

    async def classify(text, **kwargs):
        return Intent("chitchat")

    async def answer(text, *, profile, **kwargs):
        seen.append(profile)
        started.set()
        await proceed.wait()
        return "回答" * 150

    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    monkeypatch.setattr(pipeline.llm, "answer", answer)
    task = asyncio.create_task(pipeline.handle_utterance(FakeWS(), make_session(device)))
    await asyncio.wait_for(started.wait(), 1)
    new_profile = profiles.AssistantProfile(name="新伙伴", voice_id="stella", reply_limit=200) if change == "save_profile" else old.profile
    current = profiles.save(device, new_profile, old.revision)
    pipeline.conversations.clear(device)
    proceed.set()
    result = await asyncio.wait_for(task, 1)
    assert seen[0] == old.profile
    assert fakes["voices"] == ["tide"]
    assert len(result.reply) == 100
    assert pipeline.conversations.history(device) == []
    following = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert seen[-1] == current.profile
    assert fakes["voices"][-1] == current.profile.voice_id
    assert len(following.reply) == current.profile.reply_limit
    assert len(pipeline.conversations.history(device)) == 2


@pytest.mark.asyncio
async def test_voice_tool_clear_confirm_undo_pipeline_uses_truth_and_pushes(fakes, monkeypatch):
    """Simulated ASR/Flash/TTS, real pipeline, SQLite, version checks and UI snapshots."""
    from app import profiles, todo_tools

    device = "dev-tool-pipeline-clear"
    original = [todos.add(device, f"待办{i}") for i in range(27)]
    profiles.save(device, profiles.AssistantProfile(reply_limit=80), 0)
    current = {"text": "清空全部待办", "name": "todo_delete", "args": {"scope": "all"}}

    async def asr(_wav, **kwargs):
        return current["text"]

    async def classify(_text, **kwargs):
        return Intent("tool_plan", raw={"calls": [{"name": current["name"], "arguments": current["args"]}]})

    monkeypatch.setattr(pipeline.asr, "transcribe_wav", asr)
    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert "27件" in result.reply and "确认删除" in result.reply
    assert todos.display_snapshot(device, 24)["total"] == 27
    assert not fakes["pushed"]
    current.update(text="确认删除", name="todo_confirm", args={"action": "confirm"})
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert "已删除27件" in result.reply and result.error is None
    assert todos.display_snapshot(device, 24)["total"] == 0
    sent_todos = [msg for _, msg in fakes["pushed"] if msg["type"] == "ui.todo"]
    assert sent_todos[-1]["total"] == 0 and sent_todos[-1]["items"] == []
    current.update(text="撤销刚才的操作", name="todo_undo", args={})
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert "27件" in result.reply and "撤销" in result.reply
    assert [row["id"] for row in todos.list_all(device)] == [row["id"] for row in original]
    assert len(pipeline.conversations.history(device)) == 6


@pytest.mark.asyncio
async def test_tts_failure_does_not_uncommit_tool_write_or_lose_undo(fakes, monkeypatch):
    from app import todo_tools

    device = "dev-tool-tts-failure"
    async def classify(_text, **kwargs):
        return Intent("tool_plan", raw={"calls": [{"name": "todo_add", "arguments": {"title": "买牛奶"}}]})
    async def broken_tts(*args, **kwargs):
        raise tts.TtsError(ErrorCode.UPSTREAM_TIMEOUT, "simulated")
    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    monkeypatch.setattr(pipeline.tts, "synthesize_pcm", broken_tts)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert result.error is ErrorCode.UPSTREAM_TIMEOUT and todos.count_open(device) == 1
    assert pipeline.conversations.history(device) == []
    assert todo_tools.undo(device)["changed"] == 1 and todos.count_open(device) == 0


@pytest.mark.asyncio
async def test_mixed_alarm_delete_speaks_correct_confirmation_and_skips_following(fakes, monkeypatch):
    from app import alarms
    device = "dev-alarm-mixed-delete"
    alarms.add(device, "07:00", "起床", "daily")
    alarms.add(device, "08:00", "出门", "weekday")
    async def classify(_text, **kwargs):
        return Intent("tool_plan", raw={"calls": [
            {"name": "todo_query", "arguments": {}},
            {"name": "alarm_delete", "arguments": {"scope": "all"}},
            {"name": "todo_add", "arguments": {"title": "后续不能执行"}},
        ]})
    monkeypatch.setattr(pipeline.llm, "parse_intent", classify)
    result = await pipeline.handle_utterance(FakeWS(), make_session(device))
    assert result.error is None and "2个" in result.reply and "确认删除闹钟" in result.reply
    assert "后续" in result.reply and "尚未执行" in result.reply
    assert len(alarms.list_items(device)) == 2 and todos.count_open(device) == 0


@pytest.mark.parametrize("ack", [None, {"ok": True, "clock_valid": False}, {"ok": True, "clock_valid": True, "volume": 0}])
def test_mixed_alarm_receipt_never_truncates_delivery_clock_or_mute_warning(ack):
    from app import alarm_sync
    receipt = alarm_sync.receipt(ack)
    outcome = {"tool": "alarm_add", "reply": "已保存闹钟：" + "起床"*30 + "。" + receipt, "device_receipt": receipt}
    spoken = pipeline._tool_receipt(outcome)
    assert spoken.endswith(receipt) and len(spoken) <= 90
