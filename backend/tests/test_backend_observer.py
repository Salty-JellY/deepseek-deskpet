"""Observe real API boundaries with deterministic clocks; never probe production here."""
import ctypes
import importlib.util
import io
import json
from pathlib import Path
import socket
import struct
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

SPEC = importlib.util.spec_from_file_location("deskpet_observer", Path(__file__).resolve().parents[2] / "tools/observe_backend.py")
observer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(observer)


def metrics(generation="12:100", rss=100, private=90, handles=40):
    return {"generation": generation, "rss_bytes": rss, "private_bytes": private, "handles": handles, "cpu_s": 1.0}


def row(generation="12:100", rss=100):
    return {"kind": "sample", "pid": 12, "health": "ok", "uptime_s": 10, "devices_online": 1, **metrics(generation, rss)}


class Clock:
    def __init__(self):
        self.time = 0.0
        self.waits = []

    def __call__(self):
        return self.time

    def sleep(self, seconds):
        assert 0 < seconds <= 30
        self.waits.append(seconds)
        self.time += seconds


def test_listener_matches_only_local_listening_endpoints_and_rejects_ambiguity():
    def entry(pid, state=2, address=0, port=8000):
        return struct.pack("<6I", state, address, socket.htons(port), 0, 0, pid)
    local = int.from_bytes(socket.inet_aton("127.0.0.1"), "little")
    records = [entry(12), entry(12, address=local), entry(99, state=5), entry(98, port=8001), entry(97, address=123)]
    table = struct.pack("<I", len(records)) + b"".join(records)
    assert observer.listener_from_table(table, 8000) == 12
    assert observer.listener_from_table(table, 9999) is None
    with pytest.raises(observer.ObservationError, match="ambiguous_listener"):
        observer.listener_from_table(struct.pack("<I", 2) + entry(12) + entry(13), 8000)
    with pytest.raises(observer.ObservationError, match="invalid_tcp_table"):
        observer.listener_from_table(struct.pack("<I", 99) + entry(12), 8000)


@pytest.mark.parametrize("failure", ["none", "memory", "handles", "times", "exit_query", "exited"])
def test_native_process_handle_closed_on_success_and_each_failure(failure):
    probe = observer.WindowsProbe.__new__(observer.WindowsProbe)
    closed = []
    def memory(handle, ptr, size):
        assert size == ctypes.sizeof(observer.MemoryCounters)
        ptr._obj.working_set, ptr._obj.private = 101, 91
        return failure != "memory"
    def handles(handle, ptr):
        ptr._obj.value = 41
        return failure != "handles"
    def times(handle, created, exited, kernel, user):
        created._obj.low = 100
        kernel._obj.low, user._obj.low = 10_000_000, 20_000_000
        return failure != "times"
    def exit_code(handle, ptr):
        ptr._obj.value = 0 if failure == "exited" else 259
        return failure != "exit_query"
    probe.kernel = SimpleNamespace(OpenProcess=lambda *args: 123,
        CloseHandle=lambda handle: closed.append(handle), K32GetProcessMemoryInfo=memory,
        GetProcessHandleCount=handles, GetProcessTimes=times, GetExitCodeProcess=exit_code)
    if failure == "none":
        result = probe.resources(12)
        assert result == {**metrics(rss=101, private=91, handles=41), "cpu_s": 3.0}
    else:
        with pytest.raises(observer.ObservationError):
            probe.resources(12)
    assert closed == [123]


def test_listener_switch_does_not_mix_health_and_resources():
    owners = iter([12, 13])
    probe = SimpleNamespace(listener=lambda port: next(owners), resources=lambda pid: metrics())
    result = observer.collect(probe, 8000, lambda port: {"uptime_s": 10, "devices_online": 1})
    assert result == {"kind": "sample", "pid": 12, "error": "listener_changed"}
    probe.listener = lambda port: None
    assert observer.collect(probe, 8000, lambda port: pytest.fail("no listener must not issue HTTP"))["error"] == "no_listener"


@pytest.mark.parametrize("case", ["good", "wrong_service", "bad_json", "oversized", "bad_uptime", "bad_online", "http_error"])
def test_health_whitelist_and_error_output_never_copies_response_secrets(monkeypatch, case):
    body = {"service": observer.SERVICE, "status": "ok", "uptime_s": 10, "devices_online": 1, "token": "PRIVATE-TEST-TOKEN"}
    if case == "wrong_service": body["service"] = "other"
    if case == "bad_uptime": body["uptime_s"] = float("nan")
    if case == "bad_online": body["devices_online"] = True
    raw = json.dumps(body).encode()
    if case == "bad_json": raw = b"invalid PRIVATE-TEST-TOKEN"
    if case == "oversized": raw = b"x" * 2049
    response = io.BytesIO(raw)
    def open_url(url, timeout):
        assert url == "http://127.0.0.1:8000/health" and timeout == 2
        if case == "http_error":
            raise HTTPError(url, 503, "PRIVATE-TEST-TOKEN", {}, response)
        return response
    monkeypatch.setattr(observer.request, "build_opener", lambda *args: SimpleNamespace(open=open_url))
    if case == "good":
        result = observer.read_health(8000)
        assert result == {"uptime_s": 10, "devices_online": 1}
    else:
        with pytest.raises(observer.ObservationError) as raised:
            observer.read_health(8000)
        assert "PRIVATE-TEST-TOKEN" not in str(raised.value)
    assert response.closed


def test_scheduler_segments_pid_reuse_and_records_outages_without_fake_zero_metrics():
    stream, clock = io.StringIO(), Clock()
    samples = iter([row(rss=100), {"kind": "sample", "error": "no_listener"}, row("12:200", rss=50)])
    result = observer.observe(stream, 20, 10, lambda: next(samples), clock=clock, sleep=clock.sleep)
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    segments = [r for r in records if r["kind"] == "segment"]
    assert len(segments) == 2 and all(r["delta"]["rss_bytes"] == 0 for r in segments)
    assert result["process_changes"] == 1 and result["errors"] == 1
    assert result["missed_intervals"] == 0 and result["elapsed_s"] == 20
    bad = [r for r in records if r["kind"] == "sample" and "error" in r][0]
    assert "rss_bytes" not in bad


def test_resume_skips_slots_reports_missing_coverage_and_does_not_burst():
    stream, clock = io.StringIO(), Clock()
    calls = []
    def sample():
        calls.append(clock())
        if len(calls) == 1: clock.time += 35
        return row()
    result = observer.observe(stream, 50, 10, sample, clock=clock, sleep=clock.sleep)
    assert calls == [0, 40, 50]
    assert result["missed_intervals"] == 3


def test_interruption_flushes_summary_and_actual_same_process_deltas():
    stream, clock = io.StringIO(), Clock()
    calls = [row(rss=100), row(rss=110), KeyboardInterrupt()]
    def sample():
        value = calls.pop(0)
        if isinstance(value, BaseException): raise value
        return value
    result = observer.observe(stream, 30, 10, sample, clock=clock, sleep=clock.sleep)
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    segment = [r for r in records if r["kind"] == "segment"][0]
    assert segment["delta"]["rss_bytes"] == 10 and segment["peak"]["rss_bytes"] == 110
    assert result["reason"] == "interrupted" and records[-1] == result


def test_slow_final_probe_does_not_trigger_extra_requests_after_deadline():
    stream, clock = io.StringIO(), Clock()
    calls = []
    def sample():
        calls.append(clock())
        clock.time += 3
        return row()
    result = observer.observe(stream, 1, 10, sample, clock=clock, sleep=clock.sleep)
    assert calls == [0] and result["elapsed_s"] == 3
    assert result["verdict"] == "not_assessed"


def test_output_and_sample_budgets_are_bounded_and_existing_files_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(observer, "MAX_FILE_BYTES", 40)
    stream = io.StringIO()
    out = observer.JsonLines(stream)
    out.write({"kind": "test"})
    with pytest.raises(observer.ObservationError, match="output_limit_reached"):
        out.write({"padding": "x" * 40})
    assert len(stream.getvalue().encode()) <= 40
    path = tmp_path / "existing.jsonl"
    path.write_text("keep", encoding="ascii")
    monkeypatch.setattr(observer, "WindowsProbe", lambda: SimpleNamespace())
    assert observer.main(["--output", str(path)]) == 2
    assert path.read_text() == "keep"
    with pytest.raises(SystemExit):
        observer.parse_args(["--output", str(path), "--interval", "1"])
    with pytest.raises(SystemExit):
        observer.parse_args(["--output", str(path), "--duration", "nan"])
