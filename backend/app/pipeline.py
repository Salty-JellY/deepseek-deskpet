"""一次语音请求的编排：ASR → 意图 → 数据 → TTS → 下行（T5 主体）。

时序（对齐上游音频通道状态机）：
  设备 listen stop → 我们把累积的 16k Opus 包解码成 PCM → 封 WAV → ASR
  → 意图（function calling）→ 业务动作（写库/查询/闲聊）
  → 控制通道推 ui.confirm / ui.todo（业务数据只走控制通道，ADR-002）
  → TTS 24k PCM → 20ms Opus 包 → 按节奏下行（streamer）

写入类操作的策略（03 §5.5 推荐方案）：**先落库 + 5 秒内可撤销**，
设备收到 ui.confirm 后用户按 Key3 撤销 → 控制通道 ack{ok:false} → 我们删掉那条。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from . import asr, audio_ops, llm, protocol, snapshot, todos, tts
from .config import AUDIO_DOWN_FRAME_MS, AUDIO_DOWN_RATE, AUDIO_UP_RATE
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


async def handle_utterance(ws, session) -> UtteranceResult:
    """处理一轮完整语音。异常一律转成 UtteranceResult.error，不往外抛。"""
    result = UtteranceResult()
    packets = getattr(session, "payloads", [])
    if not packets:
        logger.info("device %s: listen stop with no audio, skip", session.device_id)
        await _speak(ws, session, CANNED_ASR_EMPTY, result)
        return result

    # 1) 上行 Opus(16k) → PCM → WAV
    try:
        pcm = audio_ops.decode_opus_packets(packets, rate=AUDIO_UP_RATE)
    except Exception as exc:  # noqa: BLE001 - 坏包/不支持的帧不能让整轮崩掉
        logger.warning("device %s: opus decode failed: %s", session.device_id, exc)
        result.error = ErrorCode.ASR_EMPTY
        await _report_error(session.device_id, ErrorCode.ASR_EMPTY, "audio decode failed")
        await _speak(ws, session, CANNED_ASR_EMPTY, result)
        return result
    wav = audio_ops.pcm_to_wav(pcm, AUDIO_UP_RATE)

    # 2) ASR
    try:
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
        )
        return result

    # 字幕给音频通道（上游 stt 消息，屏幕显示识别结果）
    await ws.send_json(protocol.stt_message(result.text))

    # 3) 意图
    try:
        intent = await llm.parse_intent(result.text)
    except llm.IntentError as exc:
        result.error = exc.code
        logger.warning("pipeline: intent failed: %s %s", exc.code, exc.message)
        await _report_error(session.device_id, exc.code, exc.message)
        await _speak(ws, session, "没太明白，再说一次", result)
        return result

    result.intent = intent.intent

    # 4) 业务动作
    try:
        reply = await _dispatch(session.device_id, intent, result)
    except (KeyError, ValueError) as exc:
        logger.warning("pipeline: action failed: %s", exc)
        reply = "这个没弄成，稍后再试"

    # 5) 播报
    result.reply = reply
    await _speak(ws, session, reply, result)
    return result


async def _dispatch(device_id: str, intent: llm.Intent, result: UtteranceResult) -> str:
    kind = intent.intent

    if kind in ("todo_add", "alarm_set"):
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
        found = todos.find_open_by_title(device_id, intent.title)
        if found is None:
            return "没找到这条待办"
        todos.mark_done(device_id, int(found["id"]))
        await _push_todo(device_id)
        return intent.reply or f"好，{found['title']} 完成了"

    if kind == "todo_list":
        items = todos.list_open(device_id)
        if not items:
            return "今天没有待办，躺平"
        titles = "、".join(str(item["title"]) for item in items[:3])
        more = "" if len(items) <= 3 else f" 等 {len(items)} 件"
        return f"今天有 {len(items)} 件：{titles}{more}"

    if kind in ("query_weather", "query_schedule"):
        # T9 才接天气/日程真数据；现在明确告诉模型"没有数据"，不许编
        context = "（当前没有天气/日程数据，请如实说暂时查不到）"
        return await llm.answer(result.text, extra_context=context)

    if kind == "chitchat":
        return intent.reply or await llm.answer(result.text)

    if kind == "hermes_task":
        # T12 接 Hermes；先给明确反馈，不假装做完了
        await hub.send_control(device_id, protocol.ctrl_toast("info", "复杂的任务我还在学"))
        return "这个我暂时搞不定"

    if kind == "control":
        await hub.send_control(
            device_id,
            protocol.ctrl_toast("info", f"控制 {intent.target or '设备'} = {intent.value or '?'}"),
        )
        return "好"

    return "嗯"


async def _speak(ws, session, text: str, result: UtteranceResult) -> None:
    """TTS → 20ms Opus → 按节奏下行。"""
    from .ws import speak_packets  # 延迟导入避免循环依赖

    text = (text or "").strip()
    if not text:
        await speak_packets(ws, session, [])
        return
    try:
        pcm = await tts.synthesize_pcm(text)
    except tts.TtsError as exc:
        logger.warning("pipeline: tts failed: %s %s", exc.code, exc.message)
        result.error = result.error or exc.code
        await _report_error(session.device_id, exc.code, exc.message)
        await speak_packets(ws, session, [])
        return
    packets = audio_ops.encode_opus_packets(
        pcm, rate=AUDIO_DOWN_RATE, frame_ms=AUDIO_DOWN_FRAME_MS
    )
    result.packets = len(packets)
    await speak_packets(ws, session, packets)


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
