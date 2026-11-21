"""T9 单测：天气缓存与归一化、日程/ICS、闹钟版本、待办当天清理。"""
import json
from datetime import datetime, timedelta

import httpx
import pytest

from app import alarms, calendar, db, todos, weather
from app.llm import TZ


@pytest.fixture(autouse=True)
def _schema():
    db.init_db()


# ---------------- weather ----------------

RAW = {
    "current": {
        "temperature_2m": 12.4,
        "apparent_temperature": 9.1,
        "weather_code": 3,
        "relative_humidity_2m": 82,
        "wind_speed_10m": 11.5,
        "wind_direction_10m": 315,
    },
    "daily": {
        "time": ["2026-11-19", "2026-11-20", "2026-11-21"],
        "weather_code": [3, 61, 0],
        "temperature_2m_max": [14, 16, 15],
        "temperature_2m_min": [7, 9, 8],
        "precipitation_probability_max": [70, 80, 10],
        "sunrise": ["06:52", "06:53", "06:54"],
        "sunset": ["17:24", "17:24", "17:23"],
    },
}


def test_describe_code():
    assert weather.describe_code(0) == "晴"
    assert weather.describe_code(61) == "小雨"
    assert weather.describe_code(12345) == "未知"
    assert weather.describe_code(None) == "未知"


def test_normalize_shape():
    payload = weather.normalize(RAW, fetched_at=datetime(2026, 11, 19, 7, 32, tzinfo=TZ))
    assert payload["now"]["temp"] == 12.4
    assert payload["now"]["text"] == "阴"
    assert payload["today"]["high"] == 14
    assert len(payload["days"]) == 3
    assert payload["days"][1]["text"] == "小雨"
    assert payload["days"][0]["rain"] == 70
    assert payload["fetched_at"].startswith("2026-11-19T07:32")


@pytest.mark.asyncio
async def test_refresh_caches_and_marks_fresh(monkeypatch):
    async def fake_fetch(timeout=10.0):
        return RAW

    monkeypatch.setattr(weather, "fetch_open_meteo", fake_fetch)
    payload, stale = await weather.refresh(force=True)
    assert stale is False
    assert payload["now"]["temp"] == 12.4
    # 第二次走缓存
    again, stale2 = await weather.refresh()
    assert stale2 is False
    assert again["fetched_at"] == payload["fetched_at"]


@pytest.mark.asyncio
async def test_refresh_failure_returns_stale_cache(monkeypatch):
    weather.save_cache(weather.normalize(RAW))

    async def boom(timeout=10.0):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(weather, "fetch_open_meteo", boom)
    payload, stale = await weather.refresh(force=True)
    assert stale is True
    assert payload is not None and payload["now"]["temp"] == 12.4


def test_cached_or_placeholder_when_empty():
    from app.db import connect

    with connect() as conn:
        conn.execute("DELETE FROM weather_cache")
    payload, stale = weather.get_cached_or_placeholder()
    assert stale is True
    assert payload["days"] == []

# ---------------- calendar ----------------

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:evt-1
SUMMARY:数据库系统 · 期中
DTSTART:20261119T010000Z
DTEND:20261119T030000Z
END:VEVENT
BEGIN:VEVENT
UID:evt-2
SUMMARY:组会（硬件
 综合训练）
DTSTART;TZID=Asia/Shanghai:20261119T150000
DTEND;TZID=Asia/Shanghai:20261119T160000
END:VEVENT
BEGIN:VEVENT
UID:evt-3
SUMMARY:校医院体检
DTSTART;VALUE=DATE:20261120
END:VEVENT
END:VCALENDAR
"""


def test_parse_ics_handles_utc_fold_tzid_allday():
    events = calendar.parse_ics(ICS)
    assert len(events) == 3
    titles = [e["title"] for e in events]
    assert titles[0] == "数据库系统 · 期中"
    assert titles[1] == "组会（硬件综合训练）"  # 折叠行被拼回
    # UTC 01:00 → +08:00 = 09:00
    assert events[0]["start_at"].startswith("2026-11-19T09:00")
    assert events[1]["start_at"].startswith("2026-11-19T15:00")
    assert events[2]["all_day"] is True


def test_import_ics_dedupes():
    device = "dev-cal"
    assert calendar.import_ics(device, ICS) == 3
    assert calendar.import_ics(device, ICS) == 0  # 再导一次不重复
    assert len(calendar.list_day(device, "2026-11-19")) == 2
    # summary 依赖"今天"，与真实日期无关的断言：只检查它是合法句式
    summary = calendar.summary_today(device)
    assert summary.startswith("今天") and summary.endswith("个日程") or summary == "今天没有日程"


def test_list_month_and_days():
    device = "dev-cal-month"
    calendar.import_ics(device, ICS)
    month_events = calendar.list_month(device, "2026-11")
    assert len(month_events) == 3
    assert calendar.days_with_events(device, "2026-11") == ["2026-11-19", "2026-11-20"]


def test_delete_event():
    device = "dev-cal-del"
    calendar.import_ics(device, ICS)
    ev = calendar.list_day(device, "2026-11-20")[0]
    assert calendar.delete_event(device, ev["id"]) is True
    assert calendar.delete_event(device, ev["id"]) is False


# ---------------- alarms ----------------

def test_alarm_version_monotonic():
    device = "dev-alarm"
    v0, items0 = alarms.snapshot(device)
    assert v0 == alarms.DEFAULT_VERSION and items0 == []
    alarms.add(device, "07:00", "起床", "weekday")
    v1, items1 = alarms.snapshot(device)
    assert v1 == v0 + 1 and len(items1) == 1
    alarms.set_enabled(device, items1[0]["id"], False)
    v2, items2 = alarms.snapshot(device)
    assert v2 == v1 + 1 and items2[0]["enabled"] == 0
    alarms.remove(device, items2[0]["id"])
    v3, items3 = alarms.snapshot(device)
    assert v3 == v2 + 1 and items3 == []


# ---------------- todo cleanup / 排序 ----------------

def test_daily_cleanup_removes_done_and_expired():
    """每日清理：已完成 + 已过期（含未完成但过期）都删；未过期与无截止的保留。"""
    device = "dev-cleanup"
    done_item = todos.add(device, "做完的", "2099-01-01T09:00:00+08:00")
    expired_open = todos.add(device, "过期没做", "2020-01-01T09:00:00+08:00")
    future_open = todos.add(device, "还没到期", "2099-12-31T09:00:00+08:00")
    no_due = todos.add(device, "无截止")
    todos.mark_done(device, done_item["id"])

    removed = todos.cleanup_daily(device, now_iso="2026-11-20T04:00:00+08:00")
    assert removed == 2
    remaining = {item["title"] for item in todos.list_all(device)}
    assert remaining == {"还没到期", "无截止"}
    assert expired_open["title"] not in remaining
    assert future_open["title"] in remaining
    assert no_due["title"] in remaining


def test_list_all_sorted_by_due_time_only():
    """排序只看截止时间；已完成不特殊对待（不再挪到末尾）。"""
    device = "dev-listall"
    late = todos.add(device, "晚", "2026-11-20T18:00:00+08:00")
    early = todos.add(device, "早", "2026-11-20T08:00:00+08:00")
    no_due = todos.add(device, "无截止")
    todos.mark_done(device, early["id"])
    order = [item["title"] for item in todos.list_all(device)]
    assert order[0] == "早"
    assert order[1] == "晚"
    assert order[2] == "无截止"
