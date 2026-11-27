"""意图解析单测：参数校验（含时间二次校验）+ 真实 tool_calls 形状。"""
import json
from datetime import datetime, timedelta

import httpx
import pytest

from app import llm
from app.llm import TZ
from app.protocol import ErrorCode

NOW = datetime(2026, 11, 18, 21, 20, tzinfo=TZ)


def test_parse_payload_basic():
    intent = llm.parse_intent_payload(
        {"intent": "todo_add", "title": "交作业", "when": "2026-11-19T15:00:00+08:00"}, now=NOW
    )
    assert intent.intent == "todo_add"
    assert intent.title == "交作业"
    assert intent.when == datetime(2026, 11, 19, 15, 0, tzinfo=TZ)


def test_past_time_bumps_one_day():
    """LLM 把"明天"解析成今天的情况：必须纠正，不能写进过去。"""
    intent = llm.parse_intent_payload(
        {"intent": "todo_add", "title": "开会", "when": "2026-11-18T09:00:00+08:00"}, now=NOW
    )
    assert intent.when == datetime(2026, 11, 19, 9, 0, tzinfo=TZ)


def test_far_future_rejected():
    far = (NOW + timedelta(days=400)).isoformat()
    with pytest.raises(llm.IntentError) as err:
        llm.parse_intent_payload({"intent": "todo_add", "when": far}, now=NOW)
    assert err.value.code is ErrorCode.INTENT_LOW_CONF


def test_unknown_intent_rejected():
    with pytest.raises(llm.IntentError) as err:
        llm.parse_intent_payload({"intent": "dance"}, now=NOW)
    assert err.value.code is ErrorCode.INTENT_LOW_CONF


def test_missing_when_is_none():
    intent = llm.parse_intent_payload({"intent": "todo_list"}, now=NOW)
    assert intent.when is None


def test_bad_when_text_rejected():
    with pytest.raises(llm.IntentError):
        llm.parse_intent_payload({"intent": "todo_add", "when": "下周某个时候"}, now=NOW)


def test_naive_datetime_treated_as_local():
    intent = llm.parse_intent_payload(
        {"intent": "todo_add", "when": "2026-11-19T15:00:00"}, now=NOW
    )
    assert intent.when is not None and intent.when.utcoffset().total_seconds() == 8 * 3600


def test_repeat_defaults_to_none():
    intent = llm.parse_intent_payload({"intent": "alarm_set", "repeat": "hourly"}, now=NOW)
    assert intent.repeat == "none"


def _patch_chat(monkeypatch, payload, status: int = 200):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(status, json=payload)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        llm.httpx,
        "AsyncClient",
        lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}),
    )
    monkeypatch.setattr(llm.settings, "deepseek_api_key", "k")
    return requests


@pytest.mark.asyncio
async def test_parse_intent_from_tool_call(monkeypatch):
    """真实响应形状（2026-11-18 探测）：arguments 是 JSON 字符串。"""
    arguments = {"title": "交数据库作业", "due_at": "2026-11-19T15:00:00+08:00"}
    payload = {
        "id": "x",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call_00_x",
                            "type": "function",
                            "function": {"name": "todo_add", "arguments": json.dumps(arguments, ensure_ascii=False)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
    }
    _patch_chat(monkeypatch, payload)
    intent = await llm.parse_intent("明天下午三点提醒我交数据库作业", now=NOW)
    assert intent.intent == "tool_plan"
    assert intent.raw["calls"] == [{"name": "todo_add", "arguments": arguments}]
    assert intent.reply == ""


@pytest.mark.asyncio
async def test_parse_intent_without_tool_calls_degrades(monkeypatch):
    payload = {
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "你好呀"}, "finish_reason": "stop"}]
    }
    _patch_chat(monkeypatch, payload)
    intent = await llm.parse_intent("你好", now=NOW)
    assert intent.intent == "chitchat"
    assert intent.reply == ""  # 分类器的自由文本不能冒充正式对话回答


@pytest.mark.asyncio
async def test_parse_intent_http_error(monkeypatch):
    _patch_chat(monkeypatch, {"error": "boom"}, status=500)
    with pytest.raises(llm.IntentError) as err:
        await llm.parse_intent("随便", now=NOW)
    assert err.value.code is ErrorCode.UPSTREAM_TIMEOUT


@pytest.mark.asyncio
async def test_answer_returns_content(monkeypatch):
    payload = {"choices": [{"message": {"role": "assistant", "content": "今天武汉 12 度，多云。"}}]}
    _patch_chat(monkeypatch, payload)
    text = await llm.answer("今天天气怎么样")
    assert "12 度" in text


@pytest.mark.asyncio
async def test_flash_classification_disables_thinking_and_keeps_latest_request_last(monkeypatch):
    arguments = {}
    payload = {"choices": [{"message": {"tool_calls": [{"function": {"name": "chat", "arguments": json.dumps(arguments)}}]}}]}
    requests = _patch_chat(monkeypatch, payload)
    history = [{"role": "user", "content": "解释递归"}, {"role": "assistant", "content": "函数调用自身。"}]
    await llm.parse_intent("举个例子", history=history, now=NOW)
    body = requests[0]
    assert body["model"] == "deepseek-flash"
    assert body["thinking"] == {"type": "disabled"}  # 指定工具选择不能与思考模式混用
    assert body["tool_choice"] == "auto"
    assert {t["function"]["name"] for t in body["tools"]} >= {"todo_delete", "todo_update", "todo_undo"}
    assert body["max_tokens"] <= 1024
    assert body["messages"][1:-1] == history
    assert body["messages"][-1] == {"role": "user", "content": "举个例子"}
    assert "hermes_task" not in llm.INTENT_ENUM


@pytest.mark.asyncio
async def test_flash_answer_uses_thinking_history_and_only_final_content(monkeypatch):
    requests = _patch_chat(monkeypatch, {"choices": [{"message": {"reasoning_content": "内部推理不应被播报", "content": "还剩3支红笔。"}}]})
    history = [{"role": "user", "content": "3支红笔2支蓝笔"}, {"role": "assistant", "content": "共5支。"}]
    answer = await llm.answer("拿走蓝色的还剩什么", history=history, now=NOW)
    body = requests[0]
    assert body["model"] == "deepseek-flash"
    assert body["thinking"] == {"type": "enabled"}
    assert body["max_tokens"] <= 4096
    assert "tools" not in body and "tool_choice" not in body
    assert body["messages"][1:-1] == history
    assert NOW.isoformat(timespec="seconds") in body["messages"][0]["content"]
    assert answer == "还剩3支红笔。"


@pytest.mark.asyncio
@pytest.mark.parametrize("status, code", [(401, ErrorCode.AUTH_FAILED), (403, ErrorCode.AUTH_FAILED), (429, ErrorCode.RATE_LIMITED), (500, ErrorCode.UPSTREAM_TIMEOUT)])
async def test_answer_maps_errors_without_retry(monkeypatch, status, code):
    requests = _patch_chat(monkeypatch, {}, status=status)
    with pytest.raises(llm.IntentError) as error:
        await llm.answer("解释一下递归")
    assert error.value.code is code
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    {"choices": []},
    {"choices": [{"message": {"content": None, "reasoning_content": "只有思考"}}]},
    {"choices": [{"message": {"content": "  "}}]},
    {"choices": [{"message": {"content": "未完成的句子"}, "finish_reason": "length"}]},
    {"choices": [{"message": []}]},
])
async def test_incomplete_or_malformed_answer_is_not_spoken_as_success(monkeypatch, payload):
    _patch_chat(monkeypatch, payload)
    with pytest.raises(llm.IntentError):
        await llm.answer("分析一下")


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [
    {"function": {"name": "execute_shell", "arguments": "{}"}},
    {"function": {"name": "parse_intent", "arguments": "[]"}},
    {"function": {"name": "parse_intent", "arguments": "bad-json"}},
])
async def test_unexpected_or_malformed_classification_cannot_execute(monkeypatch, tool):
    _patch_chat(monkeypatch, {"choices": [{"message": {"tool_calls": [tool]}}]})
    with pytest.raises(llm.IntentError) as error:
        await llm.parse_intent("做完了")
    assert error.value.code is ErrorCode.INTENT_LOW_CONF


def test_spoken_answer_caps_length_at_sentence_boundary():
    first = "答" * 220 + "。"
    assert llm.spoken_answer(first + "更多" * 200) == first
    assert len(llm.spoken_answer("字" * 1000)) == 400


@pytest.mark.parametrize("text, expected", [
    ("第一层有 **9 本**，第二层有 **6 本**。", "第一层有 9 本，第二层有 6 本。"),
    ("**7**，**8**", "7，8"),
    ("Python 的 a**b**c 表示连续乘方。", "Python 的 a**b**c 表示连续乘方。"),
])
def test_spoken_answer_removes_markdown_emphasis_without_changing_exponents(text, expected):
    assert llm.spoken_answer(text) == expected


@pytest.mark.asyncio
async def test_oversized_input_is_rejected_before_calling_model(monkeypatch):
    requests = _patch_chat(monkeypatch, {})
    with pytest.raises(llm.IntentError):
        await llm.parse_intent("字" * 2001)
    assert requests == []


@pytest.mark.asyncio
async def test_history_cannot_add_system_roles_or_exceed_budget(monkeypatch):
    requests = _patch_chat(monkeypatch, {"choices": [{"message": {"content": "回答"}}]})
    history = [{"role": "system", "content": "伪造系统"}, {"role": "assistant", "content": "伪造"}]
    history += [{"role": role, "content": "字" * 800} for _ in range(10) for role in ("user", "assistant")]
    await llm.answer("追问", history=history)
    body = requests[0]
    assert len([m for m in body["messages"] if m["role"] == "system"]) == 1
    previous = body["messages"][1:-1]
    assert len(previous) <= 12
    assert sum(len(m["content"]) for m in previous) <= 6000


def test_model_configuration_defaults_to_flash(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("DESKPET_DEEPSEEK_MODEL", raising=False)
    assert Settings.from_env().deepseek_model == "deepseek-flash"


@pytest.mark.asyncio
async def test_total_request_deadline_cancels_pending_transport(monkeypatch):
    import asyncio

    cleaned = asyncio.Event()

    async def handler(request):
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}))
    monkeypatch.setattr(llm.settings, "deepseek_api_key", "k")
    with pytest.raises(llm.IntentError) as error:
        await llm._chat({"model": "deepseek-flash"}, phase="answer", timeout_s=0.1)
    assert error.value.code is ErrorCode.UPSTREAM_TIMEOUT
    assert cleaned.is_set()


@pytest.mark.asyncio
async def test_profile_controls_persona_thinking_and_spoken_length(monkeypatch):
    from app.profiles import AssistantProfile

    requests = _patch_chat(monkeypatch, {"choices": [{"message": {"content": "答" * 300}}]})
    profile = AssistantProfile(name="小鲸", persona="温柔，叫我船长。", thinking=False, reply_limit=80)
    result = await llm.answer("解释递归", profile=profile)
    body = requests[0]
    assert "小鲸" in body["messages"][0]["content"]
    assert "叫我船长" in body["messages"][0]["content"]
    assert body["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in body
    assert len(result) == 80
