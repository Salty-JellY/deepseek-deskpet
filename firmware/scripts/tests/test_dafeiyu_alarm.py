"""Native production alarm owner + production focus methods, with virtual hardware."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures/alarm"

def method(source, signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]

class AlarmTests(unittest.TestCase):
    def test_owner_nvs_validation_reboot_busy_audio_and_batch_stop(self):
        self.run_case()

    def test_startup_internal_tcb_allocation_and_safe_failure(self):
        self.run_case(startup=True)

    def test_actual_ota_clock_night_boundaries_and_alarm_dates(self):
        self.run_case(clock=True)

    def run_case(self, *, startup=False, clock=False):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("g++ required")
        with tempfile.TemporaryDirectory(prefix="deskpet-alarm-native-") as directory:
            directory = Path(directory)
            for name in ("esp_log.h", "esp_timer.h", "nvs.h", "freertos/FreeRTOS.h", "freertos/task.h", "application.h", "assets.h", "audio_codec.h", "board.h", "ctrl_client.h"):
                p = directory / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "platform.h"\n', encoding="utf-8")
            # Upstream OTA adds timezone_offset before settimeofday. The device's
            # raw system clock therefore runs eight hours ahead of true UTC.
            source = (ROOT / "main/app/alarm_controller.cc").read_text(encoding="utf-8").replace("time(nullptr)", "(host_utc + 28800)")
            application = (ROOT / "main/application.cc").read_text(encoding="utf-8")
            focus = "\n".join(method(application, name) for name in (
                "bool Application::TryBeginLocalAlarm", "void Application::EndLocalAlarm", "bool Application::QueueLocalAlarm"))
            cases = (FIXTURE / ("clock_cases.cc" if clock else "cases.cc")).read_text(encoding="utf-8")
            if clock:
                ui = (ROOT / "main/ui/dafeiyu_ui.cc").read_text(encoding="utf-8")
                night = method(ui, "void DafeiyuUi::UpdateNightDisplay").replace("time(nullptr)", "(host_utc + 28800)")
                cases = cases.replace("// PRODUCTION_NIGHT_UPDATE", night)
            program = '#include "platform.h"\n#define private public\n#include "alarm_controller.h"\n#undef private\n' + source + '\n' + focus + '\n' + cases
            check, binary = directory / "check.cc", directory / "check.exe"
            check.write_text(program, encoding="utf-8")
            cjson = ROOT / "managed_components/espressif__cjson/cJSON"
            result = subprocess.run([compiler, "-std=c++17", "-pthread", "-Wall", "-Wextra", "-Werror", "-Wno-unused-variable", "-I", str(directory), "-I", str(FIXTURE), "-I", str(ROOT / "main/app"), "-I", str(cjson), str(check), str(cjson / "cJSON.c"), "-o", str(binary)], capture_output=True, text=True, encoding="utf-8", timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            command = [str(binary), str(ROOT / "main/assets/extra/alarm_tone.bin")]
            if startup:
                command.append("startup")
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            expected = "alarm clock integration checks passed" if clock else "alarm startup internal allocation checks passed" if startup else "alarm owner checks passed"
            self.assertIn(expected, result.stdout)
            print(result.stdout)
