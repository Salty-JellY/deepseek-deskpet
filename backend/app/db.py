"""SQLite 访问层：schema 与连接管理。

表结构以 docs/03-tech-plan.md §5.3 为准；alarms 是云端真源 + 设备 NVS 镜像（ADR-004）。
时间一律存 ISO8601 本地时间字符串（Asia/Shanghai），与设备显示口径一致。
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

from .config import settings

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS todos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL,
  title TEXT NOT NULL,
  due_at TEXT,
  done INTEGER NOT NULL DEFAULT 0,
  source TEXT,
  created_at TEXT NOT NULL,
  done_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_todos_device_done ON todos(device_id, done, due_at);

CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL,
  title TEXT NOT NULL,
  start_at TEXT NOT NULL,
  end_at TEXT,
  all_day INTEGER NOT NULL DEFAULT 0,
  rrule TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_device_start ON events(device_id, start_at);

CREATE TABLE IF NOT EXISTS alarms(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL,
  at TEXT NOT NULL,
  label TEXT,
  repeat TEXT,
  enabled INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_alarms_device ON alarms(device_id, enabled);

CREATE TABLE IF NOT EXISTS devices(
  device_id TEXT PRIMARY KEY,
  alarm_version INTEGER NOT NULL DEFAULT 2,
  board TEXT,
  fw TEXT,
  last_seen TEXT
);

CREATE TABLE IF NOT EXISTS weather_cache(
  key TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alarm_undo(
  device_id TEXT PRIMARY KEY, operation_id TEXT NOT NULL, expires_at REAL NOT NULL,
  version INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alarm_results(
  device_id TEXT NOT NULL, alarm_id INTEGER NOT NULL, scheduled_at INTEGER NOT NULL,
  status TEXT NOT NULL, PRIMARY KEY(device_id,alarm_id)
);
CREATE TABLE IF NOT EXISTS voice_action_domains(
  device_id TEXT PRIMARY KEY, domain TEXT NOT NULL, changed_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  prompt TEXT NOT NULL,
  status TEXT NOT NULL,
  result TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS assistant_profiles(
  device_id TEXT PRIMARY KEY,
  revision INTEGER NOT NULL,
  payload TEXT NOT NULL
);

-- ADR-017: revision covers every writer, including legacy touch/cleanup paths.
CREATE TABLE IF NOT EXISTS todo_versions(device_id TEXT PRIMARY KEY, version INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS todo_version_insert AFTER INSERT ON todos BEGIN
  INSERT INTO todo_versions VALUES(NEW.device_id,1)
  ON CONFLICT(device_id) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS todo_version_update AFTER UPDATE ON todos BEGIN
  INSERT INTO todo_versions VALUES(OLD.device_id,1)
  ON CONFLICT(device_id) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS todo_version_delete AFTER DELETE ON todos BEGIN
  INSERT INTO todo_versions VALUES(OLD.device_id,1)
  ON CONFLICT(device_id) DO UPDATE SET version=version+1;
END;
CREATE TABLE IF NOT EXISTS todo_undo_meta(
  device_id TEXT PRIMARY KEY, operation_id TEXT NOT NULL,
  expires_at REAL NOT NULL, version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS todo_undo_rows(
  device_id TEXT NOT NULL, id INTEGER NOT NULL, title TEXT NOT NULL, due_at TEXT,
  done INTEGER NOT NULL, source TEXT, created_at TEXT NOT NULL, done_at TEXT,
  PRIMARY KEY(device_id,id)
);
CREATE TABLE IF NOT EXISTS todo_undo_targets(
  device_id TEXT NOT NULL, id INTEGER NOT NULL, PRIMARY KEY(device_id,id)
);
"""


def connect() -> sqlite3.Connection:
    """打开连接（WAL + 行工厂），初始化失败时释放连接。

    调用方负责close；写操作使用with closing(connect()) as conn, conn，
    先提交/回滚再关闭。sqlite3.Connection自身的with不会关闭连接。
    """
    path: Path = settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
    except BaseException:
        conn.close()
        raise
    return conn


def init_db() -> None:
    with closing(connect()) as conn, conn:
        conn.executescript(SCHEMA)
    logger.info("sqlite ready: %s", settings.db_path)
