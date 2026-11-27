"""一次语音请求的编排：ASR → 意图 → 数据 → TTS → 下行（T5 主体）。

时序（对齐上游音频通道状态机）：
  设备 listen stop → 我们把累积的 16k Opus 包解码成 PCM → 封 WAV → ASR
  → 意图（function calling）→ 业务动作（写库/查询/闲聊）
  → 控制通道推 ui.confirm / ui.todo（业务数据只走控制通道，ADR-002）
  → TTS 24k PCM → 20ms Opus 包 → 按节奏下行（streamer）

待办先落库，再发 ui.confirm/ui.todo；当前固件尚未消费确认卡，
不能把服务端的撤销分支当成已闭环的 5 秒撤销交互。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from . import asr, audio_ops, latency, llm, profiles, protocol, queries, snapshot, todos, tts
from .config import AUDIO_DOWN_FRAME_MS, AUDIO_DOWN_RATE, AUDIO_UP_RATE
from .conversation import conversations
from .hub import hub
from .protocol import ErrorCode

logger = logging.getLogger(__name__)

CONFIRM_TTL_MS = 5000
CANNED_ASR_EMPTY = "没听清，再说一次"
CANNED_ERROR = "网络有点慢，等一下再说"


@dataclass
class UtteranceResult:
    text: str = ""
    intent: str = ""
    reply: str = ""
    packets: int = 0
    todo_id: int | None = None
    error: ErrorCode | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@latency.trace_round
async def handle_utterance(ws, session) -> UtteranceResult:
    """处理一轮完整语音。异常一律转成 UtteranceResult.error，不往外抛。"""
    result = UtteranceResult()
    # 一轮只读一次配置/历史；热更新不改变已开始轮次的声音和人设。
    with latency.stage("prepare"):
        state = profiles.get(session.device_id)
        profile = state.profile
        history = conversations.history(session.device_id)
    packets = getattr(session, "payloads", [])
    if not packets:
        logger.info("device %s: listen stop with no audio, skip", session.device_id)
        await _speak(ws, session, CANNED_ASR_EMPTY, result, profile=profile)
        return result

    # 1) 上行 Opus(16k) → PCM → WAV
    try:
        with latency.stage("decode"):
            pcm = audio_ops.decode_opus_packets(packets, rate=AUDIO_UP_RATE)
    except Exception as exc:  # noqa: BLE001 - 坏包/不支持的帧不能让整轮崩掉
        logger.warning("device %s: opus decode failed: %s", session.device_id, exc)
        result.error = ErrorCode.ASR_EMPTY
        await _report_error(session.device_id, ErrorCode.ASR_EMPTY, "audio decode failed")
        await _speak(ws, session, CANNED_ASR_EMPTY, result, profile=profile)
        return result
    with latency.stage("wav"):
        wav = audio_ops.pcm_to_wav(pcm, AUDIO_UP_RATE)

    # 2) ASR
    try:
        with latency.stage("asr"):
            result.text = await asr.transcribe_wav(wav)
    except asr.AsrError as exc:
        result.error = exc.code
        logger.warning("pipeline: asr failed: %s %s", exc.code, exc.message)
        await _report_error(session.device_id, exc.code, exc.message)
        await _speak(
            ws,
            session,
            CANNED_ASR_EMPTY if exc.code is ErrorCode.ASR_EMPTY else CANNED_ERROR,
            result,
            profile=profile,
        )
        return result

    # 字幕给音频通道（上游 stt 消息，屏幕显示识别结果）
    await ws.send_json(protocol.stt_message(result.text))

    # 3) 意图：历史只作上下文，不重新执行旧命令。
    try:
        with latency.stage("intent"):
            intent = await llm.parse_intent(result.text, history=history)
    except llm.IntentError as exc:
        result.error = exc.code
        logger.warning("pipeline: intent failed: %s %s", exc.code, exc.message)
        await _report_error(session.device_id, exc.code, exc.message)
        await _speak(ws, session, "没太明白，再说一次", result, profile=profile)
        return result

    result.intent = intent.intent

    # 4) 业务动作
    try:
        with latency.stage("answer" if intent.intent == "chitchat" else "action"):
            reply = await _dispatch(session.device_id, intent, result, history=history, profile=profile, session=session)
    except llm.IntentError as exc:
        result.error = exc.code
        logger.warning("pipeline: answer failed: %s %s", exc.code, exc.message)
        await _report_error(session.device_id, exc.code, exc.message)
        reply = CANNED_ERROR
    except (KeyError, ValueError) as exc:
        logger.warning("pipeline: action failed: %s", exc)
        result.error = ErrorCode.STORAGE_ERROR
        await _report_error(session.device_id, ErrorCode.STORAGE_ERROR, "action failed")
        reply = "这个没弄成，稍后再试"

    # 5) 播报
    # Multi-action receipts must not lose later failures/confirmation instructions to an 80-char persona limit.
    result.reply = llm.spoken_answer(reply, max_chars=400 if result.extra.get("tools") else profile.reply_limit)
    await _speak(ws, session, result.reply, result, profile=profile)
    if (result.error is None and result.packets > 0 and not session.cancel_event.is_set()
            and profiles.is_current(session.device_id, state.revision)):
        conversations.remember(session.device_id, result.text, result.reply)
    return result


async def _dispatch(
    device_id: str, intent: llm.Intent, result: UtteranceResult, *,
    history: list[dict[str, str]] | None = None,
    profile: profiles.AssistantProfile = profiles.DEFAULT_PROFILE,
    session=None,
) -> str:
    kind = intent.intent

    if kind == "tool_plan":
        from .agent_tools import execute
        outcomes = await execute(device_id, intent.raw.get("calls", []), profile=profile, text=result.text, session=session)
        result.extra["tools"] = outcomes
        if len(outcomes) == 1:
            return outcomes[0]["reply"]
        return " ".join(f"第{i + 1}项：" + _tool_receipt(outcome) for i, outcome in enumerate(outcomes))

    if kind in ("todo_add", "todo_done") and not profile.todo_write:
        return "语音修改待办已关闭，可以在管理页开启"
    if kind == "todo_list" and not profile.todo_read:
        return "语音查询待办已关闭，可以在管理页开启"

    if kind == "alarm_set":
        # 真正的闹钟下发/本地响铃未闭环，不能用待办冒充成功。
        return "闹钟还没接通，暂时不能设置"

    if kind == "todo_add":
        due = intent.when.isoformat(timespec="seconds") if intent.when else None
        todo = todos.add(device_id, intent.title or "记一件事", due, source="voice")
        result.todo_id = todo["id"]
        reply = intent.reply or _confirm_reply(intent.title, intent.when)
        # 先落库 + 可撤销：给设备确认卡（5s）
        await hub.send_control(
            device_id,
            {
                "type": "ui.confirm",
                "id": f"todo-{todo['id']}",
                "when": _human_when(intent),
                "what": todo["title"],
                "ttl_ms": CONFIRM_TTL_MS,
            },
        )
        await _push_todo(device_id)
        return reply

    if kind == "todo_done":
        try:
            found = todos.find_open_by_title(device_id, intent.title)
        except todos.AmbiguousTodoError:
            logger.info("todo completion rejected: device=%s ambiguous title=%r", device_id, intent.title)
            return "有多条待办符合，请说完整标题"
        if found is None:
            logger.info("todo completion rejected: device=%s unmatched title=%r", device_id, intent.title)
            return "没找到这条待办"
        todos.mark_done(device_id, int(found["id"]))
        logger.info("todo completed by voice: device=%s id=%s", device_id, found["id"])
        await _push_todo(device_id)
        return f"好，{found['title']} 完成了"

    if kind == "todo_list":
        total = todos.count_open(device_id)
        if not total:
            return "没有未完成待办，躺平"
        items = todos.list_open(device_id, limit=3)
        titles = "、".join(str(item["title"]) for item in items)
        more = "" if total <= 3 else "等"
        return f"还有 {total} 件待办：{titles}{more}"

    if kind == "query_weather":
        return await queries.weather_reply(intent)

    if kind == "query_schedule":
        return queries.schedule_reply(device_id, intent)

    if kind == "chitchat":
        return await llm.answer(result.text, history=history, profile=profile)

    if kind == "control":
        return "语音调亮度、音量和切页还没接通，这次没有执行。"

    return "嗯"


def _tool_receipt(outcome: dict) -> str:
    """Reserve room for every result and keep deletion instructions audible."""
    reply = outcome["reply"]
    if outcome.get("pending"):
        if outcome.get("tool") == "alarm_delete":
            followup = "请在60秒内说确认删除闹钟，或说取消。"
            if "后续操作尚未执行" in reply:
                followup += "后续尚未执行。"
            return f"将删除{outcome['scope_label'][:24]}闹钟，共{outcome['count']}个。" + followup
        followup = "请在60秒内说确认删除，或说取消。"
        if "后续操作尚未执行" in reply:
            followup += "后续尚未执行。"
        return f"将删除{outcome['scope_label'][:24]}待办，共{outcome['count']}件。" + followup
    receipt = outcome.get("device_receipt")
    if receipt and reply.endswith(receipt):
        # Preserve delivery/clock/mute qualifications when four results share 400 chars.
        prefix = llm.spoken_answer(reply[:-len(receipt)], max_chars=90)
        if len(prefix) + len(receipt) > 90:
            prefix = f"已在后端保存{outcome.get('changed', 1)}项闹钟修改。"
        return prefix + receipt
    return llm.spoken_answer(reply, max_chars=90)


async def _speak(
    ws, session, text: str, result: UtteranceResult, *,
    profile: profiles.AssistantProfile = profiles.DEFAULT_PROFILE,
) -> None:
    """TTS → 20ms Opus → 按节奏下行。"""
    from .ws import speak_packets  # 延迟导入避免循环依赖

    text = (text or "").strip()
    if not text:
        await speak_packets(ws, session, [])
        return
    try:
        with latency.stage("tts"):
            pcm = await tts.synthesize_pcm(text, voice_id=profile.voice_id)
    except tts.TtsError as exc:
        logger.warning("pipeline: tts failed: %s %s", exc.code, exc.message)
        result.error = result.error or exc.code
        await _report_error(session.device_id, exc.code, exc.message)
        await speak_packets(ws, session, [])
        return
    with latency.stage("encode"):
        packets = audio_ops.encode_opus_packets(
            pcm, rate=AUDIO_DOWN_RATE, frame_ms=AUDIO_DOWN_FRAME_MS
        )
    with latency.stage("downlink"):
        result.packets = await speak_packets(ws, session, packets)


async def _report_error(device_id: str, code: ErrorCode, message: str) -> None:
    await hub.send_control(device_id, protocol.ctrl_error(code, message))


async def _push_todo(device_id: str) -> None:
    """写入后推全量待办快照（设备列表页直接刷新）。"""
    for message in snapshot.snapshot_messages(device_id):
        if message["type"] in ("ui.todo", "ui.prompt"):
            await hub.send_control(device_id, message)


def _confirm_reply(title: str, when) -> str:
    if when is not None:
        return f"记下了，{when:%m月%d日 %H:%M} {title}"[:40]
    return f"记下了：{title}"[:40]


def _human_when(intent: llm.Intent) -> str:
    when = intent.when
    if when is None:
        return "未定时间"
    now = llm.datetime.now(llm.TZ)
    prefix = "今天" if when.date() == now.date() else ("明天" if (when.date() - now.date()).days == 1 else f"{when:%m月%d日}")
    return f"{prefix} {when:%H:%M}"
