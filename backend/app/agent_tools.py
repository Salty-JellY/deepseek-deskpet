"""有界工具执行，不信任模型自述的执行结果，不开放任意代码/SQL。"""
from __future__ import annotations

import logging
from dataclasses import replace

from . import alarm_sync, alarm_tools, llm, queries, todo_tools, updates
from .tool_contracts import validate_calls

logger = logging.getLogger(__name__)


def capability_reply(profile, device=None) -> str:
    parts = []
    if profile.todo_read:
        parts.append("查询、筛选和继续播报待办")
    if profile.todo_write:
        parts.append("新增、改名改时间、完成或恢复、删除待办；批量删除先确认，最近操作5分钟可撤销")
    parts.append("查武汉今明天气、已导入的单日日程，聊天和分析问题")
    parts.append("设备支持时可查询状态、调整音量和亮度")
    if not (profile.alarm_read or profile.alarm_write):
        parts.append("语音闹钟查询和修改已在管理页关闭")
    elif device and alarm_sync.supported(device):
        if profile.alarm_read:
            parts.append("查询真实闹钟及启停状态")
        if profile.alarm_write:
            parts.append("管理本地响铃闹钟，设置以后要等设备确认")
    else:
        parts.append("闹钟需要更新并连接支持本地响铃的固件")
    parts.append("计时、音乐和切页还未接通")
    return "我可以" + "；".join(parts) + "。"


async def execute(device: str, calls: list[dict], *, profile, text: str, session=None) -> list[dict]:
    try:
        plan = validate_calls(calls)
        # Validate the whole request before the first side effect.
        for tool, args in plan:
            todo_tools.semantic_check(args)
            if tool.name.startswith("alarm_"):
                alarm_tools.semantic_check(args)
            if tool.permission and not getattr(profile, tool.permission):
                return [{"tool": tool.name, "changed": 0, "reply": "语音" + ("闹钟" if tool.name.startswith("alarm_") else "待办") + ("查询" if tool.permission.endswith("read") else "修改") + "已关闭，可以在管理页开启。"}]
    except ValueError as exc:
        logger.info("tool plan rejected: device=%s reason=%s", device, type(exc).__name__)
        return [{"changed": 0, "reply": "操作参数不完整或不合法，请说清目标、范围和要修改的内容。"}]
    results = []
    state = todo_tools.context(device)
    references = replace(state, page_ids=list(state.page_ids))
    alarm_state = alarm_tools.context(device)
    alarm_references = replace(alarm_state, page_ids=list(alarm_state.page_ids))
    for tool, args in plan:
        if session is not None and session.cancel_event.is_set():
            break
        try:
            name = tool.name
            if name == "alarm_query":
                outcome = alarm_tools.query(device, args)
                alarm_state = alarm_tools.context(device)
                alarm_references = replace(alarm_state, page_ids=list(alarm_state.page_ids))
            elif name.startswith("alarm_"):
                if (name == "alarm_add" or (name == "alarm_update" and args.model_fields_set & {"at", "repeat", "new_label"}) or (name == "alarm_update" and args.enabled is True)) and not alarm_sync.supported(device):
                    outcome = {"changed": 0, "error": "unsupported", "reply": "设备未连接或尚未支持本地闹钟，请先更新并连接固件；这次没有设置。"}
                elif name == "alarm_confirm":
                    outcome = alarm_tools.confirm(device, args.action, text)
                elif name == "alarm_undo":
                    outcome = alarm_tools.undo(device)
                else:
                    outcome = alarm_tools.mutate(device, name, args, references=alarm_references)
                if "version" in outcome:
                    alarm_references.revision = outcome["version"]
                    alarm_references.last_id = alarm_tools.context(device).last_id
                    try:
                        ack = await alarm_sync.push(device, outcome["version"])
                    except Exception:
                        logger.exception("alarm committed but sync failed: device=%s version=%s", device, outcome["version"])
                        ack = None
                    outcome["device_receipt"] = alarm_sync.receipt(ack)
                    outcome["reply"] += outcome["device_receipt"]
            elif name == "todo_query":
                outcome = todo_tools.query(device, args)
                state = todo_tools.context(device)
                references = replace(state, page_ids=list(state.page_ids))
            elif name in ("todo_add", "todo_update", "todo_delete"):
                outcome = todo_tools.mutate(device, name, args, references=references)
                if "version" in outcome:
                    references.revision = outcome["version"]
                    references.last_id = todo_tools.context(device).last_id
            elif name == "todo_confirm":
                outcome = todo_tools.confirm(device, args.action, text)
            elif name == "todo_undo":
                outcome = todo_tools.undo(device)
            elif name in ("query_weather", "query_schedule"):
                intent = llm.parse_intent_payload({"intent": name, **args.model_dump(exclude_none=True)})
                reply = await queries.weather_reply(intent) if name == "query_weather" else queries.schedule_reply(device, intent)
                outcome = {"changed": 0, "reply": reply}
            elif name.startswith("device_"):
                from .device_tools import execute as device_execute
                outcome = await device_execute(name, args, session)
            elif name == "capabilities":
                outcome = {"changed": 0, "reply": capability_reply(profile, device)}
            elif name == "clarify":
                # The planning model can ask a question, never provide a success statement.
                question = args.question.strip()
                outcome = {"changed": 0, "reply": question if question.endswith(("？", "?")) else "请说清要操作的对象和范围。"}
            else:
                labels = {"alarm": "闹钟响铃", "page": "语音切页", "music": "音乐播放", "timer": "计时提醒", "theme": "主题切换", "settings": "语音修改助手设置", "other": "这项操作"}
                outcome = {"changed": 0, "reply": labels.get(getattr(args, "feature", "other"), "这项操作") + "还没接通，这次没有执行。"}
        except ValueError as exc:
            outcome = {"changed": 0, "error": "validation", "reply": str(exc)[:100]}
        except Exception:
            logger.exception("tool failed: device=%s name=%s", device, tool.name)
            outcome = {"changed": 0, "error": "execution", "reply": "这项操作未能确认成功，请查询当前状态后再试。"}
        outcome["tool"] = tool.name
        results.append(outcome)
        if outcome.get("changed") and tool.name.startswith("todo_"):
            # A failed push must not turn a committed mutation into a claimed storage failure.
            try:
                await updates.push_todos(device)
            except Exception:
                logger.exception("tool committed but push failed: device=%s operation_id=%s", device, outcome.get("operation_id"))
                outcome["reply"] += "已保存，屏幕同步待重连。"
        if outcome.get("pending") or outcome.get("error"):
            if len(results) < len(plan):
                outcome["reply"] += "后续操作尚未执行。"
            break
    if len(plan) > 1:
        for outcome in results:
            if outcome.get("tool") == "alarm_query":
                outcome["reply"] = f"匹配闹钟共{outcome['total']}个，请单独查询以听取条目和序号。"
                alarm_state = alarm_tools.context(device)
                alarm_state.page_ids, alarm_state.query, alarm_state.offset = [], None, 0
                if results[-1].get("tool") == "alarm_query":
                    alarm_state.last_id = None
        mixed_queries = [outcome for outcome in results if outcome.get("tool") == "todo_query"]
        for outcome in mixed_queries:
            outcome["reply"] = f"匹配待办共{outcome['total']}件，请单独查询以听取完整条目和序号。"
        if mixed_queries:
            # The mixed receipt does not speak a list; don't retain unseen ordinals.
            state = todo_tools.context(device)
            state.page_ids = []
            state.query, state.offset = None, 0
            if results[-1].get("tool") == "todo_query":
                state.last_id = None
    return results
