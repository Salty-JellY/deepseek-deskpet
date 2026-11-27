"""Actual SQL + fake device ACKs, no production data or external services."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json

import pytest
from app import action_domains, agent_tools, alarm_sync, alarm_tools, alarms, db, profiles, todo_tools
from app.alarm_contracts import AlarmAdd, AlarmQuery, AlarmSelect, AlarmUpdate
from app.config import settings
from app.hub import hub
from app.tool_contracts import Add, Select

@pytest.fixture
def device(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "db_path", tmp_path / "alarms.db")
    monkeypatch.setattr(alarms, "now", lambda: datetime(2026, 11, 23, 12, 0, 37, tzinfo=alarms.TZ))
    db.init_db()
    alarm_tools._contexts.clear()
    todo_tools._contexts.clear()
    action_domains._pending.clear()
    alarm_sync._waiters.clear()
    monkeypatch.setattr(hub, "_controls", {})
    monkeypatch.setattr(hub, "_devices", {})
    return "alarm-test"

def seed(device, count=1):
    return [alarms.add(device, f"07:{i:02d}", f"起床{i}", "daily") for i in range(count)]

def test_limit_is_atomic_including_disabled_and_twenty_first_never_commits(device):
    rows = seed(device, 20)
    alarms.set_enabled(device, rows[0]["id"], False)
    before = alarms.snapshot(device)
    with pytest.raises(ValueError, match="20"):
        alarms.add(device, "23:59", "最后", "daily")
    assert alarms.snapshot(device) == before
    assert alarms.add(device + "-other", "23:59", "别的", "daily")

def test_parallel_capacity_writers_cannot_overfill(device):
    def add(i):
        try:
            alarms.add(device, "08:00", f"事务{i}", "weekday")
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(add, range(25))) == 20
    assert len(alarms.list_items(device)) == 20

@pytest.mark.parametrize("at,repeat,label", [
    ("07:00", "none", "x"), ("not-a-time", "daily", "x"),
    ("24:00", "daily", "x"), ("07:60", "weekday", "x"),
    ("07:00", "hourly", "x"), ("07:00", "daily", " "),
    ("07:00", "daily", "x\ny"), ("07:00", "daily", "鱼"*25),
    ("2026-11-22T14:00:00+08:00", "none", "x"),
    ("2026-11-23T14:00:00", "none", "x"),
    ("2026-02-30T14:00:00+08:00", "none", "x"),
])
def test_invalid_values_reject_without_version_change(device, at, repeat, label):
    with pytest.raises(ValueError):
        alarms.add(device, at, label, repeat)
    assert alarms.snapshot(device) == (2, [])

def test_snapshot_uses_one_read_transaction_during_concurrent_commit(device, monkeypatch):
    original, injected = alarms._rows, False
    def read(conn, target):
        nonlocal injected
        if not injected:
            injected = True
            seed(target)
        return original(conn, target)
    monkeypatch.setattr(alarms, "_rows", read)
    assert alarms.snapshot(device) == (2, [])
    assert alarms.get_version(device) == 3

def test_idempotent_enable_does_not_advance_version(device):
    row = seed(device)[0]
    ver = alarms.get_version(device)
    assert alarms.set_enabled(device, row["id"], True)
    assert alarms.get_version(device) == ver
    assert not alarms.set_enabled(device + "other", row["id"], False)

def test_bad_legacy_alarm_does_not_disconnect_other_ui_or_accept_results(device):
    from app import snapshot
    row = seed(device)[0]
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE alarms SET at='broken' WHERE id=?", (row["id"],))
    messages = snapshot.snapshot_messages(device)
    assert [m["type"] for m in messages] == ["ui.prompt", "ui.todo", "ui.calendar", "ui.weather"]
    assert not alarms.record_result(device, row["id"], 1795406400, "completed")

@pytest.mark.asyncio
async def test_committed_alarm_retained_when_sync_raises(device, monkeypatch):
    ws = Device(device)
    await hub.touch(device, caps=["alarm.v1"])
    await hub.register_control(device, ws)
    async def fail(*args):
        raise RuntimeError("network failed after commit")
    monkeypatch.setattr(alarm_sync, "push", fail)
    result = await agent_tools.execute(device, [{"name": "alarm_add", "arguments": {"label": "喝水", "at": "12:15", "repeat": "daily"}}], profile=profiles.AssistantProfile(), text="每天提醒")
    assert result[0]["changed"] == 1 and "设备尚未确认" in result[0]["reply"]
    assert len(alarms.list_items(device)) == 1

def test_query_date_repeats_pagination_and_stale_position(device):
    seed(device, 4)
    alarms.add(device, "08:00", "周末", "weekend")
    first = alarm_tools.query(device, AlarmQuery(query_date="2026-11-23"))
    assert first["total"] == 4 and len(first["ids"]) == 3
    second = alarm_tools.query(device, AlarmQuery(page="next"))
    assert len(second["ids"]) == 1
    seed(device + "other")
    alarms.add(device, "09:00", "变化", "daily")
    with pytest.raises(ValueError, match="变化"):
        alarm_tools.mutate(device, "alarm_update", AlarmUpdate(position=1, enabled=False))
    assert alarm_tools.query(device, AlarmQuery(query_date="2026-11-28"))["total"] == 6

def test_exact_duplicate_labels_need_real_position_and_updates_preserve_seconds(device):
    seed(device, 2)
    alarms.add(device, "08:00", "起床0", "weekday")
    with pytest.raises(ValueError, match="多个"):
        alarm_tools.mutate(device, "alarm_delete", AlarmSelect(label="起床0"))
    page = alarm_tools.query(device, AlarmQuery(label="起床0"))
    assert len(page["ids"]) == 2
    result = alarm_tools.mutate(device, "alarm_update", AlarmUpdate(position=1, at="2026-11-23T12:10:37+08:00", repeat="none"))
    assert result["changed"] == 1
    assert any(row["at"].endswith("12:10:37+08:00") for row in alarms.list_items(device))

def test_clear_confirmation_undo_restores_twenty_full_rows(device):
    before = seed(device, 20)
    before = alarms.list_items(device)
    proposed = alarm_tools.mutate(device, "alarm_delete", AlarmSelect(scope="all"))
    assert proposed["pending"] and len(alarms.list_items(device)) == 20
    assert alarm_tools.confirm(device, "confirm", "好")["changed"] == 0
    assert alarm_tools.confirm(device, "confirm", "不要确认删除闹钟")["changed"] == 0
    assert alarm_tools.confirm(device, "confirm", "确认删除闹钟")["changed"] == 20
    assert alarms.list_items(device) == []
    assert alarm_tools.undo(device)["changed"]
    assert alarms.list_items(device) == before
    assert alarm_tools.undo(device)["changed"] == 0

def test_confirmation_and_undo_domains_do_not_cross(device):
    seed(device)
    todo_tools.mutate(device, "todo_add", Add(title="待办"))
    todo_tools.mutate(device, "todo_delete", Select(scope="all"))
    alarm_tools.mutate(device, "alarm_delete", AlarmSelect(scope="all"))
    assert todo_tools.confirm(device, "confirm", "确认删除")["changed"] == 0
    assert alarm_tools.confirm(device, "confirm", "确认删除闹钟")["changed"]
    assert todo_tools.undo(device)["changed"] == 0
    assert alarm_tools.undo(device)["changed"]
    assert todo_tools.undo(device)["changed"] == 0

def test_confirmation_revision_and_undo_expiry(device, monkeypatch):
    seed(device)
    alarm_tools.mutate(device, "alarm_delete", AlarmSelect(scope="all"))
    alarms.add(device, "09:00", "另一个", "daily")
    with pytest.raises(ValueError, match="变化"):
        alarm_tools.confirm(device, "confirm", "确认删除闹钟")
    alarm_tools.mutate(device, "alarm_update", AlarmUpdate(label="另一个", enabled=False))
    monkeypatch.setattr(alarm_tools.time, "time", lambda: 99999999999)
    assert alarm_tools.undo(device)["changed"] == 0

def test_snapshot_size_old_bad_rows_and_version_overflow_fail_closed(device):
    seed(device)
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE devices SET alarm_version=? WHERE device_id=?", (alarms.MAX_INT, device))
    with pytest.raises(ValueError, match="上限"):
        alarms.add(device, "08:00", "越界", "daily")
    assert len(alarms.list_items(device)) == 1
    with pytest.raises(ValueError, match="4096"):
        alarms.message(2, [{"label": "鱼"*2000}])
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE alarms SET at='wrong' WHERE device_id=?", (device,))
    with pytest.raises(ValueError):
        alarms.snapshot(device)

class Device:
    def __init__(self, device, reply=True):
        self.device, self.reply, self.sent = device, reply, []
    async def send_json(self, message):
        self.sent.append(message)
        if self.reply:
            alarm_sync.receive(self.device, {"id": "alarm.sync", "ok": True, "version": message["version"], "clock_valid": True, "volume": 40}, self)

@pytest.mark.asyncio
async def test_actual_tool_execution_requires_capability_permissions_and_ack(device):
    call = [{"name": "alarm_add", "arguments": {"label": "喝水", "at": "2026-11-23T12:10:37+08:00"}}]
    outcome = await agent_tools.execute(device, call, profile=profiles.DEFAULT_PROFILE, text="十分钟后提醒喝水")
    assert outcome[0]["changed"] == 0 and not alarms.list_items(device)
    ws = Device(device)
    await hub.touch(device, caps=["alarm.v1"])
    await hub.register_control(device, ws)
    outcome = await agent_tools.execute(device, call, profile=profiles.AssistantProfile(alarm_write=False), text="提醒")
    assert outcome[0]["changed"] == 0
    outcome = await agent_tools.execute(device, call, profile=profiles.DEFAULT_PROFILE, text="提醒")
    assert outcome[0]["changed"] == 1 and "设备已确认" in outcome[0]["reply"]
    assert ws.sent[0]["items"][0]["at"].endswith("12:10:37+08:00")

@pytest.mark.asyncio
async def test_wrong_connection_ack_timeout_cancel_and_disconnect_release(device, monkeypatch):
    seed(device)
    ws, old = Device(device, False), Device(device, False)
    await hub.touch(device, caps=["alarm.v1"])
    await hub.register_control(device, ws)
    monkeypatch.setattr(alarm_sync, "TIMEOUT", 0.03)
    task = asyncio.create_task(alarm_sync.push(device, 3))
    await asyncio.sleep(0)
    alarm_sync.receive(device, {"id": "alarm.sync", "ok": True, "version": 3}, old)
    assert await task is None and not alarm_sync._waiters
    task = asyncio.create_task(alarm_sync.push(device, 3))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not alarm_sync._waiters
    task = asyncio.create_task(alarm_sync.push(device, 3))
    await asyncio.sleep(0)
    alarm_sync.disconnected(device, ws)
    assert await task is None and not alarm_sync._waiters

def test_results_validate_occurrence_idempotency_and_device_isolation(device):
    row = seed(device)[0]
    stamp = int(datetime(2026, 11, 23, 7, tzinfo=alarms.TZ).timestamp())
    assert alarms.record_result(device, row["id"], stamp, "completed")
    assert not alarms.record_result(device, row["id"], stamp, "playing")
    assert not alarms.record_result(device + "other", row["id"], stamp, "completed")
    assert not alarms.record_result(device, row["id"], stamp+1, "completed")

def test_profiles_old_payload_defaults_and_strict_permissions():
    assert profiles.AssistantProfile.model_validate_json('{"name":"旧配置"}').alarm_write
    with pytest.raises(ValueError):
        profiles.AssistantProfile(alarm_write=1)

@pytest.mark.asyncio
async def test_real_control_receive_loop_resolves_sync_and_records_result(device):
    from fastapi import WebSocketDisconnect
    from app.ctrl import handle_ctrl
    ready, pong = asyncio.Event(), asyncio.Event()
    class Socket:
        headers = {}
        query_params = {"device_id": device}
        def __init__(self):
            self.incoming = asyncio.Queue()
            self.incoming.put_nowait({"type": "hello", "caps": ["alarm.v1"]})
        async def accept(self):
            pass
        async def receive_text(self):
            value = await self.incoming.get()
            if value is None:
                raise WebSocketDisconnect()
            return json.dumps(value)
        async def send_json(self, message):
            if message["type"] == "alarm.sync":
                self.incoming.put_nowait({"type": "ack", "id": "alarm.sync", "ok": True, "version": message["version"], "clock_valid": True, "volume": 40})
                ready.set()
            if message["type"] == "pong":
                pong.set()
    socket = Socket()
    handler = asyncio.create_task(handle_ctrl(socket))
    try:
        await asyncio.wait_for(ready.wait(), 1)
        result = await asyncio.wait_for(agent_tools.execute(device, [{"name": "alarm_add", "arguments": {"at": "12:10", "repeat": "daily", "label": "喝水"}}], profile=profiles.DEFAULT_PROFILE, text="每天中午提醒喝水"), 1)
        assert result[0]["changed"] == 1 and "设备已确认" in result[0]["reply"]
        row = alarms.list_items(device)[0]
        stamp = int(datetime(2026, 11, 23, 12, 10, tzinfo=alarms.TZ).timestamp())
        socket.incoming.put_nowait({"type": "ack", "id": "alarm.result", "alarm_id": row["id"], "scheduled_at": stamp, "status": "completed"})
        socket.incoming.put_nowait({"type": "ping", "ts": 1})
        await asyncio.wait_for(pong.wait(), 1)
        with closing(db.connect()) as conn:
            assert conn.execute("SELECT status FROM alarm_results WHERE device_id=?", (device,)).fetchone()[0] == "completed"
    finally:
        socket.incoming.put_nowait(None)
        await asyncio.wait_for(handler, 1)
    assert not alarm_sync._waiters and hub.control_socket(device) is None
