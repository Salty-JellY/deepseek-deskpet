"""Exercise the production binary codec and two actual files, without device/business data."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[2]
SOURCE = r'''
#include <cassert>
#include <iostream>
#include <memory>
#include <string>
#include "offline_cache.h"
#include "todo_delivery.h"
#undef assert
#define assert(expr) do { if (!(expr)) { std::cerr << "line " << __LINE__ << ": " << #expr << '\n'; return 1; } } while (false)
struct Todo { int id; char title[48]; char due[24]; int order; bool done; bool today; };
static constexpr const char* device = "44:bd:8d:79:b2:08";
static constexpr const char* url = "http://192.168.6.191:8000/xiaozhi/ota/";
int main(int argc, char** argv) {
    assert(argc == 3);
    auto cache = std::make_unique<dafeiyu::OfflineCache>();
    Todo items[24]{};
    for (int i = 0; i < 24; ++i) {
        items[i].id = i + 1;
        std::snprintf(items[i].title, 48, "item-%d", i);
        std::snprintf(items[i].due, 24, "11-26 08:00");
    }
    int count = -1, total = -1, open = -1;
    std::string mode = argv[1];
    if (mode == "seed") {
        assert(!cache->Init(argv[2], device, url));
        cache->CaptureTodo(items, 24, 25, 25, 100);
        dafeiyu::WeatherViewData weather;
        std::snprintf(weather.temperature, 16, "26");
        std::snprintf(weather.updated, 112, "11-26 08:00 / original-source");
        std::snprintf(weather.fetched_at, 40, "2026-11-26T08:00:00+08:00");
        weather.stale = false;
        cache->CaptureWeather(weather, 100);
        cache->CaptureCalendar({2026, 11}, (1u << 25), 100);
        assert(cache->Flush(10099) == 0);
        assert(cache->Flush(10100) == 1);
        assert(cache->Flush(20100) == 0);
        cache->CaptureTodo(items, 24, 25, 25, 20100);
        assert(cache->Flush(30100) == 0); // identical content does not wear the card
        items[0].done = true;
        cache->CaptureTodo(items, 24, 25, 24, 30100);
        assert(cache->Flush(40100) == 1);
        return 0;
    }
    if (mode == "before") cache->CaptureTodo(items, 0, 0, 0, 1);
    const bool loaded = cache->Init(argv[2], device,
        mode == "identity" ? "https://other.example/xiaozhi/ota/" : url);
    if (mode == "none" || mode == "identity") {
        assert(!loaded);
        assert(!cache->RestoreTodo(items, count, total, open));
        return 0;
    }
    if (mode == "fail") {
        assert(!loaded);
        cache->CaptureTodo(items, 24, 25, 25, 100);
        assert(cache->Flush(10100) == -1);
        assert(cache->Flush(70099) == 0);
        assert(cache->Flush(70100) == -1);
        return 0;
    }
    assert(loaded);
    if (mode == "before" || mode == "after") {
        if (mode == "after") cache->CaptureTodo(items, 0, 0, 0, 1);
        assert(!cache->RestoreTodo(items, count, total, open));
        assert(cache->Flush(10001) == 1); // live empty replaces old cache, other topics survive
    } else {
        assert(cache->RestoreTodo(items, count, total, open));
        assert(count == 24 && total == 25 && open == (mode == "old" ? 25 : 24));
        assert(items[0].done == (mode != "old") && items[23].id == 24);
        dafeiyu::TodoDelivery delivery;
        for (int i = 0; i < count; ++i) delivery.Remember(i, items[i].done);
        assert(!delivery.Ready(true, 9)); // restored values are never a connection receipt
        delivery.Snapshot(9, false, false);
        assert(delivery.Ready(true, 9));
    }
    dafeiyu::WeatherViewData weather;
    assert(cache->RestoreWeather(weather));
    assert(std::string(weather.updated) == "11-26 08:00 / original-source");
    assert(!weather.stale && std::string(weather.temperature) == "26");
    assert(std::string(weather.fetched_at) == "2026-11-26T08:00:00+08:00");
    dafeiyu::CalendarMonth month;
    uint32_t days = 0;
    assert(cache->RestoreCalendar(month, days));
    assert(month.year == 2026 && month.month == 11 && days == (1u << 25));
    std::cout << "cache checks passed; resident=" << sizeof(*cache) << '\n';
}
'''


class OfflineCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("g++")
        if not compiler:
            raise unittest.SkipTest("native g++ required")
        cls.build = tempfile.TemporaryDirectory(prefix="deskpet-cache-build-")
        cls.addClassCleanup(cls.build.cleanup)
        directory = Path(cls.build.name)
        source = directory / "cache.cc"
        source.write_text(SOURCE, encoding="utf-8")
        cls.executable = directory / "cache.exe"
        result = subprocess.run(
            [compiler, "-std=c++17", "-O1", "-pthread", "-Wall", "-Wextra", "-Werror",
             "-I", str(ROOT / "main/app"), "-I", str(ROOT / "main/ui"),
             "-I", str(ROOT / "managed_components/espressif__cjson/cJSON"),
             str(source), "-o", str(cls.executable)],
            capture_output=True, text=True, encoding="utf-8", timeout=60)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dfyc-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def run_case(self, mode, directory=None):
        result = subprocess.run([str(self.executable), mode, os.path.relpath(directory or self.directory)],
                                capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def seed(self):
        for slot in self.directory.glob("dfy-cache-*.bin"):
            slot.unlink()
        self.run_case("seed")
        slots = sorted(self.directory.glob("dfy-cache-*.bin"))
        self.assertEqual(len(slots), 2)
        self.assertEqual([p.stat().st_size for p in slots], [2986, 2986])
        return slots

    def test_roundtrip_capacity_identity_and_debounce(self):
        self.seed()
        self.run_case("load")
        self.run_case("identity")

    def test_torn_newest_slot_falls_back_and_both_bad_wait(self):
        slots = self.seed()
        slots[1].write_bytes(slots[1].read_bytes()[:100])
        self.run_case("old")
        slots[0].write_bytes(b"broken")
        self.run_case("none")

    def test_crc_and_valid_crc_semantic_validation(self):
        slots = self.seed()
        slots[1].write_bytes(slots[1].read_bytes() + b"oversize")
        original = slots[0].read_bytes()
        for offset, value in [(296, 25), (296 + 9 + 76, 2), (296 + 9 + 52, ord('9')),
                              (2978, 0), (2153, 0xff)]:
            data = bytearray(original)
            data[offset] = value
            data[12:16] = bytes(4)
            struct.pack_into("<I", data, 12, zlib.crc32(data))
            slots[0].write_bytes(data)
            self.run_case("none")
        data = bytearray(original)
        data[400] ^= 1
        slots[0].write_bytes(data)
        self.run_case("none")

    def test_live_empty_before_or_after_loading_does_not_restore_old_todos(self):
        for mode in ("before", "after"):
            self.seed()
            self.run_case(mode)
            # Newest slot now contains confirmed empty data rather than resurrecting old items.
            latest = max(self.directory.glob("dfy-cache-*.bin"),
                         key=lambda p: struct.unpack_from("<I", p.read_bytes(), 8)[0])
            self.assertEqual(latest.read_bytes()[296], 0)

    def test_unwritable_path_retries_at_most_once_per_minute(self):
        self.run_case("fail", self.directory / "missing")
