"""DeepSeek Chat：意图解析（function calling）+ 快问快答。

端点：POST {base}/chat/completions（OpenAI 兼容）
实测（2026-11-18）：`tools` + `tool_choice=auto` 可用，返回
  choices[0].message.tool_calls[0].function.arguments = "{\"intent\":\"alarm_set\",...}"（字符串）
  choices[0].finish_reason = "tool_calls"
注意：`response_format={"type":"json_object"}` 要求 prompt 里出现 "json" 字样，否则 400，
因此这里统一走 function calling，不用 JSON mode。

`when` 的二次校验（03 §5.5）：解析出的时间早于现在 → 视为明天同一时间；超过 1 年 → 让用户重说。
这是硬性要求：LLM 的时间推断不可信，不能直接落库。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from .config import settings
from .protocol import ErrorCode

logger = logging.getLogger(__name__)

CHAT_PATH = "/chat/completions"
MODEL = "deepseek-chat"

# Asia/Shanghai 无夏令时，用固定 +08:00，免去 Windows 上 zoneinfo 需要 tzdata 的麻烦
TZ = timezone(timedelta(hours=8))

INTENT_ENUM = [
    "todo_add",
    "todo_done",
    "todo_list",
    "alarm_set",
    "query_weather",
    "query_schedule",
    "chitchat",
    "hermes_task",
    "control",
]

PARSE_INTENT_TOOL = {
    "type": "function",
    "function": {
        "name": "parse_intent",
        "description": "把用户的一句话解析成结构化意图。中文口语，时间是相对当前时间推算。",
        "parameters": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": INTENT_ENUM},
                "title": {"type": "string", "description": "待办/日程的标题，去掉时间与语气词"},
                "when": {
                    "type": "string",
                    "description": "ISO8601 带 +08:00 的本地时间；无法确定就不要填",
                },
                "repeat": {"type": "string", "enum": ["none", "daily", "weekly", "weekday"]},
                "target": {"type": "string", "description": "control 意图的目标：brightness/volume/page"},
                "value": {"type": "string"},
                "reply": {"type": "string", "description": "给用户的口头确认语，20 字以内"},
            },
            "required": ["intent"],
        },
    },
}

SYSTEM_PROMPT = (
    "你是桌面时钟助手「大肥鱼」的大脑。把用户的一句话解析成结构化意图，"
    "调用 parse_intent 工具，不要输出多余文字。"
    "规则：\n"
    "1) 记一件事、或提醒我在某个时间做一件事（一次性）→ todo_add，"
    "title 要精简（去掉时间和语气词），when 用 ISO8601 带 +08:00。\n"
    "2) 只有明确说「闹钟」「叫我起床」「每天/工作日/每周提醒」这类重复的到点响铃 → alarm_set。\n"
    "3) 问天气 → query_weather；问日程/课程/安排 → query_schedule。\n"
    "4) 查待办列表 → todo_list；说某件事做完了/勾掉 → todo_done。\n"
    "5) 征求建议、评价、闲聊、开放问题（即使提到今天/待办）→ chitchat。\n"
    "6) 需要查资料/写代码/多步任务 → hermes_task。\n"
    "7) 调亮度/音量/切页 → control，target 填 brightness/volume/page。\n"
    "8) 时间说不清就不要填 when，不要猜。reply 用中文，20 字内，口语化。"
)


class IntentError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Intent:
    intent: str
    title: str = ""
    when: datetime | None = None
    repeat: str = "none"
    target: str = ""
    value: str = ""
    reply: str = ""
    raw: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "title": self.title,
            "when": self.when.isoformat() if self.when else None,
            "repeat": self.repeat,
            "target": self.target,
            "value": self.value,
            "reply": self.reply,
        }


def _headers() -> dict[str, str]:
    if not settings.deepseek_api_key:
        raise IntentError(ErrorCode.AUTH_FAILED, "DESKPET_DEEPSEEK_KEY is not set")
    return {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Content-Type": "application/json",
    }


def _parse_when(raw: object, now: datetime) -> datetime | None:
    """解析并二次校验时间。

    - 无/空 → None
    - 早于 now → +1 天（"明天"被说成今天的情况）
    - 晚于 now + 365 天 → intent_low_conf（让用户重说）
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        # 只给了日期
        try:
            value = datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError as exc:
            raise IntentError(ErrorCode.INTENT_LOW_CONF, f"unparsable when: {raw!r}") from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=TZ)
    if value < now:
        value += timedelta(days=1)
    if value > now + timedelta(days=365):
        raise IntentError(ErrorCode.INTENT_LOW_CONF, f"when too far: {text}")
    return value


def parse_intent_payload(arguments: dict, now: datetime | None = None) -> Intent:
    """把 function calling 的参数转成 Intent（含枚举与时间校验）。"""
    now = now or datetime.now(TZ)
    intent = arguments.get("intent")
    if intent not in INTENT_ENUM:
        raise IntentError(ErrorCode.INTENT_LOW_CONF, f"unknown intent: {intent!r}")
    repeat = arguments.get("repeat")
    if repeat not in ("none", "daily", "weekly", "weekday"):
        repeat = "none"
    return Intent(
        intent=intent,
        title=str(arguments.get("title") or "").strip(),
        when=_parse_when(arguments.get("when"), now),
        repeat=repeat,
        target=str(arguments.get("target") or "").strip(),
        value=str(arguments.get("value") or "").strip(),
        reply=str(arguments.get("reply") or "").strip(),
        raw=arguments,
    )


async def parse_intent(text: str, *, now: datetime | None = None) -> Intent:
    """调 function calling 解析意图。"""
    now = now or datetime.now(TZ)
    url = settings.deepseek_base_url + CHAT_PATH
    body = {
        "model": MODEL,
        "messages": [
            {
                "role": "system",
                "content": SYSTEM_PROMPT + f"\n当前时间：{now.isoformat(timespec='seconds')}（Asia/Shanghai）",
            },
            {"role": "user", "content": text},
        ],
        "tools": [PARSE_INTENT_TOOL],
        "tool_choice": {"type": "function", "function": {"name": "parse_intent"}},
        "temperature": 0,
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as client:
            resp = await client.post(url, headers=_headers(), json=body)
    except httpx.TimeoutException as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"chat timeout: {exc}") from exc
    except httpx.HTTPError as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"chat transport error: {exc}") from exc

    if resp.status_code in (401, 403):
        raise IntentError(ErrorCode.AUTH_FAILED, f"chat auth failed: HTTP {resp.status_code}")
    if resp.status_code == 429:
        raise IntentError(ErrorCode.RATE_LIMITED, "chat rate limited")
    if resp.status_code >= 400:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"chat HTTP {resp.status_code}: {resp.text[:200]}")

    data = resp.json()
    message = (data.get("choices") or [{}])[0].get("message") or {}
    calls = message.get("tool_calls") or []
    if not calls:
        # 模型没调工具：降级成 chitiat（有文本就给 reply，避免静默失败）
        content = (message.get("content") or "").strip()
        logger.warning("intent: model returned no tool_calls, content=%r", content[:80])
        return Intent(intent="chitchat", reply=content[:40], raw={"content": content})

    raw_args = calls[0].get("function", {}).get("arguments") or "{}"
    try:
        arguments = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
    except ValueError as exc:
        raise IntentError(ErrorCode.INTENT_LOW_CONF, f"bad tool arguments: {raw_args[:120]}") from exc
    intent = parse_intent_payload(arguments, now=now)
    logger.info("intent: %s (%s)", intent.intent, intent.to_dict())
    return intent


async def answer(text: str, *, extra_context: str = "") -> str:
    """快问快答：普通 LLM 回复（给 chitchat / query_* 用）。"""
    url = settings.deepseek_base_url + CHAT_PATH
    system = (
        "你是桌面时钟助手「大肥鱼」，回答要口语化、简短（3 句以内），"
        "面向正在书桌前的人。不知道就说不知道，不要编。"
    )
    if extra_context:
        system += "\n可用的本地数据：\n" + extra_context
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ],
        "temperature": 0.3,
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as client:
            resp = await client.post(url, headers=_headers(), json=body)
    except httpx.TimeoutException as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"chat timeout: {exc}") from exc
    except httpx.HTTPError as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"chat transport error: {exc}") from exc
    if resp.status_code >= 400:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"chat HTTP {resp.status_code}: {resp.text[:200]}")
    content = ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return content.strip()
