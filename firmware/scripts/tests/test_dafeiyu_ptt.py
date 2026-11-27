"""Native regression of actual PTT code with virtual hardware and network timing."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "ptt"


def method(source, name):
    start = source.index("void Application::" + name + "(")
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


class PttTests(unittest.TestCase):
    def compile_run(self, source, directory, includes=()):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("native g++ is required for PTT checks")
        directory = Path(directory)
        path, executable = directory / "check.cc", directory / "check.exe"
        path.write_text(source, encoding="utf-8")
        command = [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                   "-I", str(ROOT / "main" / "app"), "-I", str(FIXTURE)]
        for include in includes:
            command += ["-I", str(include)]
        command += [str(path), "-o", str(executable)]
        build = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        result = subprocess.run([str(executable)], capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_application_release_cancel_and_connection_boundaries(self):
        source = (ROOT / "main" / "application.cc").read_text(encoding="utf-8")
        run = source[source.index("void Application::Run()") :]
        self.assertLess(run.index("HandlePttEvent();"), run.index("if (bits & MAIN_EVENT_SCHEDULE)"))
        names = ("StartPttListening", "StopPttListening", "CancelPttListening", "HandlePttEvent",
                 "BeginPttRequest", "ContinuePttRequest", "FinishPttRequest", "StartListeningAudio",
                 "HandleStopListeningEvent", "SetListeningMode")
        program = '#include "application_stub.h"\n' + "\n".join(method(source, name) for name in names)
        program += (FIXTURE / "application_cases.cc").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="deskpet-ptt-app-") as directory:
            self.compile_run(program, directory)

    def test_gpio_debounce_hold_cancel_timeout_and_rearm(self):
        with tempfile.TemporaryDirectory(prefix="deskpet-ptt-key-") as directory:
            directory = Path(directory)
            for name in ("esp_timer.h", "esp_log.h", "driver/gpio.h", "application.h", "device_state.h"):
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('#include "controller_platform.h"\n', encoding="utf-8")
            source = (ROOT / "main" / "app" / "ptt_controller.cc").as_posix()
            program = f'#include "{source}"\n'
            program += (FIXTURE / "controller_cases.cc").read_text(encoding="utf-8")
            self.compile_run(program, directory, includes=(directory,))
