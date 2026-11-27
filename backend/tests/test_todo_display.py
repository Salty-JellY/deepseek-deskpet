"""ADR-009: bounded display, complete counts, reconnect and snapshot consistency."""
from contextlib import closing

from fastapi.testclient import TestClient
import pytest

from app import db, protocol, snapshot, todos, weather
from app.main import app


@pytest.fixture(autouse=True)
def schema():
    db.init_db()


def seed(device, count):
    records = []
    with closing(db.connect()) as conn, conn:
        for index in range(count):
            due = None if index % 5 == 0 else f"2099-01-{1 + index % 28:02d}T10:00:00+08:00"
            done = index % 3 == 0
            cursor = conn.execute(
                "INSERT INTO todos(device_id, title, due_at, done, source, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (device, f"事项{index:03d}", due, int(done), "test", "2026-11-21T10:00:00+08:00"),
            )
            records.append({"id": cursor.lastrowid, "title": f"事项{index:03d}",
                            "due_at": due, "done": done})
    return sorted(records, key=lambda item: (item["due_at"] is None, item["due_at"] or "", item["id"]))


def todo_message(device):
    return next(message for message in snapshot.snapshot_messages(device) if message["type"] == "ui.todo")


@pytest.mark.parametrize("count", [0, 6, 8, 10, 24, 25, 305])
def test_display_boundaries_preserve_all_data_and_exact_counts(count):
    device = f"display-limit-{count}"
    expected = seed(device, count)
    view = todo_message(device)
    assert view["items"] == expected[:24]
    assert len(view["items"]) == min(count, 24)
    assert view["total"] == count
    assert view["open_count"] == sum(not item["done"] for item in expected)
    assert todos.count_open(device) == view["open_count"]
    assert snapshot.todo_count(device) == view["open_count"]
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM todos WHERE device_id = ?", (device,)).fetchone()[0] == count


def test_display_counts_are_scoped_to_device_and_promote_hidden_item():
    device = "display-isolated"
    expected = seed(device, 25)
    seed("display-other-device", 30)
    assert todo_message(device)["total"] == 25
    assert todos.remove(device, expected[0]["id"])
    view = todo_message(device)
    assert view["items"] == expected[1:]
    assert view["total"] == 24
    assert view["open_count"] == sum(not item["done"] for item in expected[1:])
    for item in expected[1:-1]:
        todos.remove(device, item["id"])
    assert todo_message(device)["items"] == expected[-1:]
    assert todo_message(device)["total"] == 1


def test_protocol_still_supports_legacy_callers():
    assert protocol.ui_todo([], "2026-11-21") == {
        "type": "ui.todo", "date": "2026-11-21", "items": [],
    }


def test_ctrl_reconnect_keeps_last_visible_checkbox_and_reports_hidden_add(monkeypatch):
    async def offline_weather():
        return None, True

    monkeypatch.setattr(weather, "refresh", offline_weather)
    device = "display-reconnect"
    seed(device, 25)
    with TestClient(app) as client:
        with client.websocket_connect(f"/api/v1/device/ctrl?device_id={device}") as ws:
            ws.send_json({"type": "hello", "fw": "test", "caps": ["todo"]})
            initial = next(message for message in [ws.receive_json() for _ in range(5)]
                           if message["type"] == "ui.todo")
            target = initial["items"][-1]
            done = not target["done"]
            ws.send_json({"type": "todo.set", "id": target["id"], "done": done})
            updated = next(message for message in [ws.receive_json() for _ in range(2)]
                           if message["type"] == "ui.todo")
            assert updated["items"][-1]["id"] == target["id"]
            assert updated["items"][-1]["done"] is done
            assert updated["total"] == 25
            assert updated["open_count"] == initial["open_count"] + (-1 if done else 1)
        added = todos.add(device, "新待办在显示范围之外")
        with client.websocket_connect(f"/api/v1/device/ctrl?device_id={device}") as ws:
            ws.send_json({"type": "hello", "fw": "test", "caps": ["todo"]})
            fresh = next(message for message in [ws.receive_json() for _ in range(5)]
                         if message["type"] == "ui.todo")
            assert fresh["total"] == 26
            assert fresh["open_count"] == updated["open_count"] + 1
            assert fresh["items"] == updated["items"]
            assert added["id"] not in {item["id"] for item in fresh["items"]}
        assert todos.get(device, added["id"])["done"] == 0


def test_display_rows_and_counts_use_one_read_snapshot(monkeypatch):
    device = "display-concurrent-write"
    expected = seed(device, 3)
    real_connect = db.connect
    inserted = False

    def traced_connect():
        conn = real_connect()

        def trace(sql):
            nonlocal inserted
            if sql.startswith("SELECT id, title") and not inserted:
                # The count SELECT has already established a read snapshot. A WAL
                # writer commits now; rows and counts must still describe that snapshot.
                inserted = True
                with closing(real_connect()) as writer, writer:
                    writer.execute(
                        "INSERT INTO todos(device_id,title,done,created_at) VALUES(?,?,0,?)",
                        (device, "并发新增", "2026-11-21T11:00:00+08:00"),
                    )

        conn.set_trace_callback(trace)
        return conn

    monkeypatch.setattr(todos, "connect", traced_connect)
    view = todos.display_snapshot(device, 24)
    assert inserted
    assert view["total"] == 3
    assert view["items"] == expected
    assert todos.count_open(device) == view["open_count"] + 1
