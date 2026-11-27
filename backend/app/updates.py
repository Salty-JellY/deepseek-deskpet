"""复用控制通道发送变更后的相关快照；不排队、不新增后台任务。"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging

from . import calendar, protocol, snapshot, todos, weather
from .hub import hub

logger = logging.getLogger(__name__)
_weather_lock = asyncio.Lock()
_weather_fingerprint: bytes | None = None


async def _send(device_id: str, message: dict) -> None:
    sent = await hub.send_control(device_id, message)
    logger.info("data update: device=%s type=%s sent=%s", device_id, message["type"], sent)


async def push_todos(device_id: str) -> None:
    view = todos.display_snapshot(device_id, snapshot.TODO_DISPLAY_LIMIT)
    await _send(device_id, protocol.ui_todo(view["items"], snapshot._today(), total=view["total"], open_count=view["open_count"]))
    await _send(device_id, protocol.ui_prompt(snapshot.prompt_text(device_id, count=view["open_count"])))


async def push_calendar(device_id: str) -> None:
    month = snapshot._month()
    await _send(device_id, protocol.ui_calendar(month, calendar.list_month(device_id, month),
                                               [{"date": day} for day in calendar.days_with_events(device_id, month)]))
    await _send(device_id, protocol.ui_prompt(snapshot.prompt_text(device_id)))


async def refresh_weather(force: bool = False) -> tuple[dict | None, bool]:
    """串行刷新/推送，防并发请求把较旧结果盖回去；只保留一个摘要去重。"""
    global _weather_fingerprint
    async with _weather_lock:
        payload, stale = await weather.refresh(force=force)
        display = payload if payload is not None else {"now": None, "today": None, "days": [], "fetched_at": None}
        message = protocol.ui_weather(display, stale=stale)
        fingerprint = hashlib.sha256(json.dumps(message, sort_keys=True, ensure_ascii=False).encode()).digest()
        if fingerprint != _weather_fingerprint:
            for device_id in hub.online_devices():
                await _send(device_id, message)
            _weather_fingerprint = fingerprint
        return payload, stale
