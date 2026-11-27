"""Small host checks for actual SD theme loading/NVS failure and weather rendering."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = r'''
#include <cassert>
#include <iostream>
#include "theme_palette.h"
#include "weather_view_data.h"
int main(int argc, char** argv) {
    assert(argc >= 3);
    saved = argv[2];
    if (std::string(argv[1]) == "weather") {
        cJSON* json = cJSON_Parse(argv[2]);
        const auto value = dafeiyu::WeatherViewData::Parse(json);
        cJSON_Delete(json);
        std::cout << value.temperature << '\n' << value.description << '\n'
                  << value.summary << '\n';
        for (const auto& line : value.details) std::cout << line << '\n';
        for (int i = 0; i < 3; ++i)
            std::cout << value.day_names[i] << '|' << value.day_values[i] << '\n';
        std::cout << value.updated << '\n' << value.stale << '\n';
        return 0;
    }
    auto& themes = dafeiyu::UiTheme::Get();
    themes.Init();
    if (std::string(argv[1]) == "builtin") {
        assert(themes.selected() == std::atoi(argv[3]));
        assert(themes.Select(1));
        assert(themes.palette(1).colors[0] == 0);
        commit_error = true;
        assert(!themes.Select(2));
        assert(themes.selected() == 1 && saved == "pure_black");
        assert(!themes.Select(99));
        assert(!dafeiyu::UiTheme::ValidId("../warm"));
        assert(!dafeiyu::UiTheme::ValidId("WARM"));
        return 0;
    }
    themes.LoadSd(argv[1]);
    std::cout << themes.count() << '\n' << themes.palette(themes.selected()).id << '\n';
    for (int i = 0; i < themes.count(); ++i) {
        const auto& p = themes.palette(i);
        std::cout << p.id << '|' << p.colors[0] << '|' << p.colors[6] << '|'
                  << p.repaired << '\n';
    }
}
'''


class ThemeWeatherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("g++")
        if not compiler:
            raise unittest.SkipTest("native g++ required")
        cls.temp = tempfile.TemporaryDirectory(prefix="deskpet-theme-")
        cls.addClassCleanup(cls.temp.cleanup)
        directory = Path(cls.temp.name)
        (directory / "lvgl.h").write_text('''#pragma once
#include <cstdint>
using lv_opa_t = uint8_t;
struct lv_style_t { uint32_t value = 0; };
struct lv_obj_t {};
inline void lv_style_init(lv_style_t*) {}
inline uint32_t lv_color_hex(uint32_t v) { return v; }
inline void lv_style_set_bg_color(lv_style_t* s, uint32_t v) { s->value = v; }
inline void lv_style_set_border_color(lv_style_t* s, uint32_t v) { s->value = v; }
inline void lv_style_set_text_color(lv_style_t* s, uint32_t v) { s->value = v; }
inline void lv_style_set_opa(lv_style_t*, lv_opa_t) {}
inline void lv_obj_report_style_change(lv_style_t*) {}
inline void lv_obj_remove_style(lv_obj_t*, lv_style_t*, int) {}
inline void lv_obj_add_style(lv_obj_t*, lv_style_t*, int) {}
''', encoding="utf-8")
        (directory / "nvs.h").write_text('''#pragma once
#include <string>
#include <cstring>
using nvs_handle_t = int;
using esp_err_t = int;
constexpr int ESP_OK=0, NVS_READONLY=0, NVS_READWRITE=1;
inline std::string saved, staged;
inline bool commit_error = false;
inline int nvs_open(const char*, int, int* h) { *h=1; return 0; }
inline void nvs_close(int) {}
inline int nvs_get_str(int, const char*, char* v, size_t* size) {
    if (saved.empty() || saved.size() + 1 > *size) return 1;
    std::strcpy(v, saved.c_str()); return 0;
}
inline int nvs_set_str(int, const char*, const char* v) { staged=v; return 0; }
inline int nvs_commit(int) { if (commit_error) return 1; saved=staged; return 0; }
''', encoding="utf-8")
        source = directory / "cases.cc"
        source.write_text(SOURCE, encoding="utf-8")
        cls.binary = directory / "cases.exe"
        cjson = ROOT / "managed_components/espressif__cjson/cJSON"
        result = subprocess.run(
            [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-DCJSON_HIDE_SYMBOLS",
             "-I", str(directory), "-I", str(ROOT / "main/ui"), "-I", str(cjson),
             str(source), str(cjson / "cJSON.c"), "-o", str(cls.binary)],
            capture_output=True, text=True, encoding="utf-8", timeout=90)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    def run_case(self, *args):
        result = subprocess.run([str(self.binary), *map(str, args)], capture_output=True,
                                text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.splitlines()

    def theme(self, directory, theme_id, **fields):
        path = directory / theme_id
        path.mkdir()
        data = {"id": theme_id, "name": theme_id, "version": 1, "colors": {}, **fields}
        (path / "theme.json").write_text(json.dumps(data), encoding="utf-8")
        return path / "theme.json"

    def test_builtin_restart_and_commit_failure(self):
        for name, selected in (("", 0), ("deepsea", 0), ("pure_black", 1), ("warm", 2)):
            self.run_case("builtin", name, selected)

    def test_sd_restore_partial_palette_and_missing_theme(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self.theme(directory, "custom", colors={"primary": "#FFAA33"})
            result = self.run_case(directory, "custom")
            self.assertEqual(result[:2], ["4", "custom"])
            self.assertEqual(result[-1], "custom|461069|16054266|1")
            self.assertEqual(self.run_case(directory, "missing")[:2], ["4", "deepsea"])

    def test_sd_corrupt_files_rejected_and_palette_contrast_repaired(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self.theme(directory, "contrast", colors={"bg": "#FFFFFF", "text": "#FFFFFF"})
            bad = self.theme(directory, "wrong", id="different")
            self.theme(directory, "future", version=2)
            self.theme(directory, "huge").write_text(" " * 4097, encoding="utf-8")
            self.theme(directory, "deep").write_text('{"a":' * 6 + "0" + "}" * 6)
            self.theme(directory, "binary").write_bytes(bad.read_bytes() + b"\0junk")
            result = self.run_case(directory, "contrast")
            self.assertEqual(result[:2], ["4", "contrast"])
            self.assertEqual(result[-1], "contrast|461069|16054266|1")

    def test_sd_theme_count_is_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for i in range(12):
                self.theme(directory, f"t{i:02d}")
            self.assertEqual(self.run_case(directory, "deepsea")[0], "11")

    def test_weather_uses_actual_fields_and_dates(self):
        data = {"stale": False, "fetched_at": "2026-11-26T12:30:00+08:00",
                "now": {"temp": 19, "feels": 18, "text": "晴", "wind": 13,
                        "wind_dir": 315, "humidity": 47},
                "today": {"high": 23, "low": 12, "rain": 8,
                          "sunrise": "2026-11-26T06:55", "sunset": "2026-11-26T17:22"},
                "days": [{"date": "2026-11-26", "high": 23, "low": 12}]}
        result = self.run_case("weather", json.dumps(data))
        self.assertEqual(result[:2], ["19", "晴 体感18°"])
        self.assertEqual(result[3:8], ["23° / 12°", "8%", "西北 13km/h", "47%", "06:55 / 17:22"])
        self.assertEqual(result[8:11], ["11-26|23/12", "--|--", "--|--"])
        self.assertEqual(result[-1], "0")
        empty = self.run_case("weather", "null")
        self.assertEqual(empty[3:8], ["--"] * 5)
        self.assertEqual(empty[-1], "1")
        invalid = self.run_case("weather", '{"now":{"humidity":101,"wind":1e999},"today":{"rain":null}}')
        self.assertEqual(invalid[3:8], ["--"] * 5)


if __name__ == "__main__":
    unittest.main()
