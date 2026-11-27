"""每设备的不可变助手配置；版本控制覆盖冲突和清记忆后的旧轮次回写。"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .db import connect

MAX_PROFILES = 16
DEFAULT_PERSONA = "你是一位聪明、自然、有点幽默的桌面伙伴。认真听用户的问题，先给有用的答案，不敷衍、不说套话。可以亲切地聊天，也可以严谨地分析问题。"


class AssistantProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    name: str = Field(default="大肥鱼", min_length=1, max_length=40)
    persona: str = Field(default=DEFAULT_PERSONA, max_length=2000)
    voice_id: Literal["stella", "tide"] = "stella"
    thinking: bool = True
    reply_limit: int = Field(default=400, ge=80, le=400)
    todo_read: bool = True
    todo_write: bool = True
    alarm_read: bool = True
    alarm_write: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or "\n" in value or "\r" in value:
            raise ValueError("name must be a non-empty single line")
        return value


DEFAULT_PROFILE = AssistantProfile()


@dataclass(frozen=True)
class ProfileState:
    profile: AssistantProfile = DEFAULT_PROFILE
    revision: int = 0


class ProfileConflict(ValueError):
    pass


def get(device_id: str) -> ProfileState:
    with closing(connect()) as conn:
        row = conn.execute("SELECT revision, payload FROM assistant_profiles WHERE device_id=?", (device_id,)).fetchone()
    if row is None:
        return ProfileState()
    return ProfileState(AssistantProfile.model_validate_json(row["payload"]), int(row["revision"]))


def save(device_id: str, profile: AssistantProfile, expected_revision: int) -> ProfileState:
    # BEGIN IMMEDIATE + revision 防止多个页面彼此覆盖；事务结束后连接显式关闭。
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT revision FROM assistant_profiles WHERE device_id=?", (device_id,)).fetchone()
        revision = int(row["revision"]) if row is not None else 0
        if revision != expected_revision:
            raise ProfileConflict("配置已在其他页面更新，请重新加载后再保存")
        if row is None and conn.execute("SELECT COUNT(*) FROM assistant_profiles").fetchone()[0] >= MAX_PROFILES:
            raise ValueError("助手配置最多保存 16 台设备")
        revision += 1
        conn.execute(
            "INSERT INTO assistant_profiles(device_id, revision, payload) VALUES(?,?,?)"
            " ON CONFLICT(device_id) DO UPDATE SET revision=excluded.revision, payload=excluded.payload",
            (device_id, revision, profile.model_dump_json()),
        )
    return ProfileState(profile, revision)


def is_current(device_id: str, revision: int) -> bool:
    with closing(connect()) as conn:
        row = conn.execute("SELECT revision FROM assistant_profiles WHERE device_id=?", (device_id,)).fetchone()
    return (int(row[0]) if row is not None else 0) == revision


def known_devices() -> list[str]:
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT device_id FROM devices UNION SELECT device_id FROM todos"
            " UNION SELECT device_id FROM events UNION SELECT device_id FROM assistant_profiles"
            " ORDER BY device_id LIMIT 32"
        ).fetchall()
    return [str(row[0]) for row in rows]
