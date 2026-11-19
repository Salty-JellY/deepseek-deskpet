"""T5 验收：20 条中文语句的意图解析准确率（真实 DeepSeek function calling）。

判定口径：
  - intent 必须完全一致（硬指标）
  - 给了 title_contains 的，标题必须包含该关键词
  - 给了 when_* 的，时间必须落在期望的日期/小时（只对显式时间句校验；
    相对时间句"今晚八点"在当前时刻已过会被规则推到次日，这类不校验时间）
结果写 backend/checks/intent_accuracy.json（UTF-8）。
"""
import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import llm  # noqa: E402
from app.llm import TZ  # noqa: E402

OUT = Path(__file__).resolve().parent / "intent_accuracy.json"
NOW = datetime(2026, 11, 18, 21, 20, tzinfo=TZ)  # 周三晚


@dataclass
class Case:
    text: str
    intent: str
    title_contains: str | None = None
    when_date: str | None = None   # YYYY-MM-DD
    when_hour: int | None = None
    note: str = ""


CASES = [
    Case("明天下午三点提醒我交数据库作业", "todo_add", "数据库", (NOW + timedelta(days=1)).strftime("%Y-%m-%d"), 15),
    Case("记一下周五上午十点去校医院体检", "todo_add", "体检", None, None),
    Case("帮我记住今天要做完 UI 规范", "todo_add", None, None, None),
    Case("后天晚上八点给妈妈打个电话", "todo_add", "妈妈", (NOW + timedelta(days=2)).strftime("%Y-%m-%d"), 20),
    Case("下周一要交数据库期中报告，别忘了", "todo_add", "数据库", None, None),
    Case("提醒我下午两点取快递", "todo_add", "快递", None, None),
    Case("设一个明早七点的闹钟", "alarm_set", None, (NOW + timedelta(days=1)).strftime("%Y-%m-%d"), 7),
    Case("每天早上八点叫我起床", "alarm_set", None, None, None),
    Case("数据库作业做完了", "todo_done", None, None, None),
    Case("买电池这件事完成了吗，帮我勾掉", "todo_done", None, None, None),
    Case("我今天还有什么待办", "todo_list", None, None, None),
    Case("看看我的任务列表", "todo_list", None, None, None),
    Case("今天天气怎么样", "query_weather", None, None, None),
    Case("明天会下雨吗", "query_weather", None, None, None),
    Case("我明天有什么安排", "query_schedule", None, None, None),
    Case("这周还有什么课程", "query_schedule", None, None, None),
    Case("你觉得我今天该先干哪件事", "chitchat", None, None, None),
    Case("给我讲个笑话吧", "chitchat", None, None, None),
    Case("帮我把数学作业拍照整理成一份 markdown 笔记", "hermes_task", None, None, None),
    Case("把音量调到百分之四十", "control", None, None, None),
]


def score(case: Case, intent: llm.Intent) -> tuple[bool, list[str]]:
    problems: list[str] = []
    if intent.intent != case.intent:
        problems.append(f"intent {intent.intent} != {case.intent}")
    if case.title_contains and case.title_contains not in (intent.title or ""):
        problems.append(f"title {intent.title!r} missing {case.title_contains!r}")
    if case.when_date:
        if intent.when is None:
            problems.append("when is None")
        else:
            if intent.when.strftime("%Y-%m-%d") != case.when_date:
                problems.append(f"date {intent.when.strftime('%Y-%m-%d')} != {case.when_date}")
            if case.when_hour is not None and intent.when.hour != case.when_hour:
                problems.append(f"hour {intent.when.hour} != {case.when_hour}")
    return (not problems), problems


async def main() -> int:
    if not llm.settings.deepseek_api_key:
        print("no key (backend/.env)")
        return 2
    rows = []
    passed = 0
    for index, case in enumerate(CASES, 1):
        try:
            intent = await llm.parse_intent(case.text, now=NOW)
            ok, problems = score(case, intent)
        except llm.IntentError as exc:
            ok, problems = False, [f"error {exc.code}: {exc.message}"]
            intent = None
        passed += 1 if ok else 0
        rows.append(
            {
                "n": index,
                "text": case.text,
                "expect": case.intent,
                "got": intent.intent if intent else None,
                "title": intent.title if intent else None,
                "when": intent.when.isoformat() if intent and intent.when else None,
                "reply": intent.reply if intent else None,
                "ok": ok,
                "problems": problems,
            }
        )
        print(f"{index:2d} {'PASS' if ok else 'FAIL'}  expect={case.intent:15s} got={rows[-1]['got']}")

    summary = {
        "now": NOW.isoformat(),
        "total": len(CASES),
        "passed": passed,
        "accuracy": round(passed / len(CASES), 3),
        "threshold": 17,
        "verdict": "PASS" if passed >= 17 else "FAIL",
        "rows": rows,
    }
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\naccuracy = {passed}/{len(CASES)} = {summary['accuracy']:.1%} (threshold 17) -> {summary['verdict']}")
    return 0 if passed >= 17 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
