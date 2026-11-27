"""Keep real connections alive to verify closure without relying on GC timing."""
from contextlib import closing
import gc
import sqlite3

import pytest

from app import db, todos
from app.config import settings


@pytest.fixture
def tracked_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "lifecycle.db")
    original_connect = sqlite3.connect
    opened = []
    control = {"fail_pragma": None, "peak": 0}

    class TrackedConnection(sqlite3.Connection):
        explicitly_closed = False

        def close(self):
            super().close()
            self.explicitly_closed = True

        def execute(self, sql, *args, **kwargs):
            if sql == control["fail_pragma"]:
                raise sqlite3.OperationalError("injected connection setup failure")
            return super().execute(sql, *args, **kwargs)

    def tracked_connect(*args, **kwargs):
        conn = original_connect(*args, factory=TrackedConnection, **kwargs)
        opened.append(conn)
        control["peak"] = max(control["peak"], sum(not c.explicitly_closed for c in opened))
        return conn

    monkeypatch.setattr(db.sqlite3, "connect", tracked_connect)
    try:
        yield opened, control
    finally:
        for conn in opened:
            conn.close()


def prepare(opened):
    db.init_db()
    item = todos.add("lifecycle", "保留事务语义")
    # Keep each case focused on the operation under test, even on the old code.
    for conn in opened:
        conn.close()
    opened.clear()
    return item["id"]


def assert_closed(opened):
    assert opened
    assert all(conn.explicitly_closed for conn in opened), "connection retained after operation"


def test_schema_initialization_closes_connection(tracked_database):
    opened, _ = tracked_database
    db.init_db()
    assert_closed(opened)
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM todos").fetchone()[0] == 0


@pytest.mark.parametrize("operation", [
    "add", "get", "list_open", "list_done", "mark_done", "set_done", "remove",
    "cleanup_daily", "list_all",
])
def test_legacy_todo_operation_closes_before_return(tracked_database, operation):
    opened, _ = tracked_database
    todo_id = prepare(opened)
    if operation == "add":
        result = todos.add("lifecycle", "已提交")
        assert result["title"] == "已提交"
    elif operation == "cleanup_daily":
        assert todos.cleanup_daily("lifecycle", "2000-01-01T04:00:00+08:00") == 0
    elif operation in ("list_open", "list_done", "list_all"):
        getattr(todos, operation)("lifecycle")
    elif operation == "set_done":
        assert todos.set_done("lifecycle", todo_id, True)["done"] == 1
    else:
        getattr(todos, operation)("lifecycle", todo_id)
    assert_closed(opened)
    # A new connection sees committed writes; closing must not discard them.
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT done FROM todos WHERE id=?", (todo_id,)).fetchone()
        if operation == "remove":
            assert row is None
        else:
            assert row[0] == int(operation in ("mark_done", "set_done"))


def test_missing_todo_and_invalid_schema_close_on_error(tracked_database, monkeypatch):
    opened, _ = tracked_database
    prepare(opened)
    with pytest.raises(KeyError):
        todos.get("lifecycle", -1)
    assert_closed(opened)
    assert todos.set_done("lifecycle", -1, True) is None
    assert_closed(opened)
    monkeypatch.setattr(db, "SCHEMA", "INVALID SQL;")
    with pytest.raises(sqlite3.OperationalError):
        db.init_db()
    assert_closed(opened)


@pytest.mark.parametrize("pragma", ["PRAGMA journal_mode=WAL", "PRAGMA foreign_keys=ON"])
def test_failed_connection_setup_closes_before_raising(tracked_database, pragma):
    opened, control = tracked_database
    control["fail_pragma"] = pragma
    with pytest.raises(sqlite3.OperationalError, match="injected connection setup failure"):
        db.connect()
    assert_closed(opened)


def test_commit_failure_rolls_back_and_closes(tracked_database):
    opened, _ = tracked_database
    todo_id = prepare(opened)
    with closing(db.connect()) as conn, conn:
        conn.executescript("""
            CREATE TABLE commit_guard(
                todo_id INTEGER REFERENCES todos(id) DEFERRABLE INITIALLY DEFERRED
            );
            CREATE TRIGGER reject_done AFTER UPDATE OF done ON todos WHEN NEW.done=1
            BEGIN INSERT INTO commit_guard VALUES(-1); END;
        """)
        version_before = conn.execute("SELECT version FROM todo_versions WHERE device_id='lifecycle'").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        todos.mark_done("lifecycle", todo_id)
    assert_closed(opened)
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT done FROM todos WHERE id=?", (todo_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM commit_guard").fetchone()[0] == 0
        assert conn.execute("SELECT version FROM todo_versions WHERE device_id='lifecycle'").fetchone()[0] == version_before


def test_repeated_reads_do_not_accumulate_connections_with_gc_disabled(tracked_database):
    opened, control = tracked_database
    todo_id = prepare(opened)
    control["peak"] = 0
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(40):
            todos.get("lifecycle", todo_id)
            todos.list_open("lifecycle")
            todos.list_done("lifecycle")
            todos.list_all("lifecycle")
        active = sum(not conn.explicitly_closed for conn in opened)
        print(f"sqlite lifecycle: operations=160 active_after={active} peak={control['peak']} gc_disabled=True")
        assert active == 0
        assert control["peak"] == 1
    finally:
        if was_enabled:
            gc.enable()
