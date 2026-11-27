#pragma once
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <utility>
#include <vector>
#include "ptt_request.h"

enum DeviceState {
    kDeviceStateIdle,
    kDeviceStateNotifying,
    kDeviceStateActivating,
    kDeviceStateWifiConfiguring,
    kDeviceStateAudioTesting,
    kDeviceStateSpeaking,
    kDeviceStateConnecting,
    kDeviceStateListening,
    kDeviceStateStarting
};
enum ListeningMode { kListeningModeManualStop };
enum AbortReason { kAbortReasonNone };
enum class PowerSaveLevel { PERFORMANCE, LOW_POWER };
constexpr uint32_t MAIN_EVENT_PTT = 1 << 14;
constexpr const char* TAG = "host";
#define ESP_LOGI(tag, ...)        \
    do {                          \
        (void)(tag);              \
        std::printf(__VA_ARGS__); \
        std::puts("");            \
    } while (0)
#define ESP_LOGW(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
#define ESP_LOGE(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
inline uint64_t now_us = 10000000;
inline int64_t esp_timer_get_time() { return now_us; }
inline void xEventGroupSetBits(uint32_t* bits, uint32_t value) { *bits |= value; }
namespace Lang {
namespace Sounds {
constexpr int OGG_POPUP = 1;
}
}  // namespace Lang
struct Board {
    PowerSaveLevel power = PowerSaveLevel::LOW_POWER;
    static Board& GetInstance() {
        static Board board;
        return board;
    }
    void SetPowerSaveLevel(PowerSaveLevel level) { power = level; }
};
struct Protocol {
    bool opened = false, fail_open = false;
    int starts = 0, stops = 0, closes = 0, opens = 0;
    std::function<void()> during_open, during_start, on_close;
    bool IsAudioChannelOpened() const { return opened; }
    bool OpenAudioChannel() {
        ++opens;
        if (during_open)
            during_open();
        opened = !fail_open;
        return opened;
    }
    void CloseAudioChannel() {
        opened = false;
        ++closes;
        if (on_close)
            on_close();
    }
    void SendStopListening() { ++stops; }
    void SendStartListening(ListeningMode) {
        ++starts;
        if (during_start)
            during_start();
    }
};
struct AudioService {
    bool voice = false, fail_start = false;
    int enabled = 0, resets = 0;
    void EnableAudioTesting(bool) {}
    void EnableVoiceProcessing(bool enable) {
        voice = enable && !fail_start;
        if (voice)
            ++enabled;
    }
    bool IsAudioProcessorRunning() const { return voice; }
    void ResetDecoder() { ++resets; }
    void PlaySound(int) {}
};
class Application {
public:
    DeviceState state = kDeviceStateIdle;
    Protocol protocol;
    Protocol* protocol_ = &protocol;
    AudioService audio_service_;
    PttRequest ptt_request_;
    std::atomic<uint32_t> local_alarm_token_{0};
    std::atomic<bool> local_alarm_reply_wait_{false};
    bool HasLocalAlarm() const { return local_alarm_token_.load()!=0; }
    void EndLocalAlarm(uint32_t) { local_alarm_token_=0; }
    uint32_t ptt_session_ = 0;
    std::atomic<uint32_t> ptt_started_ms_{0};
    uint32_t events = 0;
    uint32_t* event_group_ = &events;
    bool changed = false, play_popup_on_listening_ = false;
    ListeningMode listening_mode_ = kListeningModeManualStop;
    int aborts = 0;
    std::vector<std::function<void()>> scheduled;
    Application() {
        protocol.on_close = [this]() { Schedule([this]() { SetDeviceState(kDeviceStateIdle); }); };
    }
    DeviceState GetDeviceState() const { return state; }
    void SetDeviceState(DeviceState next) {
        if (state != next) {
            state = next;
            changed = true;
        }
    }
    void StopNotification() { SetDeviceState(kDeviceStateIdle); }
    void AbortSpeaking(AbortReason) { ++aborts; }
    void Schedule(std::function<void()> callback) { scheduled.push_back(std::move(callback)); }
    void ConfigureWakeWordForListening() {}
    void StartPttListening();
    void StopPttListening();
    void CancelPttListening();
    void HandlePttEvent();
    void BeginPttRequest(uint32_t);
    void ContinuePttRequest(uint32_t);
    void FinishPttRequest(bool);
    void StartListeningAudio();
    void HandleStopListeningEvent();
    void SetListeningMode(ListeningMode);
    void Tick() {
        // Match Run's ordering: state handler, PTT event, scheduled callbacks.
        const bool state_event = std::exchange(changed, false);
        const auto bits = std::exchange(events, 0);
        if (state_event) {
            if (state == kDeviceStateListening)
                StartListeningAudio();
            else if (state == kDeviceStateIdle)
                audio_service_.EnableVoiceProcessing(false);
        }
        if (bits & MAIN_EVENT_PTT)
            HandlePttEvent();
        auto tasks = std::move(scheduled);
        scheduled.clear();
        for (auto& task : tasks)
            task();
    }
    void Drain() {
        for (int i = 0; changed || events || !scheduled.empty(); ++i) {
            assert(i < 32);
            Tick();
        }
    }
};
