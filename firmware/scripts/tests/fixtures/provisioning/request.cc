#include <atomic>
#include <cassert>
#include <cstring>
#include <initializer_list>
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGE(...) ((void)0)
#define pdMS_TO_TICKS(ms) (ms)
enum { kDeviceStateIdle, kDeviceStateSpeaking, kDeviceStateNotifying,
       kDeviceStateListening, kDeviceStateStarting, kDeviceStateWifiConfiguring,
       kDeviceStateUpgrading, pdPASS = 1 };
namespace Lang { namespace Strings { constexpr auto ENTERING_WIFI_CONFIG_MODE = "config"; } }
struct Display { int shown = 0; void ShowNotification(const char*) { ++shown; } };
struct Application {
    int state = kDeviceStateIdle, resets = 0;
    static Application& GetInstance() { static Application app; return app; }
    int GetDeviceState() { return state; }
    void ResetProtocol() { ++resets; }
};
struct WifiManager {
    int stops = 0;
    static WifiManager& GetInstance() { static WifiManager wifi; return wifi; }
    void StopStation() { ++stops; }
};
using Task = void (*)(void*);
Task task = nullptr;
void* task_arg = nullptr;
bool allocation_ok = true;
int allocations = 0, deleted = 0, delay_ms = 0, timer_stops = 0;
int xTaskCreate(Task cb, const char* name, unsigned stack, void* arg, unsigned priority, void*) {
    ++allocations;
    assert(std::strcmp(name, "wifi_cfg_delay") == 0 && stack == 4096 && priority == 2);
    if (!allocation_ok) return 0;
    assert(!task); task = cb; task_arg = arg; return pdPASS;
}
void vTaskDelay(int ms) { delay_ms = ms; }
void vTaskDelete(void*) { ++deleted; }
void esp_timer_stop(void*) { ++timer_stops; }
struct WifiBoard {
    std::atomic<bool> config_request_pending_{false};
    void* connect_timer_ = nullptr;
    Display display;
    int starts = 0;
    Display* GetDisplay() { return &display; }
    void StartWifiConfigMode() { ++starts; Application::GetInstance().state = kDeviceStateWifiConfiguring; }
    bool EnterWifiConfigMode();
};
// PRODUCTION
int main() {
    WifiBoard board;
    auto& app = Application::GetInstance();
    allocation_ok = false;
    assert(!board.EnterWifiConfigMode());
    assert(!task && !app.resets && !board.display.shown && !board.starts);
    assert(!board.config_request_pending_.load());
    allocation_ok = true;
    assert(board.EnterWifiConfigMode());
    assert(app.resets == 1 && board.display.shown == 1 && task);
    const int before = allocations;
    assert(!board.EnterWifiConfigMode() && allocations == before && app.resets == 1);
    auto cb = task; task = nullptr; cb(task_arg);
    assert(delay_ms == 1000 && deleted == 1 && board.starts == 1 && timer_stops == 1);
    assert(!board.config_request_pending_.load());
    assert(!board.EnterWifiConfigMode()); // already configuring
    app.state = kDeviceStateUpgrading;
    assert(!board.EnterWifiConfigMode() && !board.config_request_pending_.load());
    app.state = kDeviceStateStarting;
    assert(board.EnterWifiConfigMode());
    assert(board.starts == 2 && !task && allocations == before && app.resets == 1);
    // Existing callers on other boards may discard the new bool return value.
    for (int state : {kDeviceStateIdle, kDeviceStateSpeaking, kDeviceStateNotifying, kDeviceStateListening}) {
        app.state = state; board.EnterWifiConfigMode();
        assert(task); cb = task; task = nullptr; cb(task_arg);
    }
    assert(board.starts == 6 && deleted == 5 && !board.config_request_pending_.load());
}
