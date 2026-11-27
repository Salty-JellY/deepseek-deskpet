"""Reproduce release-during-connect using the current Application method bodies.

Read-only firmware audit: compile extracted production methods against minimal
state/network stubs in a temporary directory. No ESP32, backend, or API calls.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "firmware" / "main" / "application.cc"


def method(source, name):
    start = source.index("void Application::" + name + "(")
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


STUBS = r'''
#include <cassert>
#include <cstdio>
#include <functional>
#include <utility>
#include <vector>
enum DeviceState { kDeviceStateIdle, kDeviceStateNotifying, kDeviceStateActivating,
                  kDeviceStateWifiConfiguring, kDeviceStateAudioTesting,
                  kDeviceStateSpeaking, kDeviceStateConnecting, kDeviceStateListening };
enum ListeningMode { kListeningModeManualStop };
enum AbortReason { kAbortReasonNone };
enum class PowerSaveLevel { PERFORMANCE };
struct Board {
    static Board& GetInstance() { static Board board; return board; }
    void SetPowerSaveLevel(PowerSaveLevel) {}
};
struct Protocol {
    bool opened = false;
    int stops = 0;
    bool IsAudioChannelOpened() const { return opened; }
    bool OpenAudioChannel() { opened = true; return true; }
    void SendStopListening() { ++stops; }
};
struct AudioService { void EnableAudioTesting(bool) {} };
#define ESP_LOGE(...) ((void)0)
class Application {
public:
    DeviceState state = kDeviceStateIdle;
    Protocol protocol;
    Protocol* protocol_ = &protocol;
    ListeningMode listening_mode_ = kListeningModeManualStop;
    AudioService audio_service_;
    std::vector<std::function<void()>> scheduled;
    DeviceState GetDeviceState() const { return state; }
    void SetDeviceState(DeviceState next) { state = next; }
    void StopNotification() { state = kDeviceStateIdle; }
    void AbortSpeaking(AbortReason) {}
    void Schedule(std::function<void()> callback) { scheduled.push_back(std::move(callback)); }
    void HandleStartListeningEvent();
    void HandleStopListeningEvent();
    void ContinueOpenAudioChannel(ListeningMode);
    void SetListeningMode(ListeningMode);
};
'''

DRIVER = r'''
int main() {
    Application app;
    // Run() handles START before STOP, and scheduled work afterward.
    // Both bits can be pending when the main loop was busy with network work.
    app.HandleStartListeningEvent();
    assert(app.state == kDeviceStateConnecting && app.scheduled.size() == 1);
    app.HandleStopListeningEvent();
    assert(app.protocol.stops == 0);
    app.scheduled.front()();
    const bool reproduced = app.state == kDeviceStateListening;
    std::printf("release-during-connect: state=%s stop_messages=%d reproduced=%s\n",
                reproduced ? "listening" : "other", app.protocol.stops,
                reproduced ? "yes" : "no");
    // The audit reports the current result; it is not a passing regression test.
    return 0;
}
'''


def main():
    compiler = shutil.which("g++")
    if compiler is None:
        raise SystemExit("native g++ required")
    source = SOURCE.read_text(encoding="utf-8")
    run = source[source.index("void Application::Run()") :]
    start = run.index("HandleStartListeningEvent();")
    stop = run.index("HandleStopListeningEvent();")
    schedule = run.index("if (bits & MAIN_EVENT_SCHEDULE)")
    assert start < stop < schedule, "Recheck the production event order before using this reproduction"
    methods = "\n".join(method(source, name) for name in (
        "HandleStartListeningEvent", "HandleStopListeningEvent",
        "ContinueOpenAudioChannel", "SetListeningMode"))
    with tempfile.TemporaryDirectory(prefix="deskpet-ptt-audit-") as directory:
        directory = Path(directory)
        path = directory / "audit.cc"
        executable = directory / "audit.exe"
        path.write_text(STUBS + methods + DRIVER, encoding="utf-8")
        subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        str(path), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
