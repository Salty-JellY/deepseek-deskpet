"""真实工具目录：同一份参数定义供模型发现、服务端验证与能力说明使用。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from .alarm_contracts import AlarmAdd, AlarmQuery, AlarmSelect, AlarmUpdate


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Empty(Args):
    pass


class Add(Args):
    title: str = Field(min_length=1, max_length=120)
    due_at: str | None = Field(default=None, max_length=40)


class Select(Args):
    scope: Literal["one", "filtered", "all"] = "one"
    title: str = Field(default="", max_length=120)
    status: Literal["open", "done", "all"] = "all"
    due_date: str | None = Field(default=None, max_length=10)
    overdue: bool = False
    position: int | None = Field(default=None, ge=1, le=3)
    last: bool = False

    @model_validator(mode="after")
    def valid_scope(self):
        if self.scope == "one" and not (self.title.strip() or self.position is not None or self.last):
            raise ValueError("单条操作需要标题、最近查询序号或刚才那条")
        if sum((bool(self.title.strip()), self.position is not None, self.last)) > 1:
            raise ValueError("只能用标题、刚才那条或查询序号中的一种定位")
        if self.scope == "all" and (self.title or self.position or self.last or self.status != "all" or self.due_date or self.overdue):
            raise ValueError("全部不能同时指定筛选")
        if self.scope != "one" and (self.position or self.last):
            raise ValueError("序号/刚才那条只用于单条")
        if self.scope == "filtered" and not (self.title.strip() or self.status != "all" or self.due_date or self.overdue):
            raise ValueError("筛选范围不能为空")
        return self


class Update(Select):
    new_title: str | None = Field(default=None, min_length=1, max_length=120)
    due_at: str | None = Field(default=None, max_length=40)
    done: bool | None = None

    @model_validator(mode="after")
    def has_changes(self):
        if not ({"new_title", "due_at", "done"} & self.model_fields_set):
            raise ValueError("请说明要修改的字段")
        if "new_title" in self.model_fields_set and not (self.new_title or "").strip():
            raise ValueError("标题不能为空")
        if "done" in self.model_fields_set and self.done is None:
            raise ValueError("完成状态必须是布尔值")
        if self.scope != "one" and ({"new_title", "due_at"} & self.model_fields_set):
            raise ValueError("改名/改时间请逐条指定，批量只支持完成状态")
        return self


class Query(Args):
    status: Literal["open", "done", "all"] = "open"
    title: str = Field(default="", max_length=120)
    due_date: str | None = Field(default=None, max_length=10)
    overdue: bool = False
    page: Literal["first", "next"] = "first"


class Confirm(Args):
    action: Literal["confirm", "cancel"]


class DataQuery(Args):
    query_date: str | None = Field(default=None, max_length=10)
    query_scope: Literal["day", "unsupported"] = "day"
    location: str = Field(default="", max_length=80)


class DeviceSet(Args):
    value: int | None = Field(default=None, ge=0, le=100)
    delta: int | None = Field(default=None, ge=-100, le=100)

    @model_validator(mode="after")
    def exactly_one(self):
        if (self.value is None) == (self.delta is None):
            raise ValueError("需指定绝对值或增减量，不能同时指定")
        return self


class Unavailable(Args):
    feature: Literal["alarm", "page", "music", "timer", "theme", "settings", "other"]


class Clarify(Args):
    question: str = Field(min_length=1, max_length=100)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[Args]
    permission: str = ""


TOOLS = {tool.name: tool for tool in (
    Tool("alarm_add", "设置到点响铃：单次at需未来完整ISO8601含秒/+08:00；daily/weekday/weekend用HH:MM。weekday是周一至周五。模糊上午下午要澄清。标题最多24字，最多20条；设备需支持alarm.v1。", AlarmAdd, "alarm_write"),
    Tool("alarm_query", "读取真实闹钟、单日重复发生及启停状态，完整计数每页3条；问会响/将响的闹钟必须status=enabled，停用的用disabled，所有用all；继续闹钟用page=next。", AlarmQuery, "alarm_read"),
    Tool("alarm_update", "修改闹钟标题/时间/重复或启停，new_label为新名；enabled=false停用不删除。唯一标题或最近闹钟查询序号。批量仅启停。", AlarmUpdate, "alarm_write"),
    Tool("alarm_delete", "删除准确定位的闹钟；全部用scope=all，筛选用filtered；批量需下一轮明确确认。", AlarmSelect, "alarm_write"),
    Tool("alarm_confirm", "仅确认/取消当前闹钟批量删除；与待办确认分开；单独调用。", Confirm, "alarm_write"),
    Tool("alarm_undo", "撤销最近一次语音闹钟修改，5分钟有效；与待办撤销区分，单独调用。", Empty, "alarm_write"),
    Tool("todo_add", "新增一条待办；due_at 是明确的本地截止时间，未说时间留空；截止不保证响铃。", Add, "todo_write"),
    Tool("todo_query", "读取真实待办、完整数量；状态/标题/单日/过期筛选；每页最多3条，继续说用page=next。", Query, "todo_read"),
    Tool("todo_update", "修改待办：改名/截止/完成或恢复；due_at不传保留，显式null删除截止。默认单条唯一标题；明确全部完成才scope=all。position仅指最近播报的1~3号，last指最近操作单条。", Update, "todo_write"),
    Tool("todo_delete", "删除待办，区别于完成；明确全部清空用scope=all，清已完成用scope=filtered,status=done；批量先询问确认。清一下范围不明应澄清。", Select, "todo_write"),
    Tool("todo_confirm", "下一轮明确确认删除或取消待删除；不能与其他工具同时调用，不根据历史替用户确认。", Confirm, "todo_write"),
    Tool("todo_undo", "撤销最近一次待办修改，五分钟有效；不是清空聊天记忆。", Empty, "todo_write"),
    Tool("query_weather", "查询当前配置地点武汉的今天/明天真实天气；其他城市/日期会明确说明范围。", DataQuery),
    Tool("query_schedule", "查询单日已导入日程；日期保持真实过去/未来，范围查询用unsupported。", DataQuery),
    Tool("device_status", "通过当前设备MCP查询真实音量、亮度、电量等；能力以设备回执为准。", Empty),
    Tool("device_volume", "设置音量0~80，value绝对值或delta增减；大/小一点默认delta=+10/-10；实际回执确认。", DeviceSet),
    Tool("device_brightness", "设置亮度10~100，value绝对值或delta增减；亮/暗一点默认delta=+10/-10；实际回执确认。", DeviceSet),
    Tool("capabilities", "回答你能做什么，依据真实工具与当前权限，不从人设虚构。", Empty),
    Tool("unsupported", "页面/音乐/计时页面/主题/语音配置等尚未接通的操作，或每小时等未支持的复杂闹钟重复规则；如实拒绝，不写成待办。普通单次/每天/工作日/周末闹钟用alarm工具。", Unavailable),
    Tool("clarify", "执行要求缺少必要目标、范围或时间时只提出简短问题，不执行；question必须是问题，不得声称成功。", Clarify),
    Tool("chat", "知识、推理、建议、计划、代码、普通聊天或假设/引用，不执行系统操作。", Empty),
)}
MAX_CALLS = 4


def schemas() -> list[dict]:
    return [{"type": "function", "function": {
        "name": tool.name, "description": tool.description,
        "parameters": tool.args.model_json_schema(),
    }} for tool in TOOLS.values()]


def validate_calls(calls: list[dict]) -> list[tuple[Tool, Args]]:
    if not isinstance(calls, list) or not 1 <= len(calls) <= MAX_CALLS:
        raise ValueError("一次最多四个操作，请分开说")
    result = []
    for call in calls:
        if (not isinstance(call, dict) or set(call) != {"name", "arguments"}
                or not isinstance(call["name"], str) or call["name"] not in TOOLS
                or not isinstance(call["arguments"], dict)):
            raise ValueError("未知工具")
        tool = TOOLS[call["name"]]
        result.append((tool, tool.args.model_validate(call["arguments"])))
    if len(result) > 1 and any(t.name in ("todo_confirm", "todo_undo", "alarm_confirm", "alarm_undo", "chat", "clarify") for t, _ in result):
        raise ValueError("确认、撤销或澄清请单独说")
    return result
