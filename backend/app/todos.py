"""待办 CRUD（云端真源，SQLite）。

约定（03 §5.5）：写入先落库 + 5 秒内可撤销（比"等确认再落库"更简单，断网也不丢），
撤销 = 删除该条（`todos.remove`）。设备侧 `ui.confirm` 卡负责给用户撤销的机会。
时间一律 ISO8601 带 +08:00 字符串，与 llm.TZ 一致。
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from .db import connect
from .llm import TZ

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def add(device_id: str, title: str, due_at: str | None = None, source: str = "voice") -> dict[str, Any]:
    if not title.strip():
        raise ValueError("title must not be empty")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO todos(device_id, title, due_at, done, source, created_at)"
            " VALUES(?,?,?,0,?,?)",
            (device_id, title.strip(), due_at, source, _now_iso()),
        )
        todo_id = cur.lastrowid
    logger.info("todo add: device=%s id=%s title=%r due=%s", device_id, todo_id, title, due_at)
    return get(device_id, int(todo_id))


def get(device_id: str, todo_id: int) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute(
            "SELECT id, title, due_at, done, source, created_at, done_at"
            " FROM todos WHERE device_id = ? AND id = ?",
            (device_id, todo_id),
        ).fetchone()
    if row is None:
        raise KeyError(f"todo {todo_id} not found for device {device_id}")
    return dict(row)


def list_open(device_id: str, limit: int = 5) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, due_at, done FROM todos"
            " WHERE device_id = ? AND done = 0"
            " ORDER BY (due_at IS NULL), due_at, id LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def list_done(device_id: str, limit: int = 10) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, due_at, done, done_at FROM todos"
            " WHERE device_id = ? AND done = 1 ORDER BY done_at DESC LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def mark_done(device_id: str, todo_id: int) -> dict[str, Any]:
    with connect() as conn:
        conn.execute(
            "UPDATE todos SET done = 1, done_at = ? WHERE device_id = ? AND id = ?",
            (_now_iso(), device_id, todo_id),
        )
    return get(device_id, todo_id)


def remove(device_id: str, todo_id: int) -> bool:
    """撤销用：删掉刚写入的那条。已删除/不存在返回 False。"""
    with connect() as conn:
        cur = conn.execute("DELETE FROM todos WHERE device_id = ? AND id = ?", (device_id, todo_id))
    removed = cur.rowcount > 0
    if removed:
        logger.info("todo removed (undo): device=%s id=%s", device_id, todo_id)
    return removed


def find_open_by_title(device_id: str, title: str) -> dict[str, Any] | None:
    """todo_done 时按标题模糊找人话说的那条（LLM 给的 title 不会完全一致）。"""
    if not title.strip():
        return None
    with connect() as conn:
        row = conn.execute(
            "SELECT id, title, due_at, done FROM todos"
            " WHERE device_id = ? AND done = 0 AND title LIKE ?"
            " ORDER BY (due_at IS NULL), due_at, id LIMIT 1",
            (device_id, f"%{title.strip()}%"),
        ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT id, title, due_at, done FROM todos"
                " WHERE device_id = ? AND done = 0"
                " ORDER BY (due_at IS NULL), due_at, id LIMIT 1",
                (device_id,),
            ).fetchone()
    return dict(row) if row else None

def cleanup_daily(device_id: str, now_iso: str | None = None) -> int:
    """每日固定时间清理（v2.4）：删除**已完成**与**已过期**（含未完成但过期的）。

    排序只按时间，已完成不挪位，所以清理是唯一的"离场"机制。
    返回删除条数。
    """
    now = now_iso or datetime.now(TZ).isoformat(timespec="seconds")
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM todos WHERE device_id = ?"
            " AND (done = 1 OR (due_at IS NOT NULL AND due_at < ?))",
            (device_id, now),
        )
    if cur.rowcount:
        logger.info("todo daily cleanup: removed %d items for %s", cur.rowcount, device_id)
    return cur.rowcount


def list_all(device_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """全部待办，**只按截止时间升序**（无截止排最后）；已完成不特殊对待。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, due_at, done, done_at FROM todos"
            " WHERE device_id = ?"
            " ORDER BY (due_at IS NULL), due_at, id LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]