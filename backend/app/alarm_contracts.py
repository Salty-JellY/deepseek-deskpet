"""Bounded alarm arguments. The backend injects device identity."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class AlarmArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

class AlarmAdd(AlarmArgs):
    label: str = Field(min_length=1, max_length=24)
    at: str = Field(max_length=40)
    repeat: Literal["none", "daily", "weekday", "weekend"] = "none"

class AlarmQuery(AlarmArgs):
    label: str = Field(default="", max_length=24)
    status: Literal["all", "enabled", "disabled"] = "all"
    query_date: str | None = Field(default=None, max_length=10)
    page: Literal["first", "next"] = "first"

class AlarmSelect(AlarmArgs):
    scope: Literal["one", "all", "filtered"] = "one"
    label: str = Field(default="", max_length=24)
    status: Literal["all", "enabled", "disabled"] = "all"
    position: int | None = Field(default=None, ge=1, le=3)
    last: bool = False

    @model_validator(mode="after")
    def selection(self):
        choices = sum((bool(self.label.strip()), self.position is not None, self.last))
        if self.scope == "one" and choices != 1:
            raise ValueError("单个闹钟需唯一标题、真实查询序号或最近一条")
        if self.scope != "one" and (self.position is not None or self.last):
            raise ValueError("批量闹钟不能用单条序号")
        if self.scope == "all" and (self.label or self.status != "all"):
            raise ValueError("全部闹钟不能同时筛选")
        if self.scope == "filtered" and not (self.label.strip() or self.status != "all"):
            raise ValueError("请说明筛选范围")
        return self

class AlarmUpdate(AlarmSelect):
    new_label: str | None = Field(default=None, min_length=1, max_length=24)
    at: str | None = Field(default=None, max_length=40)
    repeat: Literal["none", "daily", "weekday", "weekend"] | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def changes(self):
        names = {"new_label", "at", "repeat", "enabled"} & self.model_fields_set
        if not names or any(getattr(self, name) is None for name in names):
            raise ValueError("请说明合法的闹钟修改字段")
        if self.scope != "one" and names != {"enabled"}:
            raise ValueError("批量只支持启用或停用，改时间标题请逐条")
        return self
