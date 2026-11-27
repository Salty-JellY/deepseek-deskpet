"""真实数据短句播报；模型只解析日期/地点，不编写查询结果。"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from . import calendar, llm, updates, weather


def _number(value) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return f"{value:g}"
    return None


async def weather_reply(intent: llm.Intent) -> str:
    today = datetime.now(llm.TZ).date()
    day = intent.query_date or today
    if intent.query_scope != "day" or day not in (today, today + timedelta(days=1)):
        return f"目前只接通{weather.LOCATION_NAME}今天和明天的天气，请指定其中一天。"
    if intent.location not in ("", "本地", "这里", "当前位置", "当前所在地", "武汉", "武汉市", "湖北武汉", "湖北省武汉市", "华科", "华中科技大学"):
        return f"目前只接通{weather.LOCATION_NAME}的天气，还不能查询其他城市。"
    payload, stale = await updates.refresh_weather()
    if not payload:
        return f"暂时查不到{weather.LOCATION_NAME}的天气，也没有可用缓存。"
    label = "今天" if day == today else "明天"
    heading = f"{weather.LOCATION_NAME}{label}（{day.month}月{day.day}日）"
    days = payload.get("days")
    row = next((item for item in days if isinstance(item, dict) and item.get("date") == day.isoformat()), None) if isinstance(days, list) else None
    if row is None:
        return heading + "暂无对应日期的预报，不能拿其他日期的数据代替。"
    low, high, rain = (_number(row.get(key)) for key in ("low", "high", "rain"))
    text = row.get("text")
    parts = [text] if isinstance(text, str) and text and text != "未知" else []
    if low is not None and high is not None:
        parts.append(f"{low}到{high}摄氏度")
    if rain is not None and 0 <= row["rain"] <= 100:
        parts.append(f"降雨概率百分之{rain}")
    if not parts:
        return heading + "的天气数据不完整，暂时无法播报。"
    stamp = ""
    if stale:
        try:
            fetched = datetime.fromisoformat(payload["fetched_at"])
            if fetched.tzinfo is not None:
                fetched = fetched.astimezone(llm.TZ)
                stamp = f"{fetched.month}月{fetched.day}日{fetched:%H:%M}更新的"
        except (KeyError, TypeError, ValueError):
            pass
    prefix = f"天气更新失败，以下是{stamp}旧预报。" if stale else ""
    current = payload.get("now")
    temp = _number(current.get("temp")) if isinstance(current, dict) else None
    actual = f"当前{temp}摄氏度，" if day == today and not stale and temp is not None else ""
    return prefix + heading + "，" + actual + "预报：" + "，".join(parts) + "。"


def schedule_reply(device_id: str, intent: llm.Intent) -> str:
    if intent.query_scope != "day":
        return "目前只支持查询某一天的已导入日程，请说今天、明天或具体日期。"
    day = intent.query_date or datetime.now(llm.TZ).date()
    view = calendar.day_snapshot(device_id, day)
    heading = f"{day.year}年{day.month}月{day.day}日已导入日程共{view['total']}条。"
    note = "重复日程尚未展开。" if view["has_recurrence"] else ""
    parts = []
    for item in view["items"]:
        if item["all_day"]:
            when = "全天"
        elif item["start_at"][:10] < day.isoformat():
            when = "跨日"
        else:
            when = item["start_at"][11:16]
        title = " ".join(item["title"].split())
        title = title[:18] + "…" if len(title) > 18 else title
        parts.append(f"{when} {title}")
    if view["total"] > 3:
        note += "先说前3条。"
    return heading + note + ("；".join(parts) + "。" if parts else "只查询已导入记录，不代表你没有其他安排。")
