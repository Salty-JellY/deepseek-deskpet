"""Compile the production control owner against a deterministic host platform.

Tests use real cJSON, a virtual clock and fake FreeRTOS/network boundaries;
they do not claim to measure ESP32 heap use, stack use or vendor TCP timing.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from native_backend import backend_inputs


class CtrlClientTests(unittest.TestCase):
    def test_owner_lifecycle_heartbeat_and_bounded_queue(self):
        self.run_case()

    def test_invalid_backend_never_allocates_a_socket(self):
        self.run_case(invalid=True)

    def run_case(self, *, invalid=False):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("native g++ is required for control lifecycle checks")
        root = Path(__file__).resolve().parents[2]
        fixture = Path(__file__).parent / "fixtures" / "ctrl_client"
        cjson = root / "managed_components" / "espressif__cjson" / "cJSON"
        with tempfile.TemporaryDirectory(prefix="deskpet-ctrl-") as temp:
            temp = Path(temp)
            for name in ("freertos/FreeRTOS.h", "freertos/queue.h", "freertos/task.h",
                         "esp_app_desc.h", "esp_heap_caps.h", "esp_log.h", "esp_timer.h",
                         "board.h", "network_interface.h", "system_info.h", "web_socket.h"):
                path = temp / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('#include "fake_platform.h"\n', encoding="utf-8")
            executable = temp / "ctrl_check.exe"
            backend = backend_inputs(temp)
            build = subprocess.run(
                [compiler, "-std=c++17", "-pthread", "-O1", "-Wall", "-Wextra", "-Werror",
                 "-I", str(temp), "-I", str(fixture), "-I", str(cjson),
                 "-I", str(root / "main" / "app"),
                 str(root / "main" / "app" / "ctrl_client.cc"),
                 *backend,
                 str(fixture / "lifecycle.cc"), str(cjson / "cJSON.c"),
                 "-o", str(executable)],
                capture_output=True, text=True, encoding="utf-8", timeout=90,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            command = [str(executable)] + (["invalid"] if invalid else [])
            run = subprocess.run(command, capture_output=True, text=True,
                                 encoding="utf-8", timeout=40)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("invalid backend rejected without socket allocation" if invalid else "control lifecycle checks passed", run.stdout)
            print(run.stdout)
