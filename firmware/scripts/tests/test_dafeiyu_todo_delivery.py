"""Run the actual fixed-size delivery policy, not a Python reimplementation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SOURCE = r'''
#include <cassert>
#include "todo_delivery.h"
#include "ctrl_ui_order.h"
using dafeiyu::TodoDelivery;
int main() {
    TodoDelivery state;
    using R = TodoDelivery::Receipt;
    assert(sizeof(state) <= 64);
    assert(!state.Ready(true, 1)); // Cold boot has no authority yet.
    assert(state.Snapshot(1, false, false) == R::None);
    state.Remember(0, false);
    assert(state.Ready(true, 1) && !state.Ready(false, 1) && !state.Ready(true, 2));
    state.Begin(7, true, 40, 1, 100);
    assert(!state.Ready(true, 1) && state.waiting());
    assert(!state.Expire(true, 1, 3099));
    assert(state.Snapshot(1, true, true) == R::Confirmed);
    state.Remember(0, true);
    state.Begin(7, false, 39, 1, 4000);
    assert(state.Expire(true, 1, 7000));
    assert(state.confirmed(0) && state.before_open() == 39);
    assert(!state.Expire(true, 1, 7100)); // No second completion/rollback.
    assert(state.Snapshot(1, true, false) == R::None); // Late truth applies without a false timely ACK.
    state.Begin(7, true, 40, 1, 8000);
    assert(state.Snapshot(1, false, false) == R::Different); // Deleted/outside window.
    state.Begin(7, true, 40, 1, 9000);
    assert(state.Snapshot(1, true, false) == R::Different); // Another authoritative value.
    state.Begin(7, true, 40, 1, 10000);
    assert(state.Expire(false, 1, 10001));
    assert(!state.Ready(true, 2)); // Reconnect needs its own snapshot.
    assert(state.Snapshot(2, true, false) == R::None);
    assert(state.Ready(true, 2));
    state.Begin(7, true, 40, 2, 11000);
    assert(state.Expire(true, 3, 11001));
    state.Snapshot(3, true, false);
    state.Begin(7, true, 40, 3, UINT32_MAX - 1000);
    assert(!state.Expire(true, 3, 1998));
    assert(state.Expire(true, 3, 1999)); // Timer wrap remains a 3s timeout.
    dafeiyu::CtrlUiOrder order;
    assert(sizeof(state) + sizeof(order) <= 64);
    auto first = order.Next(), second = order.Next();
    assert(first == 1 && second == 2);
    assert(order.Accept("ui.todo", second));
    assert(!order.Accept("ui.todo", first)); // Reverse async execution cannot regress state.
    assert(order.Accept("ui.weather", first)); // Topics are independent.
    assert(!order.Accept("ui.weather", first));
    assert(order.Accept("ui.calendar", UINT32_MAX));
    assert(order.Accept("ui.calendar", 0));
    assert(!order.Accept("ui.calendar", UINT32_MAX));
}
'''


class TodoDeliveryTests(unittest.TestCase):
    def test_single_pending_snapshot_timeout_disconnect_and_wrap(self):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("native g++ required")
        include = Path(__file__).resolve().parents[2] / "main/ui"
        with tempfile.TemporaryDirectory(prefix="deskpet-delivery-") as temp:
            source, binary = Path(temp) / "cases.cc", Path(temp) / "cases.exe"
            source.write_text(SOURCE, encoding="utf-8")
            result = subprocess.run(
                [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                 str(source), "-o", str(binary)], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
