"""Run production BOOT bindings and WiFi request lifecycle with virtual tasks."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures/provisioning"


def method(source, signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


class ProvisioningTests(unittest.TestCase):
    def run_case(self, name, production):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("native g++ required")
        source = (FIXTURE / (name + ".cc")).read_text(encoding="utf-8")
        source = source.replace("// PRODUCTION", production)
        with tempfile.TemporaryDirectory(prefix="deskpet-provisioning-") as directory:
            path, binary = Path(directory) / "check.cc", Path(directory) / "check.exe"
            path.write_text(source, encoding="utf-8")
            result = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                                     "-I", str(ROOT / "main/app"), str(path), "-o", str(binary)],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_actual_boot_callbacks_wake_busy_alarm_and_main_loop_recheck(self):
        source = (ROOT / "main/boards/waveshare/esp32-s3-touch-amoled-2.16/esp32-s3-touch-amoled-2.16.cc").read_text(encoding="utf-8")
        # The real button driver owns timing; assert the board actually sets 3s.
        self.assertIn("boot_button_(BOOT_BUTTON_GPIO, false, 3000)", source)
        button = (ROOT / "main/boards/common/button.cc").read_text(encoding="utf-8")
        self.assertIn(".long_press_time = long_press_time", button)
        self.assertIn("BUTTON_LONG_PRESS_START", button)
        self.run_case("buttons", "\n".join(method(source, signature) for signature in
                      ("bool CanEnterProvisioning()", "void InitializeButtons()")))

    def test_actual_request_duplicate_allocation_failure_and_retry(self):
        source = (ROOT / "main/boards/common/wifi_board.cc").read_text(encoding="utf-8")
        header = (ROOT / "main/boards/common/wifi_board.h").read_text(encoding="utf-8")
        self.assertIn("std::atomic<bool> config_request_pending_{false}", header)
        self.run_case("request", method(source, "bool WifiBoard::EnterWifiConfigMode()"))
