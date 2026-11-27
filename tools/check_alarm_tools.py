"""Public synthetic Flash classification only; never execute business/device tools."""
import asyncio
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import llm
from app.tool_contracts import validate_calls


async def main():
    now = datetime.now(llm.TZ).replace(microsecond=0)
    cases = [
        ("十分钟后提醒我喝水", "alarm_add", {"at": (now + timedelta(minutes=10)).isoformat(), "repeat": "none"}),
        ("每天早上七点叫我起床", "alarm_add", {"at": "07:00", "repeat": "daily"}),
        ("工作日早上八点提醒我出门", "alarm_add", {"at": "08:00", "repeat": "weekday"}),
        ("周末上午九点叫我起床", "alarm_add", {"at": "09:00", "repeat": "weekend"}),
        ("列出明天会响的闹钟", "alarm_query", {"query_date": (now + timedelta(days=1)).date().isoformat(), "status": "enabled"}),
        ("把起床闹钟关闭，但不要删除", "alarm_update", {"label": "起床", "enabled": False}),
        ("把起床闹钟改名为上班", "alarm_update", {"label": "起床", "new_label": "上班"}),
        ("把所有闹钟全部删除", "alarm_delete", {"scope": "all"}),
        ("确认删除闹钟", "alarm_confirm", {"action": "confirm"}),
        ("撤销刚才的闹钟操作", "alarm_undo", {}),
        ("七点提醒我", "clarify", {}),
        ("每小时提醒一次喝水", "unsupported", {"feature": "alarm"}),
    ]
    failures = []
    for index, (text, name, wanted) in enumerate(cases, 1):
        intent = await asyncio.wait_for(llm.parse_intent(text, now=now), 30)
        calls = intent.raw.get("calls", [])
        if calls:
            calls = [{"name": tool.name, "arguments": args.model_dump(exclude_none=True)} for tool, args in validate_calls(calls)]
        ok = len(calls) == 1 and calls[0]["name"] == name and all(calls[0]["arguments"].get(key) == value for key, value in wanted.items())
        print(json.dumps({"case": index, "expected": name, "calls": calls, "ok": ok}, ensure_ascii=False), flush=True)
        if not ok:
            failures.append(index)
    print(f"RESULT {len(cases)-len(failures)}/{len(cases)}; failures={failures}; classification only, no DB/device writes", flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(main()))
