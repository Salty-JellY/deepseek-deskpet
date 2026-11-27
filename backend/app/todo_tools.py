"""带版本的待办工具：事务、分页指代、批量确认与最近一次语音撤销。"""
from __future__ import annotations

import logging
import re
import secrets
import time
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .db import connect
from . import action_domains
from .llm import TZ
from .tool_contracts import Add, Query, Select

logger = logging.getLogger(__name__)
STATE_LIMIT = 16
UNDO_SECONDS = 300
CONFIRM_SECONDS = 60
COLS = "id,title,due_at,done,source,created_at,done_at"


@dataclass
class Context:
    touched: float = 0
    revision: int = -1
    page_ids: list[int] = field(default_factory=list)
    query: Query | None = None
    offset: int = 0
    last_id: int | None = None
    pending: dict | None = None


_contexts: OrderedDict[str, Context] = OrderedDict()


def context(device: str) -> Context:
    now = time.monotonic()
    for key in list(_contexts):
        if now - _contexts[key].touched >= UNDO_SECONDS:
            del _contexts[key]
    state = _contexts.setdefault(device, Context())
    state.touched = now
    _contexts.move_to_end(device)
    while len(_contexts) > STATE_LIMIT:
        _contexts.popitem(last=False)
    return state


def revision(conn, device: str) -> int:
    row = conn.execute("SELECT version FROM todo_versions WHERE device_id=?", (device,)).fetchone()
    return int(row[0]) if row else 0


def _day(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("请说清具体日期")
    return date.fromisoformat(value).isoformat()


def due(value: str | None) -> str | None:
    if value is None:
        return None
    # Explicit past deadlines are rejected, not silently moved a day forward.
    parsed = datetime.fromisoformat(value)
    parsed = parsed.replace(tzinfo=TZ) if parsed.tzinfo is None else parsed.astimezone(TZ)
    now = datetime.now(TZ)
    if parsed < now or parsed > now + timedelta(days=365):
        raise ValueError("截止时间需在未来一年内，请重新说明")
    return parsed.isoformat(timespec="seconds")


def semantic_check(args) -> None:
    if getattr(args, "due_date", None):
        _day(args.due_date)
    if getattr(args, "query_date", None):
        _day(args.query_date)
    if "due_at" in args.model_fields_set:
        due(args.due_at)
    if isinstance(args, Add) and not args.title.strip():
        raise ValueError("标题不能为空")


def _filter(device: str, args) -> tuple[str, list]:
    parts, params = ["device_id=?"], [device]
    if args.status != "all":
        parts.append("done=?")
        params.append(int(args.status == "done"))
    if args.due_date:
        parts.append("substr(due_at,1,10)=?")
        params.append(_day(args.due_date))
    if args.overdue:
        parts.append("due_at IS NOT NULL AND due_at<?")
        params.append(datetime.now(TZ).isoformat(timespec="seconds"))
    return " AND ".join(parts), params


def _selection(conn, device: str, args: Select, state: Context) -> tuple[str, list]:
    where, params = _filter(device, args)
    if args.scope != "one":
        if args.title.strip():
            where += " AND instr(lower(title),lower(?))>0"
            params.append(args.title.strip())
        return where, params
    if args.position is not None or args.last:
        if state.revision != revision(conn, device):
            raise ValueError("待办已经变化，请重新查询或说完整标题")
        target = state.last_id if args.last else (state.page_ids[args.position - 1] if len(state.page_ids) >= args.position else None)
        if target is None:
            raise ValueError("没有可定位的最近条目，请说完整标题")
        return where + " AND id=?", params + [target]
    title = args.title.strip()
    if not title:
        raise ValueError("请说要操作的待办标题，或明确已完成、过期、全部的范围")
    rows = conn.execute(f"SELECT id FROM todos WHERE {where} AND title=? COLLATE NOCASE LIMIT 2", params + [title]).fetchall()
    if not rows:
        rows = conn.execute(f"SELECT id FROM todos WHERE {where} AND instr(lower(title),lower(?))>0 LIMIT 2", params + [title]).fetchall()
    if len(rows) > 1:
        raise ValueError("有多条待办符合，请查询后说序号或更完整的标题")
    return where + " AND id=?", params + [int(rows[0][0]) if rows else -1]


def _prune(conn) -> None:
    conn.execute("DELETE FROM todo_undo_targets WHERE device_id IN (SELECT device_id FROM todo_undo_meta WHERE expires_at<=?)", (time.time(),))
    conn.execute("DELETE FROM todo_undo_rows WHERE device_id IN (SELECT device_id FROM todo_undo_meta WHERE expires_at<=?)", (time.time(),))
    conn.execute("DELETE FROM todo_undo_meta WHERE expires_at<=?", (time.time(),))


def prune() -> None:
    with closing(connect()) as conn, conn:
        _prune(conn)


def _before(conn, device: str, where: str | None = None, params: list | None = None) -> str:
    _prune(conn)
    # Undo metadata is bounded to the same 16-device budget as conversation state.
    stale = conn.execute("SELECT device_id FROM todo_undo_meta WHERE device_id<>? ORDER BY expires_at DESC LIMIT -1 OFFSET 15", (device,)).fetchall()
    for row in stale:
        conn.execute("DELETE FROM todo_undo_rows WHERE device_id=?", (row[0],))
        conn.execute("DELETE FROM todo_undo_targets WHERE device_id=?", (row[0],))
        conn.execute("DELETE FROM todo_undo_meta WHERE device_id=?", (row[0],))
    conn.execute("DELETE FROM todo_undo_rows WHERE device_id=?", (device,))
    conn.execute("DELETE FROM todo_undo_targets WHERE device_id=?", (device,))
    if where is not None:
        conn.execute(f"INSERT INTO todo_undo_rows(device_id,{COLS}) SELECT device_id,{COLS} FROM todos WHERE {where}", params)
        conn.execute(f"INSERT INTO todo_undo_targets SELECT device_id,id FROM todos WHERE {where}", params)
    return secrets.token_hex(8)


def _after(conn, device: str, op: str, action: str, count: int, state: Context, last_id=None) -> dict:
    action_domains.mark(conn, device, "todo")
    action_domains.clear(device)
    version = revision(conn, device)
    conn.execute("INSERT OR REPLACE INTO todo_undo_meta VALUES(?,?,?,?)", (device, op, time.time() + UNDO_SECONDS, version))
    if action == "todo_add":
        conn.execute("INSERT INTO todo_undo_targets VALUES(?,?)", (device, last_id))
    state.revision, state.last_id, state.pending = version, last_id, None
    state.page_ids, state.query = [], None
    logger.info("tool action: device=%s operation_id=%s action=%s affected=%s version=%s", device, op, action, count, version)
    return {"changed": count, "operation_id": op, "version": version}


def query(device: str, args: Query) -> dict:
    state = context(device)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN")
        version = revision(conn, device)
        offset = 0
        if args.page == "next":
            if state.query is None or state.revision != version:
                raise ValueError("没有有效的上一页，或待办已变化，请重新查询")
            args, offset = state.query, state.offset
        where, params = _filter(device, args)
        if args.title.strip():
            where += " AND instr(lower(title),lower(?))>0"
            params.append(args.title.strip())
        total = int(conn.execute(f"SELECT COUNT(*) FROM todos WHERE {where}", params).fetchone()[0])
        rows = conn.execute(f"SELECT {COLS} FROM todos WHERE {where} ORDER BY (due_at IS NULL),due_at,id LIMIT 3 OFFSET ?", params + [offset]).fetchall()
    state.revision, state.query, state.offset = version, args, offset + len(rows)
    state.page_ids = [int(row["id"]) for row in rows]
    state.last_id = state.page_ids[0] if len(rows) == 1 else None
    label = {"open": "未完成", "done": "已完成", "all": "全部"}[args.status]
    if not rows:
        reply = f"符合条件的{label}待办共{total}件。" + ("已经说完了。" if total else "")
    else:
        titles = "；".join(f"{i + 1}，{row['title'][:24]}" + (f"，{row['due_at'][5:16].replace('T', ' ')}" if row['due_at'] else "") for i, row in enumerate(rows))
        reply = f"符合条件的{label}待办共{total}件。本页：{titles}。" + ("还有，可以说继续。" if state.offset < total else "")
    return {"reply": reply, "changed": 0, "total": total, "ids": state.page_ids}


def mutate(device: str, action: str, args, *, confirmed: bool = False, references: Context | None = None) -> dict:
    state = context(device)
    semantic_check(args)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if action == "todo_add":
            op = _before(conn, device)
            deadline = due(args.due_at)
            cur = conn.execute("INSERT INTO todos(device_id,title,due_at,done,source,created_at) VALUES(?,?,?,0,'voice',?)", (device, args.title.strip(), deadline, datetime.now(TZ).isoformat(timespec="seconds")))
            result = _after(conn, device, op, action, 1, state, cur.lastrowid)
            result["reply"] = f"记下了：{args.title.strip()[:30]}" + (f"，截止{deadline[5:16].replace('T', ' ')}，暂不支持到点响铃。" if deadline else "。")
            return result
        where, params = _selection(conn, device, args, references or state)
        if action == "todo_update":
            # Do not create an undo record or advance revision for idempotent requests.
            changes = []
            values = []
            if "done" in args.model_fields_set:
                changes.append("done IS NOT ?")
                values.append(int(args.done))
            if "new_title" in args.model_fields_set:
                changes.append("title IS NOT ?")
                values.append(args.new_title.strip())
            if "due_at" in args.model_fields_set:
                changes.append("due_at IS NOT ?")
                values.append(due(args.due_at))
            where += " AND (" + " OR ".join(changes) + ")"
            params += values
        count = int(conn.execute(f"SELECT COUNT(*) FROM todos WHERE {where}", params).fetchone()[0])
        if confirmed and (not state.pending or state.pending["until"] <= time.monotonic()
                          or action_domains.owner(device) != "todo"
                          or state.pending["version"] != revision(conn, device)
                          or state.pending["count"] != count):
            state.pending = None
            raise ValueError("确认已过期或待办已变化，请重新发起删除")
        if not count:
            return {"changed": 0, "reply": "没有需要修改的匹配待办。" if action == "todo_update" else "没有匹配的待办，没有删除。"}
        first = conn.execute(f"SELECT id,title FROM todos WHERE {where} LIMIT 1", params).fetchone()
        if action == "todo_delete" and args.scope != "one" and not confirmed:
            action_domains.claim(device, "todo")
            label = "全部" if args.scope == "all" else {"open": "未完成", "done": "已完成", "all": "符合筛选条件的"}[args.status]
            if args.title:
                label += f"、标题含{args.title[:20]}"
            if args.due_date:
                label += f"、{args.due_date}到期"
            if args.overdue:
                label += "、已过期"
            state.pending = {"args": args.model_dump(), "version": revision(conn, device), "count": count, "until": time.monotonic() + CONFIRM_SECONDS}
            return {"changed": 0, "pending": True, "count": count, "scope_label": label,
                    "reply": f"将删除{label}待办，共{count}件。请在60秒内说确认删除，或说取消。"}
        op = _before(conn, device, where, params)
        if action == "todo_delete":
            conn.execute(f"DELETE FROM todos WHERE {where}", params)
            reply = f"已删除{count}件待办。5分钟内可说撤销刚才的操作。"
        else:
            setters, values = [], []
            if "done" in args.model_fields_set:
                setters += ["done=?", "done_at=?"]
                values += [int(args.done), datetime.now(TZ).isoformat(timespec="seconds") if args.done else None]
            if "new_title" in args.model_fields_set:
                setters.append("title=?")
                values.append(args.new_title.strip())
            if "due_at" in args.model_fields_set:
                setters.append("due_at=?")
                values.append(due(args.due_at))
            conn.execute(f"UPDATE todos SET {','.join(setters)} WHERE {where}", values + params)
            details = []
            if "new_title" in args.model_fields_set:
                details.append(f"改名为{args.new_title.strip()[:30]}")
            if "done" in args.model_fields_set:
                details.append("标记完成" if args.done else "恢复未完成")
            if "due_at" in args.model_fields_set:
                details.append("取消截止时间" if args.due_at is None else f"截止改为{due(args.due_at)[5:16].replace('T', ' ')}")
            reply = f"已为{count}件待办" + "、".join(details) + "。"
        result = _after(conn, device, op, action, count, state, int(first["id"]) if count == 1 and action != "todo_delete" else None)
        if count == 1:
            result["title"] = first["title"]
            reply = f"{first['title'][:30]}：" + reply
        result["reply"] = reply
        return result


def confirm(device: str, action: str, text: str) -> dict:
    state = context(device)
    if action_domains.owner(device) not in (None, "todo"):
        return {"changed": 0, "reply": "当前待确认的是闹钟，不会执行旧待办删除。请说确认删除闹钟。"}
    if state.pending and action_domains.owner(device) is None:
        state.pending = None
    if action == "cancel":
        action_domains.clear(device)
        state.pending = None
        return {"changed": 0, "reply": "已取消待确认的删除。"}
    # A model-produced confirmation is insufficient: require the current spoken phrase.
    compact = re.sub(r"[\s，。！？、,.!?]", "", text)
    if not re.fullmatch(r"(?:好的?|是的)?确认(?:删除|清空)(?:全部待办|所有待办|这些待办|待办)?", compact):
        return {"changed": 0, "reply": "要执行这次删除，请明确说确认删除；不删除可说取消。"}
    pending = state.pending
    if not pending or pending["until"] <= time.monotonic():
        state.pending = None
        return {"changed": 0, "reply": "没有有效的待确认删除，请重新说明范围。"}
    return mutate(device, "todo_delete", Select.model_validate(pending["args"]), confirmed=True)


def undo(device: str) -> dict:
    state = context(device)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if not action_domains.undo_allowed(conn, device, "todo"):
            return {"changed": 0, "reply": "最近一次修改属于闹钟，不会撤销旧待办，请说撤销刚才的闹钟操作。"}
        _prune(conn)
        meta = conn.execute("SELECT * FROM todo_undo_meta WHERE device_id=?", (device,)).fetchone()
        if meta is None:
            return {"changed": 0, "reply": "没有5分钟内可撤销的语音待办操作。"}
        if meta["version"] != revision(conn, device):
            return {"changed": 0, "reply": "待办后来已被修改，这次不能撤销覆盖新数据。"}
        affected = int(conn.execute("SELECT COUNT(*) FROM todo_undo_targets WHERE device_id=?", (device,)).fetchone()[0])
        conn.execute("DELETE FROM todos WHERE device_id=? AND id IN (SELECT id FROM todo_undo_targets WHERE device_id=?)", (device, device))
        conn.execute(f"INSERT INTO todos(device_id,{COLS}) SELECT device_id,{COLS} FROM todo_undo_rows WHERE device_id=?", (device,))
        conn.execute("DELETE FROM todo_undo_rows WHERE device_id=?", (device,))
        conn.execute("DELETE FROM todo_undo_targets WHERE device_id=?", (device,))
        conn.execute("DELETE FROM todo_undo_meta WHERE device_id=?", (device,))
        conn.execute("DELETE FROM voice_action_domains WHERE device_id=?", (device,))
        state.pending, state.query, state.page_ids, state.last_id = None, None, [], None
        state.revision = revision(conn, device)
        logger.info("tool action: device=%s operation_id=%s action=undo version=%s", device, meta["operation_id"], state.revision)
        return {"changed": affected, "operation_id": meta["operation_id"], "reply": f"已撤销最近一次语音待办操作，恢复{affected}件待办的修改前状态。"}
