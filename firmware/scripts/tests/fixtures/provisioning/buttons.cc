#include <cassert>
#include <functional>
#include <utility>
#include <vector>
#include "boot_provisioning.h"
#define CONFIG_USE_DEVICE_AEC 1
template <typename... T> void Log(T...) {}
#define ESP_LOGI(...) Log(__VA_ARGS__)
constexpr auto TAG = "board";
enum { kDeviceStateIdle, kDeviceStateStarting, kDeviceStateListening, kDeviceStateSpeaking,
       kDeviceStateWifiConfiguring, kDeviceStateUpgrading, kAecOff, kAecOnDeviceSide };
struct Audio { bool idle = true; bool IsIdle() { return idle; } };
struct Application {
    int state = kDeviceStateIdle, aec = kAecOff;
    bool ptt = false, reply = false, alarm = false;
    Audio audio;
    std::vector<std::function<void()>> queue;
    static Application& GetInstance() { static Application app; return app; }
    int GetDeviceState() { return state; }
    bool IsPttRequested() { return ptt; }
    bool AwaitingVoiceReply() { return reply; }
    bool HasLocalAlarm() { return alarm; }
    Audio& GetAudioService() { return audio; }
    int GetAecMode() { return aec; }
    void SetAecMode(int mode) { aec = mode; }
    void Schedule(std::function<void()> cb) { queue.push_back(cb); }
    void Run() { auto callbacks = std::move(queue); queue.clear(); for (auto& cb : callbacks) cb(); }
};
namespace dafeiyu {
struct NightDisplay {
    bool consumed = false, held = false;
    static NightDisplay& GetInstance() { static NightDisplay night; return night; }
    bool Input() { bool result = consumed; consumed = false; return result; }
    void BootHeld(bool value) { held = value; }
};
}
struct PttController {
    int cancelled = 0;
    static PttController& GetInstance() { static PttController ptt; return ptt; }
    void Cancel() { ++cancelled; }
};
struct Button {
    std::function<void()> down, up, long_press, click, twice;
    void OnPressDown(std::function<void()> cb) { down = cb; }
    void OnPressUp(std::function<void()> cb) { up = cb; }
    void OnLongPress(std::function<void()> cb) { long_press = cb; }
    void OnClick(std::function<void()> cb) { click = cb; }
    void OnDoubleClick(std::function<void()> cb) { twice = cb; }
};
struct Board {
    Button boot_button_;
    dafeiyu::BootProvisioning boot_provisioning_;
    int requests = 0;
    bool EnterWifiConfigMode() { ++requests; return true; }
    // PRODUCTION
};
int main() {
    static_assert(sizeof(dafeiyu::BootProvisioning) <= 4);
    Board board;
    board.InitializeButtons();
    auto& b = board.boot_button_;
    auto& app = Application::GetInstance();
    auto& night = dafeiyu::NightDisplay::GetInstance();
    auto& ptt = PttController::GetInstance();
    b.down(); assert(night.held); b.long_press(); b.long_press();
    assert(board.requests == 0 && app.queue.size() == 1);
    app.Run(); assert(board.requests == 1); b.up(); assert(!night.held);
    b.click(); assert(ptt.cancelled == 0);  // no trailing click after long press
    b.down(); b.up(); b.click(); assert(ptt.cancelled == 1);
    b.down(); b.up(); b.down(); b.up(); b.twice(); assert(app.aec == kAecOnDeviceSide);
    night.consumed = true;
    b.down(); b.up(); b.down(); b.up(); b.twice(); assert(app.aec == kAecOnDeviceSide);
    for (int reason = 0; reason < 2; ++reason) {  // night wake and alarm-stop filter
        night.consumed = true;
        b.down(); b.long_press(); b.up(); app.Run(); assert(board.requests == 1 + reason);
        b.down(); b.long_press(); b.up(); app.Run();
        assert(board.requests == 2 + reason);
    }
    const int baseline = board.requests;
    for (int reason = 0; reason < 8; ++reason) {
        app = Application{};
        if (reason == 0) app.ptt = true;
        if (reason == 1) app.reply = true;
        if (reason == 2) app.alarm = true;
        if (reason == 3) app.audio.idle = false;
        if (reason >= 4) app.state = kDeviceStateListening + reason - 4;
        b.down(); app = Application{}; b.long_press(); b.up(); app.Run();
        assert(board.requests == baseline); // busy at down stays blocked after idle
    }
    for (int reason = 0; reason < 5; ++reason) {
        b.down(); b.long_press(); b.up();
        if (reason == 0) app.ptt = true;
        if (reason == 1) app.reply = true;
        if (reason == 2) app.alarm = true;
        if (reason == 3) app.audio.idle = false;
        if (reason == 4) app.state = kDeviceStateSpeaking;
        app.Run(); assert(board.requests == baseline); app = Application{};
    }
    app.state = kDeviceStateStarting;
    b.down(); b.up(); b.click(); assert(board.requests == baseline + 1);
    app = Application{};
    b.down(); b.long_press(); b.up(); app.Run(); assert(board.requests == baseline + 2);
}
