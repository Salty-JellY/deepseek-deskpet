"""Reproduce the pre-F21 alarm gaps in an isolated database, without API/device calls.

Run with backend/.venv/Scripts/python.exe tools/audit_alarm_readiness.py.
This is a readiness audit of the old skeleton, not a passing alarm implementation test.
"""
from contextlib import closing
import gc
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="deskpet-alarm-audit-") as temporary:
        # Set before importing app.config: .env cannot replace these values.
        os.environ["DESKPET_DB_PATH"] = str(Path(temporary) / "audit.db")
        os.environ["DESKPET_DEEPSEEK_KEY"] = ""
        os.environ["DESKPET_DEVICE_TOKEN"] = ""
        sys.path.insert(0, str(ROOT / "backend"))
        from app import alarms, db
        from app.config import settings

        assert settings.db_path.resolve() == (Path(temporary) / "audit.db").resolve()
        db.init_db()

        device = "audit-capacity"
        for minute in range(20):
            alarms.add(device, f"07:{minute:02d}", f"sample-{minute}", "daily")
        version_before = alarms.get_version(device)
        error = None
        try:
            alarms.add(device, "23:59", "sample-21", "daily")
        except StopIteration as exc:
            error = type(exc).__name__
        with closing(db.connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM alarms WHERE device_id=?", (device,)).fetchone()[0]
        visible = len(alarms.list_items(device))
        assert error == "StopIteration" and total == 21 and visible == 20
        assert alarms.get_version(device) == version_before + 1
        capacity = {"stored": total, "returned": visible, "caller_error_after_commit": error}

        device = "audit-snapshot"
        original_get_version = alarms.get_version

        def write_between_reads(target):
            version = original_get_version(target)
            alarms.add(target, "08:00", "sample-race", "daily")
            return version

        # Deterministic interleaving at the two read boundaries; no timing guesses.
        with patch.object(alarms, "get_version", side_effect=write_between_reads):
            returned_version, rows = alarms.snapshot(device)
        actual_version = original_get_version(device)
        assert returned_version + 1 == actual_version and len(rows) == 1
        snapshot = {"returned_version": returned_version, "row_count": len(rows), "actual_version": actual_version}

        device = "audit-validation"
        saved = alarms.add(device, "not-a-time", "sample-invalid", "hourly")
        assert saved["at"] == "not-a-time" and saved["repeat"] == "hourly"
        before = alarms.get_version(device)
        alarms.set_enabled(device, saved["id"], True)
        after = alarms.get_version(device)
        assert after == before + 1

        binding = (ROOT / "firmware/main/ui/ctrl_binding.cc").read_text(encoding="utf-8")
        control = (ROOT / "firmware/main/app/ctrl_client.cc").read_text(encoding="utf-8")
        assert '"alarm.sync"' not in binding and '"alarm"' in control
        # Old CRUD uses sqlite's transaction context without explicit close;
        # finalize its unreachable connection cycles before Windows removes files.
        gc.collect()
        print(json.dumps({
            "scope": "temporary SQLite only; no API, backend service or hardware calls",
            "capacity_gap": capacity,
            "snapshot_read_gap": snapshot,
            "invalid_time_and_repeat_persisted": True,
            "no_op_enable_version_delta": after - before,
            "firmware_advertises_alarm_but_binding_has_no_handler": True,
        }, indent=2))


if __name__ == "__main__":
    main()
