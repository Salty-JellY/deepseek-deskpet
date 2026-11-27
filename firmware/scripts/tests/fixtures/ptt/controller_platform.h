#pragma once
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
enum DeviceState {
    kDeviceStateIdle,
    kDeviceStateNotifying,
    kDeviceStateActivating,
    kDeviceStateSpeaking,
    kDeviceStateConnecting,
    kDeviceStateListening
};
using gpio_num_t = int;
constexpr int GPIO_NUM_18 = 18, GPIO_MODE_INPUT = 1, GPIO_PULLUP_ENABLE = 1;
constexpr int GPIO_PULLDOWN_DISABLE = 0, GPIO_INTR_DISABLE = 0;
struct gpio_config_t {
    uint64_t pin_bit_mask;
    int mode, pull_up_en, pull_down_en, intr_type;
};
inline int level = 1;
inline int gpio_get_level(int) { return level; }
inline int gpio_config(gpio_config_t*) { return 0; }
inline int64_t now_us = 0;
inline int64_t esp_timer_get_time() { return now_us; }
struct esp_timer_create_args_t {
    void (*callback)(void*);
    void* arg;
    const char* name;
};
struct Timer {
    void (*callback)(void*);
    void* arg;
    bool running = false;
};
inline Timer timer;
using esp_timer_handle_t = Timer*;
inline int esp_timer_create(const esp_timer_create_args_t* args, esp_timer_handle_t* result) {
    timer.callback = args->callback;
    timer.arg = args->arg;
    *result = &timer;
    return 0;
}
inline int esp_timer_start_periodic(esp_timer_handle_t handle, int period) {
    assert(period == 20000);
    handle->running = true;
    return 0;
}
inline int esp_timer_stop(esp_timer_handle_t handle) {
    handle->running = false;
    return 0;
}
inline int esp_timer_delete(esp_timer_handle_t) { return 0; }
#define ESP_ERROR_CHECK(result) assert((result) == 0)
#define ESP_LOGI(tag, ...)        \
    do {                          \
        (void)(tag);              \
        std::printf(__VA_ARGS__); \
        std::puts("");            \
    } while (0)
#define ESP_LOGW(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
class Application {
public:
    DeviceState state = kDeviceStateIdle;
    int starts = 0, stops = 0, cancels = 0;
    bool requested = false;
    uint32_t began = 0;
    static Application& GetInstance() {
        static Application app;
        return app;
    }
    DeviceState GetDeviceState() const { return state; }
    bool IsPttRequested() const { return requested; }
    uint32_t PttStartedAtMs() const { return began; }
    void StartPttListening() {
        requested = true;
        ++starts;
        state = kDeviceStateConnecting;
    }
    void StopPttListening() {
        if (requested)
            ++stops;
        requested = false;
        began = 0;
        state = kDeviceStateIdle;
    }
    void CancelPttListening() {
        ++cancels;
        requested = false;
        began = 0;
        state = kDeviceStateIdle;
    }
    void Listening() {
        began = static_cast<uint32_t>(now_us / 1000);
        state = kDeviceStateListening;
    }
};
