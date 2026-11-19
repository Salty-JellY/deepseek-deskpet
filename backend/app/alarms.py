"""闹钟：云端真源 + 设备 NVS 镜像（ADR-004）。

版本号语义：`devices.alarm_version` 单调递增（初值 2），任何闹钟变更都在**同一事务**里 +1；
设备收到 `alarm.sync{version, items}` 后与本地 NVS 的版本比较，不等才重写。
"""
from __future__ import annotations

import logging
from typing import Any

from .db import connect
from .llm import TZ
from datetime import datetime

logger = logging.getLogger(__name__)

DEFAULT_VERSION = 2


def _ensure_device(conn, device_id: str) -> None:
    conn.execute(
        "INSERT INTO devices(device_id, alarm_version) VALUES(?,?)"
        " ON CONFLICT(device_id) DO NOTHING",
        (device_id, DEFAULT_VERSION),
    )


def get_version(device_id: str) -> int:
    with connect() as conn:
        _ensure_device(conn, device_id)
        row = conn.execute(
            "SELECT alarm_version FROM devices WHERE device_id = ?", (device_id,)
        ).fetchone()
    return int(row["alarm_version"]) if row else DEFAULT_VERSION


def list_items(device_id: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, at, label, repeat, enabled FROM alarms"
            " WHERE device_id = ? ORDER BY at LIMIT 20",
            (device_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add(device_id: str, at: str, label: str = "", repeat: str = "none") -> dict[str, Any]:
    with connect() as conn:
        _ensure_device(conn, device_id)
        cur = conn.execute(
            "INSERT INTO alarms(device_id, at, label, repeat, enabled) VALUES(?,?,?,?,1)",
            (device_id, at, label, repeat),
        )
        alarm_id = cur.lastrowid
        conn.execute(
            "UPDATE devices SET alarm_version = alarm_version + 1, last_seen = ?"
            " WHERE device_id = ?",
            (datetime.now(TZ).isoformat(timespec="seconds"), device_id),
        )
    logger.info("alarm added: device=%s id=%s at=%s", device_id, alarm_id, at)
    return next(a for a in list_items(device_id) if a["id"] == alarm_id)


def set_enabled(device_id: str, alarm_id: int, enabled: bool) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE alarms SET enabled = ? WHERE device_id = ? AND id = ?",
            (1 if enabled else 0, device_id, alarm_id),
        )
        if cur.rowcount:
            conn.execute(
                "UPDATE devices SET alarm_version = alarm_version + 1 WHERE device_id = ?",
                (device_id,),
            )
    return cur.rowcount > 0


def remove(device_id: str, alarm_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM alarms WHERE device_id = ? AND id = ?", (device_id, alarm_id)
        )
        if cur.rowcount:
            conn.execute(
                "UPDATE devices SET alarm_version = alarm_version + 1 WHERE device_id = ?",
                (device_id,),
            )
    return cur.rowcount > 0


def snapshot(device_id: str) -> tuple[int, list[dict[str, Any]]]:
    """返回 (version, items)，供 `alarm.sync` 下发。"""
    return get_version(device_id), list_items(device_id)
