// PTT 按键控制器实现（T8）——只读 GPIO18，只调用 Application 公开接口。

#include "ptt_controller.h"

#include <driver/gpio.h>
#include <esp_log.h>
#include <esp_timer.h>

#include "application.h"
#include "device_state.h"
#include "night_display.h"

namespace {

constexpr const char* TAG = "PttController";

// KEY 键：板背贴纸标 "KEY"，厂商文档为 GPIO18，上拉、按下接地
constexpr gpio_num_t kKeyGpio = GPIO_NUM_18;
// 轮询 20ms、去抖 40ms（连续 2 次相同即认为稳定）
constexpr int kPollPeriodUs = 20 * 1000;
constexpr int kDebounceSamples = 2;
// 按住 ≥300ms 才算 PTT（产品 §6.3）
constexpr int64_t kPttThresholdUs = 300 * 1000;
constexpr int64_t kStartupGraceUs = 3 * 1000 * 1000;
constexpr uint32_t kMaxRecordingMs = 60 * 1000;

}  // namespace

PttController& PttController::GetInstance() {
    static PttController instance;
    return instance;
}

void PttController::Start() {
    if (started_) {
        return;
    }

    gpio_config_t cfg = {};
    cfg.pin_bit_mask = 1ULL << kKeyGpio;
    cfg.mode = GPIO_MODE_INPUT;
    cfg.pull_up_en = GPIO_PULLUP_ENABLE;
    cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    cfg.intr_type = GPIO_INTR_DISABLE;
    ESP_ERROR_CHECK(gpio_config(&cfg));

    // H1 实测：把上电时的原始电平打出来。上拉 + 按下接地 → 正常应为 1，按下变 0。
    ESP_LOGI(TAG, "KEY(GPIO%d) idle level=%d (expect 1 with pull-up)", static_cast<int>(kKeyGpio),
             static_cast<int>(gpio_get_level(kKeyGpio)));

    ready_at_us_ = esp_timer_get_time() + kStartupGraceUs;
    pressed_ = false;
    raw_last_ = false;
    raw_same_count_ = 0;
    armed_ = false;
    triggered_ = false;
    active_ = false;
    cancel_requested_ = false;

    esp_timer_create_args_t args = {};
    args.callback = &PttController::OnPoll;
    args.arg = this;
    args.name = "ptt_poll";
    ESP_ERROR_CHECK(esp_timer_create(&args, &timer_));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer_, kPollPeriodUs));
    started_ = true;
}

void PttController::Stop() {
    Cancel();
    if (timer_ != nullptr) {
        esp_timer_stop(timer_);
        esp_timer_delete(timer_);
        timer_ = nullptr;
    }
    started_ = false;
}

void PttController::Cancel() {
    cancel_requested_ = true;
    Application::GetInstance().CancelPttListening();
}

void PttController::OnPoll(void* arg) { static_cast<PttController*>(arg)->Poll(); }

void PttController::Poll() {
    auto& app = Application::GetInstance();
    if (cancel_requested_.exchange(false)) {
        active_ = false;
        triggered_ = true;  // 即使在这次按下尚未完成去抖时，也要等松键。
        app.CancelPttListening();
        ESP_LOGI(TAG, "KEY cancelled by BOOT; release required");
    }
    // 上拉输入：按下 = 0
    const bool raw = (gpio_get_level(kKeyGpio) == 0);

    if (raw != raw_last_) {
        raw_last_ = raw;
        raw_same_count_ = 1;
    } else if (raw_same_count_ < kDebounceSamples) {
        ++raw_same_count_;
    }

    if (raw_same_count_ >= kDebounceSamples && raw != pressed_) {
        pressed_ = raw;
        if (pressed_) {
            press_start_us_ = esp_timer_get_time();
            active_ = false;
            if (dafeiyu::NightDisplay::GetInstance().Input()) {
                triggered_ = true;
                ESP_LOGI(TAG, "KEY wake-only; release required before PTT");
            }
            ESP_LOGI(TAG, "KEY pressed (state=%d)", static_cast<int>(app.GetDeviceState()));
        } else {
            const int64_t held_ms = (esp_timer_get_time() - press_start_us_) / 1000;
            if (active_) {
                active_ = false;
                app.StopPttListening();
                ESP_LOGI(TAG, "KEY released after %lld ms -> StopPttListening", held_ms);
            } else {
                ESP_LOGI(TAG, "KEY short press %lld ms (ignored, threshold 300)", held_ms);
            }
            triggered_ = false;
            dafeiyu::NightDisplay::GetInstance().Activity();
        }
    }

    if (pressed_) {
        dafeiyu::NightDisplay::GetInstance().Activity();
    }

    // A key held at boot never becomes a request merely because the grace expires.
    if (!pressed_ && !raw && raw_same_count_ >= kDebounceSamples) {
        triggered_ = false;
        if (esp_timer_get_time() >= ready_at_us_)
            armed_ = true;
    }

    if (active_) {
        const auto began = app.PttStartedAtMs();
        const auto now = static_cast<uint32_t>(esp_timer_get_time() / 1000);
        if (began != 0 && now - began >= kMaxRecordingMs) {
            active_ = false;
            app.StopPttListening();
            ESP_LOGI(TAG, "KEY timed_out: 60000 ms recording; release required");
        } else if (!app.IsPttRequested()) {
            active_ = false;
            ESP_LOGI(TAG, "KEY request ended; release required");
        } else if (began != 0 && app.GetDeviceState() != kDeviceStateListening) {
            active_ = false;
            app.CancelPttListening();
            ESP_LOGW(TAG, "KEY recording interrupted; release required");
        }
    }

    // 按住期间检查 300ms 阈值：到点就开始录音，而不是等松手
    PollCheckHold();
}

void PttController::PollCheckHold() {
    if (!pressed_ || !armed_ || triggered_ || cancel_requested_) {
        return;
    }
    if (esp_timer_get_time() - press_start_us_ < kPttThresholdUs) {
        return;
    }
    triggered_ = true;
    auto& app = Application::GetInstance();
    const DeviceState state = app.GetDeviceState();
    if (state != kDeviceStateIdle && state != kDeviceStateSpeaking &&
        state != kDeviceStateNotifying) {
        ESP_LOGW(TAG, "KEY request rejected (state=%d); release required", static_cast<int>(state));
        return;
    }
    active_ = true;
    app.StartPttListening();
    ESP_LOGI(TAG, "KEY held >=300ms -> StartPttListening (from state=%d)", static_cast<int>(state));
}
