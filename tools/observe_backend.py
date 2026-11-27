"""Read-only Windows backend observation. No app imports, DB, serial or model calls."""
from __future__ import annotations

import argparse
import ctypes as C
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import socket
import struct
import sys
import time
from urllib import error, request

MAX_SAMPLES = 5000
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_SECONDS = 72 * 3600
SERVICE = "dafeiyu-deskpet-backend"
TZ = timezone(timedelta(hours=8))
METRICS = ("rss_bytes", "private_bytes", "handles")
DWORD, BOOL, HANDLE = C.c_uint32, C.c_int, C.c_void_p


class ObservationError(Exception):
    """Only fixed, non-sensitive error codes belong in observation output."""


class FileTime(C.Structure):
    _fields_ = [("low", DWORD), ("high", DWORD)]

    def ticks(self):
        return (self.high << 32) | self.low


class MemoryCounters(C.Structure):
    _fields_ = [("cb", DWORD), ("faults", DWORD)] + [
        (name, C.c_size_t) for name in (
            "peak_ws", "working_set", "peak_paged", "paged", "peak_nonpaged", "nonpaged",
            "pagefile", "peak_pagefile", "private",
        )
    ]


def listener_from_table(data: bytes, port: int) -> int | None:
    if len(data) < 4:
        raise ObservationError("invalid_tcp_table")
    count = struct.unpack_from("<I", data)[0]
    if 4 + count * 24 > len(data):
        raise ObservationError("invalid_tcp_table")
    localhost = int.from_bytes(socket.inet_aton("127.0.0.1"), "little")
    pids = set()
    for offset in range(4, 4 + count * 24, 24):
        state, address, local_port, _, _, pid = struct.unpack_from("<6I", data, offset)
        if state == 2 and address in (0, localhost) and socket.ntohs(local_port & 0xffff) == port:
            pids.add(pid)
    if len(pids) > 1:
        raise ObservationError("ambiguous_listener")
    return next(iter(pids), None)


class WindowsProbe:
    def __init__(self):
        if os.name != "nt":
            raise ObservationError("windows_required")
        self.kernel = C.WinDLL("kernel32", use_last_error=True)
        self.ip = C.WinDLL("iphlpapi", use_last_error=True)
        signatures = (
            (self.kernel.OpenProcess, [DWORD, BOOL, DWORD], HANDLE),
            (self.kernel.CloseHandle, [HANDLE], BOOL),
            (self.kernel.K32GetProcessMemoryInfo, [HANDLE, C.POINTER(MemoryCounters), DWORD], BOOL),
            (self.kernel.GetProcessHandleCount, [HANDLE, C.POINTER(DWORD)], BOOL),
            (self.kernel.GetProcessTimes, [HANDLE] + [C.POINTER(FileTime)] * 4, BOOL),
            (self.kernel.GetExitCodeProcess, [HANDLE, C.POINTER(DWORD)], BOOL),
            (self.ip.GetExtendedTcpTable, [C.c_void_p, C.POINTER(DWORD), BOOL, DWORD, C.c_int, DWORD], DWORD),
        )
        for function, args, result in signatures:
            function.argtypes, function.restype = args, result

    def listener(self, port):
        size = DWORD(0)
        result = self.ip.GetExtendedTcpTable(None, C.byref(size), False, socket.AF_INET, 3, 0)
        for _ in range(3):
            if result != 122 or not 4 <= size.value <= 2 * 1024 * 1024:
                raise ObservationError("tcp_query_failed")
            buffer = C.create_string_buffer(size.value)
            result = self.ip.GetExtendedTcpTable(buffer, C.byref(size), False, socket.AF_INET, 3, 0)
            if result == 0:
                return listener_from_table(buffer.raw[:size.value], port)
        raise ObservationError("tcp_table_changed")

    def resources(self, pid):
        handle = self.kernel.OpenProcess(0x0400 | 0x0010, False, pid)  # query + VM read only
        if not handle:
            raise ObservationError("process_open_failed")
        try:
            memory = MemoryCounters()
            memory.cb = C.sizeof(memory)
            handles, exit_code = DWORD(), DWORD()
            created, exited, kernel, user = (FileTime() for _ in range(4))
            if not (
                self.kernel.K32GetProcessMemoryInfo(handle, C.byref(memory), C.sizeof(memory))
                and self.kernel.GetProcessHandleCount(handle, C.byref(handles))
                and self.kernel.GetProcessTimes(handle, C.byref(created), C.byref(exited), C.byref(kernel), C.byref(user))
                and self.kernel.GetExitCodeProcess(handle, C.byref(exit_code))
            ):
                raise ObservationError("process_query_failed")
            if exit_code.value != 259:
                raise ObservationError("process_exited")
            return {
                "generation": f"{pid}:{created.ticks()}", "rss_bytes": memory.working_set,
                "private_bytes": memory.private, "handles": handles.value,
                "cpu_s": round((kernel.ticks() + user.ticks()) / 10_000_000, 6),
            }
        finally:
            self.kernel.CloseHandle(handle)


def read_health(port):
    # Ignore system proxy settings: requests must stay on this machine.
    opener = request.build_opener(request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as response:
            raw = response.read(2049)
    except error.HTTPError as exc:
        try:
            raise ObservationError(f"health_http_{exc.code}") from None
        finally:
            exc.close()
    except (error.URLError, TimeoutError, OSError):
        raise ObservationError("health_unreachable") from None
    if len(raw) > 2048:
        raise ObservationError("health_oversized")
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ObservationError("health_invalid_json") from None
    if not isinstance(body, dict) or body.get("service") != SERVICE or body.get("status") != "ok":
        raise ObservationError("health_wrong_service")
    uptime, online = body.get("uptime_s"), body.get("devices_online")
    if type(uptime) not in (int, float) or not math.isfinite(uptime) or uptime < 0 or type(online) is not int or online < 0:
        raise ObservationError("health_invalid_fields")
    return {"uptime_s": uptime, "devices_online": online}


def collect(probe, port, health=read_health):
    result = {"kind": "sample"}
    try:
        pid = probe.listener(port)
        if not pid:
            raise ObservationError("no_listener")
        result["pid"] = pid
        status = health(port)
        resources = probe.resources(pid)
        if probe.listener(port) != pid:
            raise ObservationError("listener_changed")
        result.update(resources)
        result.update(status)
        result["health"] = "ok"
    except ObservationError as exc:
        result["error"] = str(exc)
    except OSError:
        result["error"] = "os_query_failed"
    return result


class JsonLines:
    def __init__(self, stream):
        self.stream, self.size = stream, 0

    def write(self, record):
        line = json.dumps(record, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n"
        # ASCII output and newline='' make this an exact byte budget on Windows.
        if self.size + len(line) > MAX_FILE_BYTES:
            raise ObservationError("output_limit_reached")
        self.stream.write(line)
        self.stream.flush()
        self.size += len(line)


class Segment:
    def __init__(self, sample):
        self.generation, self.count = sample["generation"], 0
        self.first = {key: sample[key] for key in METRICS}
        self.last, self.peak = self.first.copy(), self.first.copy()

    def add(self, sample):
        self.count += 1
        for key in METRICS:
            self.last[key] = sample[key]
            self.peak[key] = max(self.peak[key], sample[key])

    def result(self):
        return {"kind": "segment", "generation": self.generation, "samples": self.count,
                "first": self.first, "last": self.last, "peak": self.peak,
                "delta": {key: self.last[key] - self.first[key] for key in METRICS}}


def observe(stream, duration, interval, sample, *, clock=time.monotonic, sleep=time.sleep):
    out = JsonLines(stream)
    started, cpu_started = clock(), time.process_time()
    deadline, target = started + duration, started
    segment = None
    counts = {"samples": 0, "errors": 0, "offline_samples": 0, "process_changes": 0, "missed_intervals": 0}
    last_slot = -1
    reason = "completed"
    out.write({"kind": "meta", "scope": "windows_backend_process", "interval_s": interval,
               "duration_s": duration, "max_samples": MAX_SAMPLES, "max_file_bytes": MAX_FILE_BYTES})
    try:
        while True:
            while clock() < target:
                sleep(min(30, target - clock()))
            now = clock()
            slot = int((now - started) / interval)
            counts["missed_intervals"] += max(0, slot - last_slot - 1)
            last_slot = slot
            record = sample()
            record.update(at=datetime.now(TZ).isoformat(timespec="milliseconds"), elapsed_s=round(now - started, 3))
            out.write(record)
            counts["samples"] += 1
            if "error" in record:
                counts["errors"] += 1
            else:
                counts["offline_samples"] += int(record["devices_online"] == 0)
                if segment and segment.generation != record["generation"]:
                    out.write(segment.result())
                    counts["process_changes"] += 1
                    segment = None
                if segment is None:
                    segment = Segment(record)
                segment.add(record)
            if clock() >= deadline:
                break
            if counts["samples"] >= MAX_SAMPLES:
                reason = "sample_limit"
                break
            # Skip missed slots instead of producing a burst after sleep or timeout.
            next_slot = math.floor((clock() - started) / interval) + 1
            target = min(deadline, started + next_slot * interval)
    except KeyboardInterrupt:
        reason = "interrupted"
    if segment:
        out.write(segment.result())
    summary = {"kind": "summary", "verdict": "not_assessed", "reason": reason, **counts,
               "elapsed_s": round(clock() - started, 3),
               "observer_cpu_s": round(time.process_time() - cpu_started, 6)}
    out.write(summary)
    return summary


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--duration", type=float, default=MAX_SECONDS, help="seconds; default 72 hours")
    parser.add_argument("--interval", type=float, default=600, help="seconds; default 10 minutes")
    parser.add_argument("--output", type=Path, required=True, help="new JSONL file; existing files are never overwritten")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1..65535")
    if not math.isfinite(args.duration) or not 1 <= args.duration <= MAX_SECONDS:
        parser.error("duration must be 1..259200 seconds")
    if not math.isfinite(args.interval) or args.interval < 1:
        parser.error("interval must be finite and at least 1 second")
    if math.ceil(args.duration / args.interval) + 1 > MAX_SAMPLES:
        parser.error("sample budget exceeded; increase interval")
    return args


def main(argv=None):
    args = parse_args(argv)
    try:
        probe = WindowsProbe()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="ascii", newline="") as stream:
            result = observe(stream, args.duration, args.interval, lambda: collect(probe, args.port))
    except (OSError, ObservationError) as exc:
        # Never print native exceptions or HTTP bodies: output is metrics only.
        print(f"Observation stopped: {type(exc).__name__}; output is not a completed run", file=sys.stderr)
        return 2
    print(json.dumps(result, separators=(",", ":")))
    if result["reason"] == "interrupted":
        return 130
    return int(result["reason"] != "completed" or result["errors"] > 0 or result["missed_intervals"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
