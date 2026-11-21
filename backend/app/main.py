"""FastAPI 入口：/health + 两条 WSS 通道（ADR-002 §4.1）+ T9 数据接口与后台维护任务。"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI, HTTPException, WebSocket
from pydantic import BaseModel

from . import calendar, db, security, todos, weather
from .config import settings
from .ctrl import handle_ctrl
from .hub import hub
from .llm import TZ
from .ws import handle_audio

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

SERVICE = "dafeiyu-deskpet-backend"
VERSION = "0.1.0"
STARTED_AT = time.time()

WEATHER_INTERVAL_S = 15 * 60
CLEANUP_HOUR = 4            # 每天 04:00（本地时区）清理已完成/已过期待办
DEFAULT_DEVICE = "dafeiyu-001"


async def _weather_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            payload, stale = await weather.refresh()
            logger.info("weather loop: %s (stale=%s)", "ok" if payload else "no data", stale)
        except Exception as exc:  # noqa: BLE001 - 后台任务不能因一次失败退出
            logger.warning("weather loop error: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=WEATHER_INTERVAL_S)
        except asyncio.TimeoutError:
            pass


async def _cleanup_loop(stop: asyncio.Event) -> None:
    """每天固定时间（CLEANUP_HOUR 本地时间）清理已完成 + 已过期待办。"""
    while not stop.is_set():
        # 等到下一个 CLEANUP_HOUR 点
        now = datetime.now(TZ)
        nxt = now.replace(hour=CLEANUP_HOUR, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        wait_s = (nxt - now).total_seconds()
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait_s)
            return   # stop 被设置
        except asyncio.TimeoutError:
            pass
        try:
            with db.connect() as conn:
                devices = [row["device_id"] for row in conn.execute("SELECT device_id FROM todos")]
            for device_id in set(devices):
                removed = todos.cleanup_daily(device_id)
                logger.info("daily cleanup: %s removed=%d", device_id, removed)
        except Exception as exc:  # noqa: BLE001
            logger.warning("todo cleanup error: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    security.warn_if_open()
    if settings.deepseek_api_key:
        key = settings.deepseek_api_key
        logger.info(
            "deepseek key: set (%s...%s)", key[:6], key[-4:] if len(key) > 10 else ""
        )
    else:
        logger.warning("deepseek key: MISSING - ASR/TTS will fail with auth_failed")

    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(_weather_loop(stop), name="weather-loop"),
        asyncio.create_task(_cleanup_loop(stop), name="todo-cleanup-loop"),
    ]
    logger.info("%s %s ready", SERVICE, VERSION)
    try:
        yield
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("%s shutting down", SERVICE)


app = FastAPI(title="DaFeiYu DeskPet Backend", version=VERSION, lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    """验收口径：curl /health 返回 200（PROMPT §7.6）。"""
    return {
        "status": "ok",
        "service": SERVICE,
        "version": VERSION,
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "auth_enabled": settings.auth_enabled,
        "deepseek_key": bool(settings.deepseek_api_key),
        "devices_online": len(hub.online_devices()),
    }


@app.get("/api/v1/devices")
async def devices() -> dict:
    """调试用：当前在线设备与最近上报状态（不含敏感信息）。"""
    return {
        "online": hub.online_devices(),
        "state": {
            device_id: {
                "battery": state.battery,
                "charging": state.charging,
                "rssi": state.rssi,
                "screen": state.screen,
                "fw": state.fw,
                "board": state.board,
                "last_seen": state.last_seen,
            }
            for device_id in hub.online_devices()
            if (state := hub.snapshot_state(device_id)) is not None
        },
    }


@app.websocket("/ws")
async def ws_audio(websocket: WebSocket) -> None:
    """音频通道（上游协议）；不常连，PTT 期间才建立。"""
    await handle_audio(websocket)


@app.websocket("/api/v1/device/ctrl")
async def ws_ctrl(websocket: WebSocket) -> None:
    """控制通道（本项目协议）；常连 + 20s ping。"""
    await handle_ctrl(websocket)

# ---------------- T9 数据接口（开发/联调用） ----------------


class IcsImport(BaseModel):
    ics_text: str


@app.get("/api/v1/weather")
async def get_weather(refresh: bool = False) -> dict:
    payload, stale = await weather.refresh(force=refresh)
    if payload is None:
        raise HTTPException(status_code=503, detail="weather unavailable")
    return {"stale": stale, "weather": payload}


@app.get("/api/v1/calendar")
async def get_calendar(device_id: str = DEFAULT_DEVICE, month: str | None = None) -> dict:
    month = month or datetime.now(TZ).strftime("%Y-%m")
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    return {
        "month": month,
        "days_with_events": calendar.days_with_events(device_id, month),
        "today": calendar.list_day(device_id, today),
        "summary": calendar.summary_today(device_id),
    }


@app.post("/api/v1/calendar/import")
async def import_calendar(body: IcsImport, device_id: str = DEFAULT_DEVICE) -> dict:
    added = calendar.import_ics(device_id, body.ics_text)
    return {"added": added, "today": calendar.list_day(device_id, datetime.now(TZ).strftime("%Y-%m-%d"))}


@app.get("/api/v1/todos")
async def list_todos(device_id: str = DEFAULT_DEVICE) -> dict:
    return {"items": todos.list_all(device_id), "all": todos.list_all(device_id)}