"""Compile the actual display-only policy with a fake panel and virtual clocks."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class NightDisplayTests(unittest.TestCase):
    def run_case(self, body):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("native g++ required")
        with tempfile.TemporaryDirectory(prefix="deskpet-night-") as directory:
            source = Path(directory) / "check.cc"
            binary = Path(directory) / "check.exe"
            source.write_text('''#include "night_display.h"
#include <cassert>
#include <cstdio>
using namespace dafeiyu;
struct Panel {
    int calls = 0;
    bool fail = false;
    bool off = false;
    static bool Apply(void* context, bool off) {
        auto& panel = *static_cast<Panel*>(context);
        ++panel.calls;
        if (panel.fail) return false;
        panel.off = off;
        return true;
    }
};
int main() {
''' + body + '\n}\n', encoding="utf-8")
            result = subprocess.run(
                [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I",
                 str(ROOT / "main/app"), str(source), "-o", str(binary)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_clock_boundaries_invalid_clock_and_busy_audio(self):
        self.run_case('''
NightPolicy p;
assert(!p.Update(22*60+29, false, false, 0));
assert(p.Update(22*60+30, false, false, 100));
assert(p.Update(0, false, false, 200));
assert(p.Update(6*60+59, false, false, 300));
assert(!p.Update(7*60, false, false, 400));
assert(!p.Update(-1, false, false, 500));
assert(!p.Update(1440, false, false, 600));
assert(!p.Update(23*60, true, false, 1000));
assert(!p.Update(23*60, true, false, 1000000));
assert(!p.Update(23*60, false, false, 1029999));
assert(p.Update(23*60, false, false, 1030000));
assert(!p.Update(-1, false, false, 1030001));
assert(p.Update(23*60, false, false, 1030002));
''')

    def test_monotonic_lease_touch_gesture_and_long_boot_hold(self):
        self.run_case('''
Panel panel;
NightDisplay n;
n.Configure(Panel::Apply, &panel);
using C = NightDisplay::Change;
assert(n.Tick(23*60, false, 0) == C::kBlanked);
assert(n.Touch(true));
assert(n.Tick(23*60, false, 1) == C::kAwake);
assert(n.Touch(true));  // Wake gesture remains consumed after actual wake.
assert(n.Touch(false));
assert(!n.Touch(true)); // Next fresh touch is a normal UI gesture.
assert(!n.Touch(false));
assert(n.Tick(0, false, 100) == C::kNone);
assert(n.Tick(22*60+40, false, 30099) == C::kNone); // Wall clock jump.
assert(n.Tick(22*60+40, false, 30100) == C::kBlanked);
assert(n.Input());
n.BootHeld(true);
assert(n.Tick(23*60, false, 31000) == C::kAwake);
assert(n.Tick(23*60, false, 1000000) == C::kNone);
n.BootHeld(false);
assert(n.Tick(23*60, false, 1000001) == C::kNone);
assert(n.Tick(23*60, false, 1030000) == C::kNone);
assert(n.Tick(23*60, false, 1030001) == C::kBlanked);
assert(n.Tick(7*60, false, 1030100) == C::kNone && n.blanked());
assert(n.Input());
assert(n.Tick(7*60, false, 1030101) == C::kAwake);
assert(n.Tick(7*60, false, 2000000) == C::kNone && !n.blanked());
assert(!n.Input());
''')

    def test_hardware_failure_retry_and_busy_wake(self):
        self.run_case('''
Panel panel;
NightDisplay n;
using C = NightDisplay::Change;
assert(n.Tick(23*60, false, 0) == C::kNone); // Optional adapter.
n.Configure(Panel::Apply, &panel);
panel.fail = true;
assert(n.Tick(23*60, false, 0) == C::kFailed);
assert(!n.blanked() && !panel.off);
assert(n.Tick(23*60, false, 999) == C::kNone && panel.calls == 1);
assert(n.Tick(23*60, false, 1000) == C::kNone && panel.calls == 2);
panel.fail = false;
assert(n.Tick(23*60, false, 2000) == C::kBlanked && panel.calls == 3);
assert(n.Tick(23*60, false, 3000) == C::kNone && panel.calls == 3);
panel.fail = true;
assert(n.Tick(23*60, true, 4000) == C::kFailed && n.blanked());
assert(n.Tick(23*60, true, 4999) == C::kNone && panel.calls == 4);
panel.fail = false;
assert(n.Tick(23*60, true, 5000) == C::kAwake && !panel.off);
assert(n.Tick(23*60, false, 34999) == C::kNone);
assert(n.Tick(23*60, false, 35000) == C::kBlanked);
''')

    def test_brightness_mask_preserves_latest_user_value(self):
        self.run_case('''
NightBrightness b;
assert(b.Update(75) == 75);
assert(b.Blank(true) == 0);
assert(b.Update(76) == 0);
assert(b.Update(40) == 0);
assert(b.Blank(false) == 40);
assert(b.Update(0) == 0);
assert(b.Blank(true) == 0);
assert(b.Blank(false) == 0);
std::printf("host state sizes: NightDisplay=%zu NightBrightness=%zu\\n",
            sizeof(NightDisplay), sizeof(NightBrightness));
''')


if __name__ == "__main__":
    unittest.main()
