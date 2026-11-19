"""控制通道快照：重连后必须重发全量（ADR-002 §4.2）。

数据来源：
  - 待办：`todos.list_all()`（未完成按截止时间升序，已完成排最后）
  - 日历：`calendar`（当月事件 + 今日摘要 + 有事件的日期）
  - 天气：`weather` 的 15 分钟缓存，过期或缺失标 stale=True
  - 闹钟：`alarms.snapshot()`（版本号单调递增）

T9 起这些数据都是真的（此前是占位）。
"""
from __future__ import annotations

import logging
from datetime import datetime

from . import alarms, calendar, protocol, todos, weather
from .llm import TZ

logger = logging.getLogger(__name__)


def _today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def _month() -> str:
    return datetime.now(TZ).strftime("%Y-%m")


def todo_items(device_id: str, limit: int = 6) -> list[dict]:
    return [
        {"id": item["id"], "title": item["title"], "due_at": item["due_at"],
         "done": bool(item["done"])}
        for item in todos.list_all(device_id, limit=limit)
    ]


def todo_count(device_id: str) -> int:
    return sum(1 for item in todos.list_open(device_id, limit=200))


def prompt_text(device_id: str) -> str:
    """主界面提示行（云端下发，24h 换一次；此处按当前数据生成）。"""
    count = todo_count(device_id)
    events = len(calendar.list_day(device_id, _today()))
    if count and events:
        return f"今天 {count} 件事、{events} 个日程，别磨蹭哦"
    if count:
        return f"今天有 {count} 件事，别磨蹭哦"
    if events:
        return f"今天有 {events} 个日程"
    return "今天没事，躺平"


def snapshot_messages(device_id: str) -> list[dict]:
    """控制通道连上/重连后推送的全量快照（顺序固定，便于设备端按序消费）。"""
    month = _month()
    events = calendar.list_month(device_id, month)
    days = calendar.days_with_events(device_id, month)
    payload, stale = weather.get_cached_or_placeholder()
    version, items = alarms.snapshot(device_id)

    messages = [
        protocol.ui_prompt(prompt_text(device_id)),
        protocol.ui_todo(todo_items(device_id), _today()),
        protocol.ui_calendar(month, events, [{"date": d} for d in days]),
        protocol.ui_weather(payload, stale=stale),
        protocol.alarm_sync(version, items),
    ]
    logger.info(
        "snapshot: device=%s todos=%d events=%d weather_stale=%s alarms=%d v%d",
        device_id, len(messages[1]["items"]), len(events), stale, len(items), version,
    )
    return messages
