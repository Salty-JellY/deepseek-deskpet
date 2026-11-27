"""待办 CRUD（云端真源，SQLite）。

写入先落库；撤销的数据操作为删除该条（`todos.remove`）。
设备尚未消费 ui.confirm，撤销期限验证与完整交互另行交付。
时间一律 ISO8601 带 +08:00 字符串，与 llm.TZ 一致。
"""
from __future__ import annotations

import logging
from contextlib import closing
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
    with closing(connect()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO todos(device_id, title, due_at, done, source, created_at)"
            " VALUES(?,?,?,0,?,?)",
            (device_id, title.strip(), due_at, source, _now_iso()),
        )
        todo_id = cur.lastrowid
    logger.info("todo add: device=%s id=%s title=%r due=%s", device_id, todo_id, title, due_at)
    return get(device_id, int(todo_id))


def get(device_id: str, todo_id: int) -> dict[str, Any]:
    with closing(connect()) as conn, conn:
        row = conn.execute(
            "SELECT id, title, due_at, done, source, created_at, done_at"
            " FROM todos WHERE device_id = ? AND id = ?",
            (device_id, todo_id),
        ).fetchone()
    if row is None:
        raise KeyError(f"todo {todo_id} not found for device {device_id}")
    return dict(row)


def list_open(device_id: str, limit: int = 5) -> list[dict[str, Any]]:
    with closing(connect()) as conn, conn:
        rows = conn.execute(
            "SELECT id, title, due_at, done FROM todos"
            " WHERE device_id = ? AND done = 0"
            " ORDER BY (due_at IS NULL), due_at, id LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def list_done(device_id: str, limit: int = 10) -> list[dict[str, Any]]:
    with closing(connect()) as conn, conn:
        rows = conn.execute(
            "SELECT id, title, due_at, done, done_at FROM todos"
            " WHERE device_id = ? AND done = 1 ORDER BY done_at DESC LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def mark_done(device_id: str, todo_id: int) -> dict[str, Any]:
    with closing(connect()) as conn, conn:
        conn.execute(
            "UPDATE todos SET done = 1, done_at = ? WHERE device_id = ? AND id = ?",
            (_now_iso(), device_id, todo_id),
        )
    return get(device_id, todo_id)


def set_done(device_id: str, todo_id: int, done: bool) -> dict[str, Any] | None:
    """设备端双击勾选/取消：直接改真源，返回更新后的行；不存在返回 None。"""
    with closing(connect()) as conn, conn:
        cur = conn.execute(
            "UPDATE todos SET done = ?, done_at = ? WHERE device_id = ? AND id = ?",
            (1 if done else 0, _now_iso() if done else None, device_id, todo_id),
        )
    if cur.rowcount == 0:
        return None
    logger.info("todo set_done: device=%s id=%s done=%s", device_id, todo_id, done)
    return get(device_id, todo_id)


def remove(device_id: str, todo_id: int) -> bool:
    """撤销用：删掉刚写入的那条。已删除/不存在返回 False。"""
    with closing(connect()) as conn, conn:
        cur = conn.execute("DELETE FROM todos WHERE device_id = ? AND id = ?", (device_id, todo_id))
    removed = cur.rowcount > 0
    if removed:
        logger.info("todo removed (undo): device=%s id=%s", device_id, todo_id)
    return removed


class AmbiguousTodoError(ValueError):
    """标题匹配多条未完成待办，调用方必须请用户补充，不能任选一条。"""


def find_open_by_title(device_id: str, title: str) -> dict[str, Any] | None:
    """先找唯一完整标题，再找唯一字面子串；零匹配不回退，多匹配拒绝。"""
    title = title.strip()
    if not title:
        return None
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN")
        rows = conn.execute(
            "SELECT id, title, due_at, done FROM todos"
            " WHERE device_id = ? AND done = 0 AND title = ? COLLATE NOCASE LIMIT 2",
            (device_id, title),
        ).fetchall()
        if not rows:
            rows = conn.execute(
                "SELECT id, title, due_at, done FROM todos"
                " WHERE device_id = ? AND done = 0"
                " AND instr(lower(title), lower(?)) > 0 LIMIT 2",
                (device_id, title),
            ).fetchall()
    if len(rows) > 1:
        raise AmbiguousTodoError(title)
    return dict(rows[0]) if rows else None

def cleanup_daily(device_id: str, now_iso: str | None = None) -> int:
    """每日固定时间清理（v2.4）：删除**已完成**与**已过期**（含未完成但过期的）。

    排序只按时间，已完成不挪位，所以清理是唯一的"离场"机制。
    返回删除条数。
    """
    now = now_iso or datetime.now(TZ).isoformat(timespec="seconds")
    with closing(connect()) as conn, conn:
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
    with closing(connect()) as conn, conn:
        rows = conn.execute(
            "SELECT id, title, due_at, done, done_at FROM todos"
            " WHERE device_id = ?"
            " ORDER BY (due_at IS NULL), due_at, id LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def count_open(device_id: str) -> int:
    """完整未完成数；SQL 聚合，不把全部待办读进内存。"""
    with closing(connect()) as conn:
        return int(conn.execute(
            "SELECT COUNT(*) FROM todos WHERE device_id = ? AND done = 0",
            (device_id,),
        ).fetchone()[0])


def display_snapshot(device_id: str, limit: int) -> dict[str, Any]:
    """有限显示条目与完整计数来自同一读事务，超限不删数据（ADR-009）。"""
    if limit < 1:
        raise ValueError("display limit must be positive")
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN")
        counts = conn.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(done = 0), 0) AS open_count"
            " FROM todos WHERE device_id = ?",
            (device_id,),
        ).fetchone()
        rows = conn.execute(
            "SELECT id, title, due_at, done FROM todos WHERE device_id = ?"
            " ORDER BY (due_at IS NULL), due_at, id LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return {
        "items": [
            {"id": row["id"], "title": row["title"], "due_at": row["due_at"],
             "done": bool(row["done"])}
            for row in rows
        ],
        "total": int(counts["total"]),
        "open_count": int(counts["open_count"]),
    }
