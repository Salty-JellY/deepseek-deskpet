"""Alarm voice CRUD, stable references, confirmation and bounded undo."""
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
import json
import re
import secrets
import time

from . import action_domains, alarms
from .alarm_contracts import AlarmAdd, AlarmQuery, AlarmSelect
import logging

logger = logging.getLogger(__name__)
from .db import connect

@dataclass
class Context:
    touched: float = 0
    revision: int = -1
    page_ids: list[int] = field(default_factory=list)
    query: AlarmQuery | None = None
    offset: int = 0
    last_id: int | None = None
    pending: dict | None = None

_contexts: OrderedDict[str, Context] = OrderedDict()

def prune():
    with closing(connect()) as conn, conn:
        conn.execute("DELETE FROM alarm_undo WHERE expires_at<=?", (time.time(),))

def context(device):
    stamp = time.monotonic()
    for key in list(_contexts):
        if stamp - _contexts[key].touched >= 300:
            del _contexts[key]
    state = _contexts.setdefault(device, Context())
    state.touched = stamp
    _contexts.move_to_end(device)
    while len(_contexts) > 16:
        _contexts.popitem(last=False)
    return state

def semantic_check(args):
    if getattr(args, "query_date", None):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.query_date):
            raise ValueError("请指定日期")
        date.fromisoformat(args.query_date)
    if isinstance(args, AlarmAdd):
        alarms.validate(args.at, args.label, args.repeat, future=True)
    if "new_label" in args.model_fields_set:
        alarms.validate("07:00", args.new_label, "daily")
    if "at" in args.model_fields_set and not isinstance(args, AlarmAdd):
        value = args.at
        alarms.validate(value, "校验", "none" if value and "T" in value else "daily", future=True)

def filtered(rows, args):
    result = []
    for row in rows:
        if args.status != "all" and row["enabled"] != (args.status == "enabled"):
            continue
        if getattr(args, "label", "").strip() and args.label.casefold() not in row["label"].casefold():
            continue
        if getattr(args, "query_date", None) and alarms.occurrence(row, date.fromisoformat(args.query_date)) is None:
            continue
        result.append(row)
    return result

def query(device, args):
    state = context(device)
    ver, rows = alarms.snapshot(device)
    offset = 0
    if args.page == "next":
        if state.query is None or state.revision != ver:
            raise ValueError("没有有效的闹钟上一页或闹钟已变化，请重新查询")
        args, offset = state.query, state.offset
    rows = filtered(rows, args)
    page = rows[offset:offset + 3]
    state.revision, state.query, state.offset = ver, args, offset + len(page)
    state.page_ids = [row["id"] for row in page]
    state.last_id = page[0]["id"] if len(page) == 1 else None
    repeat_names = {"none": "单次", "daily": "每天", "weekday": "工作日", "weekend": "周末"}
    text = "；".join(f"{i+1}，{r['label']}，{r['at'].replace('T',' ')[:19]}，{repeat_names[r['repeat']]}，" + ("启用" if r["enabled"] else "停用") for i, r in enumerate(page))
    reply = f"符合条件的闹钟共{len(rows)}个。" + ("本页：" + text + "。" if page else "")
    if state.offset < len(rows):
        reply += "还有，可以说继续查询闹钟。"
    return {"changed": 0, "reply": reply, "total": len(rows), "ids": state.page_ids}

def selection(rows, args, state, ver):
    matches = filtered(rows, args)
    if args.scope != "one":
        return matches
    if args.position is not None or args.last:
        if state.revision != ver:
            raise ValueError("闹钟已变化，请重新查询或说完整标题")
        ident = state.last_id if args.last else (state.page_ids[args.position - 1] if len(state.page_ids) >= args.position else None)
        if ident is None:
            raise ValueError("没有最近可定位的闹钟，请查询后说序号")
        return [row for row in matches if row["id"] == ident]
    exact = [row for row in matches if row["label"].casefold() == args.label.strip().casefold()]
    matches = exact or matches
    if len(matches) > 1:
        raise ValueError("有多个匹配闹钟，请查询后说真实序号")
    return matches

def mutate(device, name, args, *, confirmed=False, references=None):
    semantic_check(args)
    state = context(device)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        ver, before = alarms.version(conn, device), alarms._rows(conn, device)
        if name == "alarm_add":
            value = alarms.validate(args.at, args.label, args.repeat, future=True)
            ident = alarms.insert(conn, device, value)
            count, last_id = 1, ident
            reply = f"已保存闹钟：{value['label']}，{value['at'].replace('T',' ')[:19]}。"
        else:
            targets = selection(before, args, references or state, ver)
            if confirmed and (not state.pending or state.pending["until"] <= time.monotonic() or state.pending["version"] != ver or state.pending["ids"] != [r["id"] for r in targets] or action_domains.owner(device) != "alarm"):
                state.pending = None
                raise ValueError("闹钟确认已失效或数据已变化，请重新发起删除")
            if not targets:
                return {"changed": 0, "reply": "没有匹配的闹钟，没有修改。"}
            if name == "alarm_delete" and args.scope != "one" and not confirmed:
                state.pending = {"args": args.model_dump(), "version": ver, "ids": [r["id"] for r in targets], "until": time.monotonic() + 60}
                action_domains.claim(device, "alarm")
                scope = "全部" if args.scope == "all" else {"all": "符合筛选条件的", "enabled": "已启用", "disabled": "已停用"}[args.status]
                if args.label.strip():
                    scope += "、标题含" + args.label.strip()
                return {"changed": 0, "pending": True, "scope_label": scope, "count": len(targets), "reply": f"将删除{len(targets)}个{scope}闹钟。请在60秒内说确认删除闹钟，或说取消。"}
            count, last_id = 0, None
            for row in targets:
                if name == "alarm_delete":
                    conn.execute("DELETE FROM alarms WHERE device_id=? AND id=?", (device, row["id"]))
                    count += 1
                else:
                    value = {k: row[k] for k in ("at", "label", "repeat", "enabled")}
                    for key in ("at", "repeat", "enabled"):
                        if key in args.model_fields_set:
                            value[key] = getattr(args, key)
                    if "new_label" in args.model_fields_set:
                        value["label"] = args.new_label
                    value = alarms.validate(**value, future=("at" in args.model_fields_set or "repeat" in args.model_fields_set or args.enabled is True))
                    if all(row[k] == value[k] for k in value):
                        continue
                    conn.execute("UPDATE alarms SET at=?,label=?,repeat=?,enabled=? WHERE device_id=? AND id=?", (value["at"], value["label"], value["repeat"], int(value["enabled"]), device, row["id"]))
                    count += 1
                    last_id = row["id"] if len(targets) == 1 else None
            if not count:
                return {"changed": 0, "reply": "闹钟已经是这个设置，没有重复修改。"}
            reply = f"已{'删除' if name == 'alarm_delete' else '修改'}{count}个闹钟。5分钟内可说撤销刚才的闹钟操作。"
        new_ver = alarms.bump(conn, device)
        operation = secrets.token_hex(8)
        conn.execute("DELETE FROM alarm_undo WHERE expires_at<=?", (time.time(),))
        conn.execute("DELETE FROM alarm_undo WHERE device_id<>? AND device_id IN (SELECT device_id FROM alarm_undo ORDER BY expires_at DESC LIMIT -1 OFFSET 15)", (device,))
        conn.execute("INSERT OR REPLACE INTO alarm_undo VALUES(?,?,?,?,?)", (device, operation, time.time() + 300, new_ver, json.dumps(before, ensure_ascii=False)))
        action_domains.mark(conn, device, "alarm")
        action_domains.clear(device)
    state.revision, state.last_id = new_ver, last_id
    state.query, state.page_ids, state.pending = None, [], None
    logger.info("alarm action: device=%s tool=%s operation_id=%s affected=%s version=%s", device, name, operation, count, new_ver)
    return {"changed": count, "version": new_ver, "operation_id": operation, "reply": reply}

def confirm(device, action, text):
    state = context(device)
    if action_domains.owner(device) != "alarm":
        return {"changed": 0, "reply": "当前没有有效的闹钟删除确认。"}
    if action == "cancel":
        state.pending = None
        action_domains.clear(device)
        return {"changed": 0, "reply": "已取消闹钟删除。"}
    compact = re.sub(r"[\s，。！？、,.!?]", "", text)
    if not re.fullmatch(r"(?:好的?|是的)?确认(?:删除|清空)(?:全部闹钟|所有闹钟|这些闹钟|闹钟)?", compact):
        return {"changed": 0, "reply": "删除闹钟需要明确说确认删除闹钟。"}
    pending = state.pending
    if not pending:
        return {"changed": 0, "reply": "闹钟删除确认已失效，请重新发起。"}
    return mutate(device, "alarm_delete", AlarmSelect.model_validate(pending["args"]), confirmed=True)

def undo(device):
    state = context(device)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        meta = conn.execute("SELECT * FROM alarm_undo WHERE device_id=?", (device,)).fetchone()
        if not meta or meta["expires_at"] <= time.time() or not action_domains.undo_allowed(conn, device, "alarm"):
            return {"changed": 0, "reply": "没有最近5分钟可撤销的闹钟操作，或最近修改属于其他功能。"}
        if meta["version"] != alarms.version(conn, device):
            return {"changed": 0, "reply": "闹钟后来已变化，不能撤销覆盖。"}
        saved = json.loads(meta["payload"])
        conn.execute("DELETE FROM alarms WHERE device_id=?", (device,))
        for row in saved:
            conn.execute("INSERT INTO alarms(device_id,id,at,label,repeat,enabled) VALUES(?,?,?,?,?,?)", (device, row["id"], row["at"], row["label"], row["repeat"], int(row["enabled"])))
        ver = alarms.bump(conn, device)
        conn.execute("DELETE FROM alarm_undo WHERE device_id=?", (device,))
        conn.execute("DELETE FROM voice_action_domains WHERE device_id=?", (device,))
    state.pending, state.page_ids, state.query, state.last_id = None, [], None, None
    state.revision = ver
    action_domains.clear(device)
    logger.info("alarm undo: device=%s version=%s restored=%s", device, ver, len(saved))
    return {"changed": 1, "version": ver, "reply": "已恢复最近一次闹钟修改前的设置。"}
