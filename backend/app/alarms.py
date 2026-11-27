"""Transactional alarm source and bounded local mirror contract (ADR-019)."""
from __future__ import annotations
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import re
from .db import connect

TZ = timezone(timedelta(hours=8))
DEFAULT_VERSION = 2
MAX_ITEMS = 20
MAX_INT = 2147483647
COLS = "id,at,label,repeat,enabled"

def now():
    return datetime.now(TZ)

def validate(at, label, repeat, enabled=True, *, future=False):
    if not isinstance(label, str) or not label.strip() or len(label.strip()) > 24 or len(label.strip().encode()) > 72 or any(ord(c) < 32 for c in label):
        raise ValueError("闹钟标题需1至24字且不含控制字符")
    if repeat not in ("none", "daily", "weekday", "weekend") or type(enabled) is not bool:
        raise ValueError("闹钟重复或启用状态不合法")
    if repeat == "none":
        if not isinstance(at, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00", at):
            raise ValueError("单次闹钟需要明确日期、时分秒和+08:00时区")
        dt = datetime.fromisoformat(at)
        if not 2020 <= dt.year <= 2099:
            raise ValueError("单次闹钟年份需在2020至2099之间")
        if future and enabled and not now() < dt <= now() + timedelta(days=365):
            raise ValueError("单次闹钟需在未来一年内，过去日期不会顺延")
    elif not isinstance(at, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at):
        raise ValueError("重复闹钟时间需为HH:MM")
    return {"at": at, "label": label.strip(), "repeat": repeat, "enabled": enabled}

def version(conn, device):
    row = conn.execute("SELECT alarm_version FROM devices WHERE device_id=?", (device,)).fetchone()
    return int(row[0]) if row else DEFAULT_VERSION

def _rows(conn, device):
    rows = [dict(r) for r in conn.execute(f"SELECT {COLS} FROM alarms WHERE device_id=? ORDER BY at,id", (device,))]
    if len(rows) > MAX_ITEMS:
        raise ValueError("旧闹钟超过20条，请先整理，未截断下发")
    for row in rows:
        if not 0 < row["id"] <= MAX_INT or row["enabled"] not in (0, 1):
            raise ValueError("旧闹钟ID或状态无效")
        row.update(validate(row["at"], row["label"], row["repeat"], bool(row["enabled"])))
    return rows

def message(ver, rows):
    if type(ver) is not int or not 1 <= ver <= MAX_INT:
        raise ValueError("闹钟版本超出设备范围")
    result = {"type": "alarm.sync", "version": ver, "items": rows}
    if len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()) > 4096:
        raise ValueError("闹钟快照超过4096字节")
    return result

def bump(conn, device):
    conn.execute("INSERT INTO devices(device_id,alarm_version) VALUES(?,?) ON CONFLICT DO NOTHING", (device, DEFAULT_VERSION))
    if version(conn, device) >= MAX_INT:
        raise ValueError("闹钟版本已到上限")
    conn.execute("UPDATE devices SET alarm_version=alarm_version+1 WHERE device_id=?", (device,))
    message(version(conn, device), _rows(conn, device))
    conn.execute("DELETE FROM alarm_results WHERE device_id=? AND alarm_id NOT IN (SELECT id FROM alarms WHERE device_id=?)", (device, device))
    return version(conn, device)

def snapshot(device_id):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN")
        ver, rows = version(conn, device_id), _rows(conn, device_id)
        message(ver, rows)
        return ver, rows

def get_version(device_id):
    with closing(connect()) as conn:
        return version(conn, device_id)

def list_items(device_id):
    return snapshot(device_id)[1]

def insert(conn, device, value):
    if conn.execute("SELECT COUNT(*) FROM alarms WHERE device_id=?", (device,)).fetchone()[0] >= MAX_ITEMS:
        raise ValueError("闹钟已有20条，请先删除不需要的闹钟")
    cur = conn.execute("INSERT INTO alarms(device_id,at,label,repeat,enabled) VALUES(?,?,?,?,?)", (device, value["at"], value["label"], value["repeat"], int(value["enabled"])))
    if cur.lastrowid > MAX_INT:
        raise ValueError("闹钟ID超出设备范围")
    return cur.lastrowid

def add(device_id, at, label="闹钟", repeat="none"):
    value = validate(at, label, repeat, future=True)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        ident = insert(conn, device_id, value)
        bump(conn, device_id)
        return {"id": ident, **value}

def set_enabled(device_id, alarm_id, enabled):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(f"SELECT {COLS} FROM alarms WHERE device_id=? AND id=?", (device_id, alarm_id)).fetchone()
        if row is None:
            return False
        validate(row["at"], row["label"], row["repeat"], enabled, future=True)
        if bool(row["enabled"]) != enabled:
            conn.execute("UPDATE alarms SET enabled=? WHERE device_id=? AND id=?", (int(enabled), device_id, alarm_id))
            bump(conn, device_id)
        return True

def remove(device_id, alarm_id):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute("DELETE FROM alarms WHERE device_id=? AND id=?", (device_id, alarm_id)).rowcount
        if changed:
            bump(conn, device_id)
        return bool(changed)

def occurrence(row, day: date):
    if row["repeat"] == "none":
        dt = datetime.fromisoformat(row["at"])
        return dt if dt.date() == day else None
    if (row["repeat"] == "weekday" and day.weekday() >= 5) or (row["repeat"] == "weekend" and day.weekday() < 5):
        return None
    hour, minute = map(int, row["at"].split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)

def record_result(device, ident, scheduled, status):
    states = ("reserved", "playing", "completed", "stopped", "missed", "failed", "muted")
    if type(ident) is not int or type(scheduled) is not int or status not in states:
        return False
    try:
        dt = datetime.fromtimestamp(scheduled, TZ)
    except (ValueError, OverflowError, OSError):
        return False
    with closing(connect()) as conn, conn:
        row = conn.execute(f"SELECT {COLS} FROM alarms WHERE device_id=? AND id=?", (device, ident)).fetchone()
        if row is None:
            return False
        try:
            validate(row["at"], row["label"], row["repeat"], bool(row["enabled"]))
            if occurrence(row, dt.date()) != dt:
                return False
        except (ValueError, TypeError):
            return False
        old = conn.execute("SELECT scheduled_at,status FROM alarm_results WHERE device_id=? AND alarm_id=?", (device, ident)).fetchone()
        if old and (old[0] > scheduled or (old[0] == scheduled and states.index(old[1]) >= states.index(status))):
            return False
        conn.execute("INSERT OR REPLACE INTO alarm_results VALUES(?,?,?,?)", (device, ident, scheduled, status))
        return True
