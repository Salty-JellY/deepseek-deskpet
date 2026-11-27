"""天气：open-meteo（免 key）+ 15 分钟缓存（03 §5.7）。

坐标默认武汉华科（30.5186, 114.4110），时区固定 Asia/Shanghai。
失败时回退上次缓存并标 stale —— 设备端据此显示"离线/旧数据"，不编造。
"""
from __future__ import annotations

import json
import logging
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any

import httpx

from .db import connect
from .llm import TZ

logger = logging.getLogger(__name__)

API = "https://api.open-meteo.com/v1/forecast"
LAT, LON = 30.5186, 114.4110
CACHE_KEY = "wuhan"
LOCATION_NAME = "武汉"
CACHE_TTL = timedelta(minutes=15)

# WMO weather code → 中文短句（只覆盖常见码，未知给"未知"）
WMO = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴",
    45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "阵雨", 81: "强阵雨", 82: "暴雨",
    85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷暴",
}


def _now() -> datetime:
    return datetime.now(TZ)


def describe_code(code: int | None) -> str:
    if code is None:
        return "未知"
    return WMO.get(int(code), "未知")


async def fetch_open_meteo(timeout: float = 10.0) -> dict[str, Any]:
    params = {
        "latitude": LAT,
        "longitude": LON,
        "current": "temperature_2m,apparent_temperature,weather_code,"
                   "relative_humidity_2m,wind_speed_10m,wind_direction_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,sunrise,sunset",
        "timezone": "Asia/Shanghai",
        "forecast_days": 3,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.get(API, params=params)
        resp.raise_for_status()
        return resp.json()


def normalize(raw: dict[str, Any], fetched_at: datetime | None = None) -> dict[str, Any]:
    """把 open-meteo 原始响应压成设备要的最小结构（02 §3.4 / ADR-002 ui.weather）。"""
    fetched_at = fetched_at or _now()
    current = raw.get("current") or {}
    daily = raw.get("daily") or {}
    days_in = daily.get("time") or []
    days: list[dict[str, Any]] = []
    for i, date in enumerate(days_in[:3]):
        days.append(
            {
                "date": date,
                "code": _at(daily, "weather_code", i),
                "text": describe_code(_at(daily, "weather_code", i)),
                "high": _at(daily, "temperature_2m_max", i),
                "low": _at(daily, "temperature_2m_min", i),
                "rain": _at(daily, "precipitation_probability_max", i),
                "sunrise": _at(daily, "sunrise", i),
                "sunset": _at(daily, "sunset", i),
            }
        )
    return {
        "now": {
            "temp": current.get("temperature_2m"),
            "feels": current.get("apparent_temperature"),
            "code": current.get("weather_code"),
            "text": describe_code(current.get("weather_code")),
            "humidity": current.get("relative_humidity_2m"),
            "wind": current.get("wind_speed_10m"),
            "wind_dir": current.get("wind_direction_10m"),
        },
        "today": days[0] if days else None,
        "days": days,
        "fetched_at": fetched_at.isoformat(timespec="seconds"),
    }


def _at(daily: dict[str, Any], key: str, index: int) -> Any:
    values = daily.get(key) or []
    return values[index] if index < len(values) else None


def save_cache(payload: dict[str, Any]) -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO weather_cache(key, payload, fetched_at) VALUES(?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET payload=excluded.payload, fetched_at=excluded.fetched_at",
            (CACHE_KEY, json.dumps(payload, ensure_ascii=False), payload["fetched_at"]),
        )


def load_cache() -> dict[str, Any] | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT payload FROM weather_cache WHERE key = ?", (CACHE_KEY,)
        ).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(row["payload"])
        return payload if isinstance(payload, dict) else None
    except ValueError:
        return None


def cache_age() -> timedelta | None:
    cached = load_cache()
    if not cached:
        return None
    try:
        fetched = datetime.fromisoformat(cached["fetched_at"])
        if fetched.tzinfo is None:
            return None
    except (KeyError, ValueError, TypeError):
        return None
    return _now() - fetched


async def refresh(force: bool = False) -> tuple[dict[str, Any] | None, bool]:
    """按 TTL 刷新缓存，返回 (payload, stale)。

    stale=True 表示这次给的是旧数据（网络失败或从未成功过）。
    """
    age = cache_age()
    if not force and age is not None and timedelta(0) <= age < CACHE_TTL:
        return load_cache(), False

    try:
        raw = await fetch_open_meteo()
        payload = normalize(raw)
        save_cache(payload)
        logger.info("weather refreshed: %s %s°", payload["now"]["text"], payload["now"]["temp"])
        return payload, False
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("weather refresh failed: %s", exc)
        cached = load_cache()
        return cached, True


def get_cached_or_placeholder() -> tuple[dict[str, Any], bool]:
    """同步版本：给控制通道快照用（不阻塞事件循环）。"""
    cached = load_cache()
    if cached is None:
        return {"now": None, "today": None, "days": [], "fetched_at": None}, True
    age = cache_age()
    stale = age is None or age < timedelta(0) or age >= CACHE_TTL
    return cached, stale
