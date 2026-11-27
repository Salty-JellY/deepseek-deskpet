"""日程：SQLite 增删查 + ICS 订阅导入（03 §5.7）。

ICS 只做「够用」的解析：VEVENT 里的 DTSTART / DTEND / SUMMARY / UID，
支持行折叠、带 Z 的 UTC 时间、纯日期（全天）、TZID 前缀（忽略时区名，统一按 Asia/Shanghai 处理）。
复杂重复规则（RRULE）先入库不展开 —— 展开逻辑等 T9 后半段再做。
"""
from __future__ import annotations

import logging
import re
from contextlib import closing
from datetime import date
from datetime import datetime, timedelta
from typing import Any, Iterable

from .db import connect
from .llm import TZ

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(TZ)


def add_event(
    device_id: str, title: str, start_at: str, end_at: str | None = None,
    all_day: bool = False, rrule: str | None = None,
) -> dict[str, Any]:
    if not title.strip():
        raise ValueError("title must not be empty")
    with closing(connect()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO events(device_id, title, start_at, end_at, all_day, rrule)"
            " VALUES(?,?,?,?,?,?)",
            (device_id, title.strip(), start_at, end_at, 1 if all_day else 0, rrule),
        )
        event_id = cur.lastrowid
    return get(device_id, int(event_id))


def get(device_id: str, event_id: int) -> dict[str, Any]:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT id, title, start_at, end_at, all_day, rrule FROM events"
            " WHERE device_id = ? AND id = ?",
            (device_id, event_id),
        ).fetchone()
    if row is None:
        raise KeyError(f"event {event_id} not found")
    return dict(row)


def list_day(device_id: str, date: str) -> list[dict[str, Any]]:
    """date 形如 2026-11-19。"""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT id, title, start_at, end_at, all_day FROM events"
            " WHERE device_id = ? AND substr(start_at, 1, 10) = ?"
            " ORDER BY all_day DESC, start_at",
            (device_id, date),
        ).fetchall()
    return [dict(r) for r in rows]


def day_snapshot(device_id: str, day: date) -> dict[str, Any]:
    """完整计数、最多三个详情；单个读事务，不展开 RRULE，涵盖跨日重叠。"""
    value = day.isoformat()
    midnight = value + "T00:00:00+08:00"
    where = "device_id=? AND substr(start_at,1,10)<=? AND (substr(start_at,1,10)=? OR end_at>?)"
    args = (device_id, value, value, midnight)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN")
        total = conn.execute("SELECT COUNT(*) FROM events WHERE " + where, args).fetchone()[0]
        items = conn.execute(
            "SELECT title,start_at,end_at,all_day FROM events WHERE " + where
            + " ORDER BY all_day DESC,start_at,id LIMIT 3", args,
        ).fetchall()
        repeating = conn.execute(
            "SELECT 1 FROM events WHERE device_id=? AND rrule IS NOT NULL AND rrule<>'' LIMIT 1", (device_id,),
        ).fetchone() is not None
    return {"total": total, "items": [dict(row) for row in items], "has_recurrence": repeating}


def list_month(device_id: str, month: str) -> list[dict[str, Any]]:
    """month 形如 2026-11。"""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT id, title, start_at, end_at, all_day FROM events"
            " WHERE device_id = ? AND substr(start_at, 1, 7) = ?"
            " ORDER BY start_at",
            (device_id, month),
        ).fetchall()
    return [dict(r) for r in rows]


def days_with_events(device_id: str, month: str) -> list[str]:
    """给日历网格画事件圆点用：返回该月有事件的日期（YYYY-MM-DD）。"""
    return sorted({row["start_at"][:10] for row in list_month(device_id, month)})


def delete_event(device_id: str, event_id: int) -> bool:
    with closing(connect()) as conn, conn:
        cur = conn.execute(
            "DELETE FROM events WHERE device_id = ? AND id = ?", (device_id, event_id)
        )
    return cur.rowcount > 0


# ---------------- ICS 解析 ----------------


def unfold(text: str) -> list[str]:
    """ICS 行折叠：以空格/Tab 开头的行是上一行的续行。"""
    lines: list[str] = []
    for raw in text.splitlines():
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw.rstrip("\r"))
    return lines


def parse_ics_datetime(value: str) -> tuple[datetime, bool]:
    """解析 DTSTART/DTEND 值，返回 (本地时间, 是否全天)。"""
    value = value.strip()
    all_day = False
    # 去掉可能的 TZID=...: 前缀
    if ":" in value and "TZID" in value:
        value = value.split(":", 1)[1]
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=TZ), True
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone_utc())
        return dt.astimezone(TZ), False
    if re.fullmatch(r"\d{8}T\d{6}", value):
        return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=TZ), all_day
    raise ValueError(f"unsupported DTSTART: {value!r}")


def timezone_utc():
    from datetime import timezone

    return timezone.utc


def parse_ics(text: str) -> list[dict[str, Any]]:
    """把 ICS 文本解析成事件字典列表。"""
    events: list[dict[str, Any]] = []
    inside = False
    current: dict[str, Any] = {}
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            inside = True
            current = {}
            continue
        if line == "END:VEVENT":
            inside = False
            if current.get("start_at"):
                events.append(current)
            continue
        if not inside:
            continue
        key, _, value = line.partition(":")
        key = key.split(";", 1)[0].upper()
        if key == "SUMMARY":
            current["title"] = value.strip()
        elif key == "UID":
            current["uid"] = value.strip()
        elif key == "DTSTART":
            try:
                dt, all_day = parse_ics_datetime(value)
            except ValueError:
                continue
            current["start_at"] = dt.isoformat(timespec="seconds")
            current["all_day"] = all_day
        elif key == "DTEND":
            try:
                dt, _ = parse_ics_datetime(value)
            except ValueError:
                continue
            current["end_at"] = dt.isoformat(timespec="seconds")
        elif key == "RRULE":
            current["rrule"] = value.strip()
    return events


def import_ics(device_id: str, text: str) -> int:
    """导入 ICS，按 (title, start_at) 去重。返回新增条数。"""
    added = 0
    for ev in parse_ics(text):
        title = (ev.get("title") or "").strip()
        start_at = ev.get("start_at")
        if not title or not start_at:
            continue
        with closing(connect()) as conn, conn:
            exists = conn.execute(
                "SELECT 1 FROM events WHERE device_id = ? AND title = ? AND start_at = ?",
                (device_id, title, start_at),
            ).fetchone()
            if exists:
                continue
            conn.execute(
                "INSERT INTO events(device_id, title, start_at, end_at, all_day, rrule)"
                " VALUES(?,?,?,?,?,?)",
                (
                    device_id,
                    title,
                    start_at,
                    ev.get("end_at"),
                    1 if ev.get("all_day") else 0,
                    ev.get("rrule"),
                ),
            )
            added += 1
    logger.info("ics import: %d new events for %s", added, device_id)
    return added


def summary_today(device_id: str) -> str:
    """主界面/日历页用的一句话摘要。"""
    today = _now().strftime("%Y-%m-%d")
    events = list_day(device_id, today)
    if not events:
        return "今天没有日程"
    return f"今天 {len(events)} 个日程"
