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
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        llm.httpx,
        "AsyncClient",
        lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}),
    )
    monkeypatch.setattr(llm.settings, "deepseek_api_key", "k")


@pytest.mark.asyncio
async def test_parse_intent_from_tool_call(monkeypatch):
    """真实响应形状（2026-11-18 探测）：arguments 是 JSON 字符串。"""
    arguments = {
        "intent": "alarm_set",
        "title": "交数据库作业",
        "when": "2026-11-19T15:00:00+08:00",
        "repeat": "none",
        "reply": "好的，明天下午三点提醒你交数据库作业",
    }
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
                            "function": {"name": "parse_intent", "arguments": json.dumps(arguments, ensure_ascii=False)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
    }
    _patch_chat(monkeypatch, payload)
    intent = await llm.parse_intent("明天下午三点提醒我交数据库作业", now=NOW)
    assert intent.intent == "alarm_set"
    assert intent.title == "交数据库作业"
    assert intent.when == datetime(2026, 11, 19, 15, 0, tzinfo=TZ)
    assert intent.reply.startswith("好的")


@pytest.mark.asyncio
async def test_parse_intent_without_tool_calls_degrades(monkeypatch):
    payload = {
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "你好呀"}, "finish_reason": "stop"}]
    }
    _patch_chat(monkeypatch, payload)
    intent = await llm.parse_intent("你好", now=NOW)
    assert intent.intent == "chitchat"
    assert intent.reply == "你好呀"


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
