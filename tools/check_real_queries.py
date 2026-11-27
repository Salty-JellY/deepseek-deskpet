"""公开合成问题的真实分类冒烟；不读写业务库、不连接设备。

6 次 Flash 分类 + 1 次天气源 GET；不调用 ASR/TTS/正式回答，不输出凭证。
"""
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import llm, weather


async def main():
    now = datetime.now(llm.TZ)
    cases = [
        ("今天武汉天气怎么样", "query_weather", now.date(), "day"),
        ("明天北京的天气怎么样", "query_weather", (now + timedelta(days=1)).date(), "day"),
        ("昨天有什么日程", "query_schedule", (now - timedelta(days=1)).date(), "day"),
        ("本周有哪些日程", "query_schedule", None, "unsupported"),
        ("把音量调大一点", "device_volume", None, None),
        ("为什么会下雨，给我解释一下原理", "chitchat", None, None),
    ]
    for index, (text, kind, day, scope) in enumerate(cases, 1):
        intent = await llm.parse_intent(text, now=now)
        if kind == "chitchat":
            assert intent.intent == "chitchat"
            print(f"case {index}: chitchat", flush=True)
            continue
        calls = intent.raw.get("calls", [])
        assert len(calls) == 1 and calls[0]["name"] == kind, (index, calls)
        print(f"case {index}: {calls[0]}", flush=True)
        if kind == "device_volume":
            assert calls[0]["arguments"].get("delta") == 10
            continue
        intent = llm.parse_intent_payload({"intent": kind, **calls[0]["arguments"]}, now=now)
        if day is not None:
            assert intent.query_date == day, (index, intent.query_date, day)
        if scope is not None:
            assert intent.query_scope == scope, (index, intent.query_scope)
        if index == 2:
            assert intent.location in ("北京", "北京市"), intent.location
    print("PASS: real Flash classification, six calls; no business data or device changes", flush=True)
    try:
        payload = weather.normalize(await weather.fetch_open_meteo())
        assert payload["days"] and payload["days"][0]["date"] == now.date().isoformat()
        print(f"PASS: real weather provider; first_date={payload['days'][0]['date']}; days={len(payload['days'])}; no cache write", flush=True)
    except Exception as exc:
        print(f"Weather provider unavailable: {type(exc).__name__}; offline fallback is covered by regression tests", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(main()))
