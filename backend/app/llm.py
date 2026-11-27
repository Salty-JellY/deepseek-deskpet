"""Flash 原生工具规划 + 有限历史对话（ADR-014/017）。

模型可执行 schema 由 tool_contracts 生成；旧 Intent/when 解析只供兼容
内部查询和旧回归使用，不再作为模型的工具目录。新截止由 todo_tools 校验。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import httpx

from .config import settings
from .conversation import MAX_CHARS, MAX_TURNS
from .protocol import ErrorCode
from .profiles import AssistantProfile, DEFAULT_PROFILE

logger = logging.getLogger(__name__)

CHAT_PATH = "/chat/completions"
MAX_INPUT_CHARS = 2000
MAX_ANSWER_CHARS = 400
INTENT_MAX_TOKENS = 1024
ANSWER_MAX_TOKENS = 4096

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
    "control",
]

ANSWER_PROMPT = (
    "认真理解问题，给出准确、有用、自然的中文回答。"
    "知识问答、计算、推理、分析、写作和简短代码问题由你直接处理，不能因问题复杂就推给其他助手。"
    "需要承接最近对话里的追问、纠正和指代；用户要求换话题时跟随。"
    "用户正在听语音：先说结论，再给关键理由，控制篇幅，便于听完后继续追问。"
    "复杂问题分步讲重点，用户可继续追问；不使用Markdown加粗、表格和代码围栏，少用长列表和不适合朗读的符号。"
    "不要把内部思考过程当成回答输出。"
    "本轮没有联网搜索、浏览网页、运行代码或操作外部服务的工具；"
    "不要谎称已搜索、已执行、已写入或已设置成功。可以提供方案、解释和代码示例，"
    "需要最新事实且没有数据时明确说需要查询，不能编造。"
    "设备业务是否成功以服务端的实际结果为准，不要把历史确认当成当前数据库状态。"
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
    query_date: date | None = None
    query_scope: str = "day"
    location: str = ""

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "title": self.title,
            "when": self.when.isoformat() if self.when else None,
            "repeat": self.repeat,
            "target": self.target,
            "value": self.value,
            "reply": self.reply,
            "query_date": self.query_date.isoformat() if self.query_date else None,
            "query_scope": self.query_scope,
            "location": self.location,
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
    querying = intent in ("query_weather", "query_schedule")
    query_date = None
    scope = arguments.get("query_scope", "day")
    if querying:
        if scope not in ("day", "unsupported"):
            scope = "unsupported"
        raw_date = arguments.get("query_date")
        try:
            if raw_date is not None:
                if not isinstance(raw_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
                    raise ValueError("expected YYYY-MM-DD")
                query_date = date.fromisoformat(raw_date)
            elif arguments.get("when"):
                # 兼容旧分类字段，但不套用写入用的“过去时间 +1 天”。
                value = datetime.fromisoformat(arguments["when"])
                query_date = (value.replace(tzinfo=TZ) if value.tzinfo is None else value.astimezone(TZ)).date()
            else:
                query_date = now.astimezone(TZ).date()
        except (ValueError, TypeError) as exc:
            raise IntentError(ErrorCode.INTENT_LOW_CONF, "invalid query date") from exc
    return Intent(
        intent=intent,
        title=str(arguments.get("title") or "").strip(),
        when=None if querying else _parse_when(arguments.get("when"), now),
        repeat=repeat,
        target=str(arguments.get("target") or "").strip(),
        value=str(arguments.get("value") or "").strip(),
        reply=str(arguments.get("reply") or "").strip(),
        raw=arguments,
        query_date=query_date,
        query_scope=scope if querying else "day",
        location=str(arguments.get("location") or "").strip()[:80] if querying else "",
    )


def _conversation_messages(text: str, history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    if not text.strip() or len(text) > MAX_INPUT_CHARS:
        raise IntentError(ErrorCode.INTENT_LOW_CONF, "input empty or exceeds 2000 characters")
    messages = []
    chars = 0
    # 防止内部调用传入无界历史；仅接受最近的完整 user/assistant 轮次。
    recent = (history or [])[-MAX_TURNS * 2:]
    pairs = []
    for index in range(0, len(recent) - 1, 2):
        user, assistant = recent[index:index + 2]
        if (user.get("role") != "user" or assistant.get("role") != "assistant"
                or not isinstance(user.get("content"), str) or not isinstance(assistant.get("content"), str)):
            continue
        pairs.append((user["content"], assistant["content"]))
    for user, assistant in reversed(pairs):
        size = len(user) + len(assistant)
        if chars + size > MAX_CHARS:
            break
        messages[0:0] = [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
        chars += size
    return messages + [{"role": "user", "content": text}]


async def _chat(body: dict, *, phase: str, timeout_s: float) -> dict:
    """统一 HTTP/响应检查，不重试，避免一次录音悄悄增加模型调用。"""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout_s):
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_s)) as client:
                resp = await client.post(settings.deepseek_base_url + CHAT_PATH, headers=_headers(), json=body)
    except (httpx.TimeoutException, TimeoutError) as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"{phase} timeout") from exc
    except httpx.HTTPError as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"{phase} transport error") from exc
    if resp.status_code in (401, 403):
        raise IntentError(ErrorCode.AUTH_FAILED, f"{phase} auth failed: HTTP {resp.status_code}")
    if resp.status_code == 429:
        raise IntentError(ErrorCode.RATE_LIMITED, f"{phase} rate limited")
    if resp.status_code >= 400:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"{phase} HTTP {resp.status_code}")
    try:
        data = resp.json()
        choice = data["choices"][0]
        message = choice["message"]
        if not isinstance(message, dict):
            raise ValueError("message must be an object")
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"{phase} invalid response") from exc
    usage = data.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}
    logger.info(
        "llm %s: model=%s elapsed_ms=%d input_tokens=%s output_tokens=%s finish=%s",
        phase, body["model"], int((time.monotonic() - started) * 1000),
        usage.get("prompt_tokens"), usage.get("completion_tokens"), choice.get("finish_reason"),
    )
    if choice.get("finish_reason") == "length":
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, f"{phase} token budget exhausted")
    return message


def spoken_answer(text: str, *, max_chars: int = MAX_ANSWER_CHARS) -> str:
    """播报有硬上限，尽可能在句末截断；不对内部思考内容调用。"""
    # 清理语音不需要的加粗标记；保留 a**b**c 等代码/数学表达式。
    text = re.sub(r"(?<![\w*])\*\*([^\s*](?:[^*]*?[^\s*])?)\*\*(?![\w*])", r"\1", text.strip())
    max_chars = max(80, min(MAX_ANSWER_CHARS, max_chars))
    if len(text) <= max_chars:
        return text
    prefix = text[:max_chars - 1]
    end = max(prefix.rfind(mark) for mark in ("。", "！", "？", "\n"))
    if end >= max_chars // 2:
        return prefix[:end + 1].rstrip()
    return prefix.rstrip() + "…"


async def parse_intent(
    text: str, *, now: datetime | None = None, history: list[dict[str, str]] | None = None
) -> Intent:
    """Flash 从真实工具目录选择至多四个动作；不执行模型的自由文本。"""
    from .tool_contracts import schemas, validate_calls

    now = now or datetime.now(TZ)
    body = {
        "model": settings.deepseek_model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是桌面助手的工具规划器。只处理最新一句，历史仅用于指代，不能重放旧操作。"
                    "选择提供的真实工具，最多4个，按用户要求的顺序。不要输出执行成功文案；实际执行由服务器完成。"
                    "知识/建议/解释/假设/引用选chat；用户问你能做什么选capabilities。"
                    "删除/清空不等于勾选完成；全部删除用todo_delete(scope=all)，"
                    "只清已完成用scope=filtered,status=done。清一下未说明范围，选clarify询问。"
                    "更新单条用完整标题或最近真实查询的position，刚才那条用last，不编ID。"
                    "只有最新一句明确要求执行才写入；否定指令不能执行；不要用旧聊天里的成功当当前事实。"
                      "确认删除/取消与撤销按最近一项业务域选择todo_confirm/todo_undo或alarm_confirm/alarm_undo，单独调用；不要误操作另一类数据。"
                    "多个新增分别调用todo_add，超过4个让用户分开说。"
                    "due_at用明确的未来ISO8601本地时间；时间不明确选clarify，未说时间新增留null。"
                    "更新due_at省略=不改，null=取消截止；new_title是新标题，title是原标题。"
                    "查询用真实query_date/due_date YYYY-MM-DD，昨天不顺延；多日天气/日程用unsupported范围。"
                      "到点叫我/提醒我用alarm工具，不写成待办；倒计时页面、打开页面、音乐和主题仍用unsupported。"
                      "单次闹钟at用完整未来日期T时分秒+08:00，相对分钟保留当前秒；重复闹钟用HH:MM和daily/weekday/weekend，工作日指周一到周五。"
                      "闹钟缺上午下午或必要时间先澄清，明确过去日期拒绝不能改成明天。"
                      "闹钟查询/继续/改名/启停/删除用alarm工具；确认删除闹钟用alarm_confirm，撤销闹钟用alarm_undo，不能误用待办的确认/撤销。"
                    "普通一次性记事可用todo_add，回复会说明截止不等于响铃。"
                    "查真实状态用device_status，音量/亮度用对应工具，增减一点默认10，绝对值和增减不能同时提供。"
                    + f"\n当前时间：{now.isoformat(timespec='seconds')}（Asia/Shanghai）"
                ),
            },
        ] + _conversation_messages(text, history),
        "tools": schemas(),
        "tool_choice": "auto",
        "temperature": 0,
        "thinking": {"type": "disabled"},
        "max_tokens": INTENT_MAX_TOKENS,
    }
    message = await _chat(body, phase="intent", timeout_s=20.0)
    calls = message.get("tool_calls") or []
    if not calls:
        # 分类器没调用工具也不直接播它的简短文本，交给正式对话回答。
        logger.warning("intent: model returned no tool_calls, route to conversation")
        return Intent(intent="chitchat")

    try:
        plan = []
        for call in calls:
            function = call["function"]
            raw_args = function.get("arguments") or "{}"
            arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            if not isinstance(arguments, dict):
                raise ValueError("tool arguments must be an object")
            plan.append({"name": function["name"], "arguments": arguments})
        validate_calls(plan)
    except (ValueError, KeyError, TypeError) as exc:
        raise IntentError(ErrorCode.INTENT_LOW_CONF, "bad intent tool arguments") from exc
    logger.info("tool plan: names=%s count=%s", [call["name"] for call in plan], len(plan))
    if len(plan) == 1 and plan[0]["name"] == "chat":
        return Intent(intent="chitchat")
    return Intent(intent="tool_plan", raw={"calls": plan})


async def answer(
    text: str, *, extra_context: str = "", history: list[dict[str, str]] | None = None,
    now: datetime | None = None,
    profile: AssistantProfile = DEFAULT_PROFILE,
) -> str:
    """普通问题直接由 Flash 思考回答，不调用外部代理，不播 reasoning_content。"""
    now = now or datetime.now(TZ)
    system = (
        f"助手名称：{profile.name}\n用户设定的人设与表达偏好：\n{profile.persona}\n"
        + ANSWER_PROMPT
        + f"\n本轮回答最多{profile.reply_limit}字，先结论后理由，适合朗读。"
        + f"\n当前时间：{now.isoformat(timespec='seconds')}（Asia/Shanghai）"
    )
    if extra_context:
        system += "\n当前服务端提供的本地数据说明：\n" + extra_context[:2000]
    body = {
        "model": settings.deepseek_model,
        "messages": [{"role": "system", "content": system}] + _conversation_messages(text, history),
        "thinking": {"type": "enabled" if profile.thinking else "disabled"},
        "max_tokens": ANSWER_MAX_TOKENS if profile.thinking else 1024,
    }
    if profile.thinking:
        body["reasoning_effort"] = "high"
    message = await _chat(body, phase="answer", timeout_s=30.0)
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise IntentError(ErrorCode.UPSTREAM_TIMEOUT, "answer returned no final content")
    return spoken_answer(content, max_chars=profile.reply_limit)
