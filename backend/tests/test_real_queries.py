"""真实数据查询与相关变更推送；隔离库、固定日期、无外部请求。"""
import asyncio
from copy import deepcopy
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import calendar, db, llm, main, pipeline, queries, todos, updates, weather

NOW = datetime(2026, 11, 22, 16, 30, tzinfo=llm.TZ)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(db.settings, "db_path", tmp_path / "queries.db")
    monkeypatch.setattr(queries, "datetime", Clock)
    monkeypatch.setattr(weather, "_now", lambda: NOW)
    monkeypatch.setattr(updates, "_weather_fingerprint", None)
    monkeypatch.setattr(updates, "_weather_lock", asyncio.Lock())
    async def offline(timeout=10.0):
        raise httpx.ConnectError("isolated test: no external network")
    monkeypatch.setattr(weather, "fetch_open_meteo", offline)
    db.init_db()


@pytest.fixture
def forecast():
    return {"fetched_at": NOW.isoformat(), "now": {"temp": 18}, "days": [
        {"date": "2026-11-22", "text": "多云", "low": 10, "high": 20, "rain": 15},
        {"date": "2026-11-23", "text": "小雨", "low": 11, "high": 17, "rain": 80},
    ]}


@pytest.mark.parametrize("day", ["2026-11-21", "2026-11-22", "2026-11-23", "2028-02-29"])
def test_query_date_never_uses_write_time_correction(day):
    intent = llm.parse_intent_payload({"intent": "query_schedule", "query_date": day}, now=NOW)
    assert intent.query_date == date.fromisoformat(day)
    assert intent.when is None


def test_legacy_query_when_keeps_past_local_date():
    intent = llm.parse_intent_payload({"intent": "query_schedule", "when": "2026-11-20T20:00:00Z"}, now=NOW)
    assert intent.query_date == date(2026, 11, 21) and intent.when is None


@pytest.mark.parametrize("bad", ["2026-02-30", "20261122", "昨天", "2026-11-22T00:00:00", 42])
def test_invalid_query_dates_rejected(bad):
    with pytest.raises(llm.IntentError):
        llm.parse_intent_payload({"intent": "query_schedule", "query_date": bad}, now=NOW)


def test_missing_query_date_defaults_today_and_bad_scope_is_not_day():
    intent = llm.parse_intent_payload({"intent": "query_weather", "query_scope": "week"}, now=NOW)
    assert intent.query_date == NOW.date() and intent.query_scope == "unsupported"


@pytest.mark.asyncio
@pytest.mark.parametrize("day, expected, unwanted", [
    (date(2026, 11, 22), "10到20摄氏度", "11到17"),
    (date(2026, 11, 23), "11到17摄氏度", "10到20"),
])
async def test_weather_dispatch_reads_exact_day_without_answer_model(monkeypatch, forecast, day, expected, unwanted):
    async def refresh(force=False):
        return forecast, False

    async def forbidden(*a, **kw):
        raise AssertionError("real query must not call answer model")

    monkeypatch.setattr(updates, "refresh_weather", refresh)
    monkeypatch.setattr(llm, "answer", forbidden)
    reply = await pipeline._dispatch("device-a", llm.Intent("query_weather", query_date=day, reply="晴天99度"), pipeline.UtteranceResult())
    assert "武汉" in reply and expected in reply and unwanted not in reply
    assert "99" not in reply and "预报" in reply


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs", [
    {"location": "北京"}, {"query_date": date(2026, 11, 24)}, {"query_scope": "unsupported"},
])
async def test_unsupported_weather_never_fetches_or_substitutes_city(monkeypatch, kwargs):
    async def forbidden(*a, **kw):
        raise AssertionError("unsupported request must not fetch")

    monkeypatch.setattr(updates, "refresh_weather", forbidden)
    reply = await queries.weather_reply(llm.Intent("query_weather", **kwargs))
    assert "目前只" in reply


@pytest.mark.asyncio
async def test_stale_forecast_is_labelled_before_numbers(monkeypatch, forecast):
    forecast["fetched_at"] = "2026-11-21T19:00:00+08:00"
    async def refresh(force=False):
        return forecast, True
    monkeypatch.setattr(updates, "refresh_weather", refresh)
    reply = await queries.weather_reply(llm.Intent("query_weather"))
    assert reply.startswith("天气更新失败") and "11月21日19:00" in reply
    assert reply.index("旧预报") < reply.index("10到20")
    assert "现在18" not in reply


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["absent", "wrong_day", "incomplete"])
async def test_weather_missing_data_is_not_invented(monkeypatch, forecast, mode):
    payload = deepcopy(forecast)
    if mode == "absent":
        payload = None
    elif mode == "wrong_day":
        payload["days"] = [{"date": "2026-11-21", "text": "晴", "high": 99, "low": 98}]
    else:
        payload["days"][0] = {"date": "2026-11-22", "text": "未知", "low": None, "high": float('nan')}
    async def refresh(force=False):
        return payload, True
    monkeypatch.setattr(updates, "refresh_weather", refresh)
    reply = await queries.weather_reply(llm.Intent("query_weather"))
    assert any(word in reply for word in ("查不到", "暂无", "不完整"))
    assert "99" not in reply and "nan" not in reply


def test_schedule_complete_count_three_details_and_device_isolation():
    for i in range(5):
        calendar.add_event("a", f"安排{i}", f"2026-11-22T{9+i:02}:00:00+08:00")
    calendar.add_event("b", "他人私密安排", "2026-11-22T08:00:00+08:00")
    calendar.add_event("a", "明天安排", "2026-11-23T08:00:00+08:00")
    reply = queries.schedule_reply("a", llm.Intent("query_schedule", query_date=NOW.date()))
    assert "共5条" in reply and "前3条" in reply
    assert all(f"安排{i}" in reply for i in range(3))
    assert "安排3" not in reply and "明天安排" not in reply and "私密" not in reply


def test_schedule_spanning_event_and_exclusive_midnight_end():
    calendar.add_event("a", "全天活动", "2026-11-21T00:00:00+08:00", "2026-11-23T00:00:00+08:00", all_day=True)
    calendar.add_event("a", "跨日值班", "2026-11-21T23:00:00+08:00", "2026-11-22T02:00:00+08:00")
    calendar.add_event("a", "已结束", "2026-11-21T20:00:00+08:00", "2026-11-22T00:00:00+08:00")
    reply = queries.schedule_reply("a", llm.Intent("query_schedule", query_date=NOW.date()))
    assert "共2条" in reply and "全天 全天活动" in reply and "跨日 跨日值班" in reply
    assert "已结束" not in reply


def test_schedule_old_date_empty_and_recurrence_disclosure():
    calendar.add_event("a", "每日例会", "2026-11-20T09:00:00+08:00", rrule="FREQ=DAILY")
    reply = queries.schedule_reply("a", llm.Intent("query_schedule", query_date=date(2026, 11, 21)))
    assert "11月21日" in reply and "共0条" in reply and "重复日程尚未展开" in reply
    assert "不代表" in reply and "每日例会" not in reply


def test_schedule_range_asks_for_one_day_without_reading(monkeypatch):
    monkeypatch.setattr(calendar, "day_snapshot", lambda *a: pytest.fail("range must not read a single day"))
    reply = queries.schedule_reply("a", llm.Intent("query_schedule", query_scope="unsupported"))
    assert "某一天" in reply


@pytest.mark.parametrize("target", ["brightness", "volume", "page"])
@pytest.mark.asyncio
async def test_control_is_explicitly_unexecuted_without_toast(monkeypatch, target):
    async def forbidden(*a, **kw):
        raise AssertionError("unsupported control must not send fake action")
    monkeypatch.setattr(pipeline.hub, "send_control", forbidden)
    reply = await pipeline._dispatch("a", llm.Intent("control", target=target, value="50", reply="好，已调好"), pipeline.UtteranceResult())
    assert "没有执行" in reply and "还没接通" in reply


@pytest.mark.asyncio
async def test_schedule_dispatch_ignores_model_confirmation():
    result = await pipeline._dispatch("a", llm.Intent("query_schedule", reply="有99条"), pipeline.UtteranceResult())
    assert "共0条" in result and "99" not in result


@pytest.mark.asyncio
async def test_weather_pushes_only_changes_and_stale_transitions(monkeypatch, forecast):
    state = [forecast, False]
    sent = []
    async def refresh(force=False):
        return state[0], state[1]
    async def send(device, message):
        sent.append((device, message))
        return device != "offline"
    monkeypatch.setattr(weather, "refresh", refresh)
    monkeypatch.setattr(updates.hub, "online_devices", lambda: ["a", "b"])
    monkeypatch.setattr(updates.hub, "send_control", send)
    await updates.refresh_weather()
    assert len(sent) == 2 and all(msg["type"] == "ui.weather" for _, msg in sent)
    await updates.refresh_weather()
    assert len(sent) == 2
    state[1] = True
    await updates.refresh_weather()
    assert len(sent) == 4 and sent[-1][1]["stale"] is True
    state[1] = False
    await updates.refresh_weather()
    assert len(sent) == 6 and sent[-1][1]["stale"] is False


@pytest.mark.asyncio
async def test_concurrent_weather_refresh_is_serial_and_cancel_releases_lock(monkeypatch, forecast):
    entered = asyncio.Event()
    calls = 0
    async def refresh(force=False):
        nonlocal calls
        calls += 1
        entered.set()
        if calls == 1:
            await asyncio.Event().wait()
        return forecast, False
    monkeypatch.setattr(weather, "refresh", refresh)
    monkeypatch.setattr(updates.hub, "online_devices", lambda: [])
    first = asyncio.create_task(updates.refresh_weather())
    await entered.wait()
    second = asyncio.create_task(updates.refresh_weather())
    await asyncio.sleep(0)
    assert calls == 1
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert await asyncio.wait_for(second, 1) == (forecast, False)
    assert not updates._weather_lock.locked()


@pytest.mark.asyncio
async def test_weather_unavailable_clears_display_with_stale_placeholder(monkeypatch):
    sent = []
    async def refresh(force=False):
        return None, True
    async def send(device, message):
        sent.append(message)
        return False
    monkeypatch.setattr(weather, "refresh", refresh)
    monkeypatch.setattr(updates.hub, "online_devices", lambda: ["offline"])
    monkeypatch.setattr(updates.hub, "send_control", send)
    assert await updates.refresh_weather() == (None, True)
    assert sent[0]["stale"] is True and sent[0]["now"] is None and sent[0]["days"] == []


def test_weather_http_refresh_uses_real_update_path(monkeypatch, forecast):
    sent = []
    forced = []
    async def refresh(force=False):
        forced.append(force)
        return forecast, False
    async def send(device, message):
        sent.append((device, message))
        return True
    monkeypatch.setattr(weather, "refresh", refresh)
    monkeypatch.setattr(updates.hub, "online_devices", lambda: ["online"])
    monkeypatch.setattr(updates.hub, "send_control", send)
    client = TestClient(main.app)
    response = client.get("/api/v1/weather?refresh=true")
    assert response.status_code == 200 and forced == [True]
    assert sent == [("online", {"type": "ui.weather", "stale": False, **forecast})]


def test_ics_http_import_pushes_calendar_and_prompt_only_after_change(monkeypatch):
    sent = []
    async def send(device, message):
        sent.append((device, message))
        return True
    monkeypatch.setattr(updates.hub, "send_control", send)
    ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:真实日程\nDTSTART:20261122T090000\nEND:VEVENT\nEND:VCALENDAR"
    with TestClient(main.app, raise_server_exceptions=True) as client:
        # lifespan 天气任务只读隔离库，替身阻止任何外网访问。
        response = client.post("/api/v1/calendar/import?device_id=a", json={"ics_text": ics})
        assert response.status_code == 200 and response.json()["added"] == 1
        messages = [message for device, message in sent if device == "a" and message["type"] != "ui.weather"]
        assert [item["type"] for item in messages] == ["ui.calendar", "ui.prompt"]
        assert messages[0]["events"][0]["title"] == "真实日程"
        count = len(sent)
        assert client.post("/api/v1/calendar/import?device_id=a", json={"ics_text": ics}).json()["added"] == 0
        assert len(sent) == count


@pytest.mark.asyncio
async def test_cleanup_pushes_real_remaining_items_to_changed_device_only(monkeypatch):
    item = todos.add("changed", "已做")
    todos.mark_done("changed", item["id"])
    todos.add("changed", "保留")
    todos.add("other", "其他设备")
    sent = []
    async def send(device, message):
        sent.append((device, message))
        return True
    monkeypatch.setattr(updates.hub, "send_control", send)
    await main._cleanup_once()
    assert [message["type"] for _, message in sent] == ["ui.todo", "ui.prompt"]
    assert all(device == "changed" for device, _ in sent)
    assert sent[0][1]["total"] == 1 and sent[0][1]["items"][0]["title"] == "保留"


@pytest.mark.parametrize("stamp", ["2026-11-22T16:30:00", "2026-11-23T16:30:00+08:00", None])
def test_invalid_or_future_weather_timestamp_is_stale(monkeypatch, forecast, stamp):
    forecast["fetched_at"] = stamp
    monkeypatch.setattr(weather, "load_cache", lambda: forecast)
    assert weather.get_cached_or_placeholder()[1] is True
