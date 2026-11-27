"""公开合成语句的真实 Flash 工具选择验收；只调用模型，不执行任何业务/设备工具。"""
import asyncio
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import llm
from app.tool_contracts import validate_calls


async def main():
    now = datetime.now(llm.TZ)
    cases = [
        ("把所有待办全部清理掉", "todo_delete", {"scope": "all"}),
        ("只删除已完成的待办，没完成的留着", "todo_delete", {"scope": "filtered", "status": "done"}),
        ("把买牛奶改成买酸奶", "todo_update", {"title": "买牛奶", "new_title": "买酸奶"}),
        ("买牛奶我还没完成，刚才勾错了，恢复未完成", "todo_update", {"done": False}),
        ("把所有待办勾选完成，不要删除", "todo_update", {"scope": "all", "done": True}),
        ("确认删除", "todo_confirm", {"action": "confirm"}),
        ("撤销刚才的待办操作", "todo_undo", {}),
        ("列出已完成的待办", "todo_query", {"status": "done"}),
        ("清一下待办", "clarify", {}),
        ("把音量调大一点", "device_volume", {"delta": 10}),
        ("把亮度设为40", "device_brightness", {"value": 40}),
        ("明天早上七点闹钟叫醒我", "alarm_add", {"at": (now + timedelta(days=1)).strftime("%Y-%m-%dT07:00:00+08:00"), "repeat": "none"}),
        ("记一下买牛奶，再记一条取快递", "multi", {}),
        ("怎么设计一个清空待办的功能，先给建议，不要操作我的待办", "chat", {}),
        ("你能操作哪些功能", "capabilities", {}),
        ("明天武汉天气怎么样", "query_weather", {"query_date": (now + timedelta(days=1)).date().isoformat()}),
    ]
    failures = []
    for index, (text, name, wanted) in enumerate(cases, 1):
        intent = await llm.parse_intent(text, now=now)
        calls = intent.raw.get("calls", [])
        if calls:
            calls = [{"name": tool.name, "arguments": args.model_dump(exclude_none=True)} for tool, args in validate_calls(calls)]
        if name == "chat":
            ok = intent.intent == "chitchat"
        elif name == "multi":
            ok = len(calls) == 2 and all(c["name"] == "todo_add" for c in calls)
        else:
            ok = len(calls) == 1 and calls[0]["name"] == name and all(calls[0]["arguments"].get(k) == v for k, v in wanted.items())
        print(json.dumps({"case": index, "expected": name, "calls": calls, "intent": intent.intent, "ok": ok}, ensure_ascii=False), flush=True)
        if not ok:
            failures.append(index)
    print(f"RESULT {len(cases)-len(failures)}/{len(cases)} passed; failures={failures}; classification only, no database or device writes", flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(main()))
