// T10 stage 1: display-only night policy. No task, network, audio or CPU sleep ownership.
#pragma once

#include <atomic>
#include <cstdint>

namespace dafeiyu {

class NightPolicy {
public:
    static constexpr int kStartMinute = 22 * 60 + 30;
    static constexpr int kEndMinute = 7 * 60;
    static constexpr uint64_t kWakeLeaseMs = 30000;

    // minute=-1: clock is not trustworthy. Monotonic time owns the wake lease.
    bool Update(int minute, bool busy, bool input, uint64_t now_ms,
                bool currently_blanked = false) {
        const bool valid = minute >= 0 && minute < 1440;
        const bool night = valid && (minute >= kStartMinute || minute < kEndMinute);
        if (!night) {
            night_ = false;
            lease_ = false;
            // No scheduled brightening at 07:00. Invalid time fails visible.
            return valid && currently_blanked && !busy && !input;
        }
        if (!night_) {
            night_ = true;
            lease_ = false;
        }
        if (busy || input) {
            last_activity_ms_ = now_ms;
            lease_ = true;
            return false;
        }
        return !lease_ || now_ms - last_activity_ms_ >= kWakeLeaseMs;
    }

private:
    uint64_t last_activity_ms_ = 0;
    bool night_ = false;
    bool lease_ = false;
};

// Used only while holding the display lock. Never overwrite the saved brightness.
class NightBrightness {
public:
    uint8_t Update(uint8_t requested) {
        requested_ = requested;
        return blanked_ ? 0 : requested_;
    }
    uint8_t Blank(bool blanked) {
        blanked_ = blanked;
        return blanked_ ? 0 : requested_;
    }

private:
    uint8_t requested_ = 0;
    bool blanked_ = false;
};

class NightDisplay {
public:
    using InputFilter = bool (*)();
    using Apply = bool (*)(void* context, bool blanked);
    enum class Change { kNone, kBlanked, kAwake, kFailed };

    static NightDisplay& GetInstance() {
        static NightDisplay instance;
        return instance;
    }

    // Board setup, before input timers run. The adapter is called only by the LVGL owner.
    void Configure(Apply apply, void* context) {
        apply_ = apply;
        context_ = context;
    }
    bool configured() const { return apply_ != nullptr; }
    bool blanked() const { return blanked_.load(); }

    // Safe for KEY/BOOT callbacks: no SPI, LVGL calls or allocations here.
    // True means this entire physical press is wake-only, until release.
    bool Input() {
        const auto filter = input_filter_.load();
        const bool consume = (filter && filter()) || blanked();
        Activity();
        return consume;
    }
    void Activity() { activity_.store(true); }
    void SetInputFilter(InputFilter filter) { input_filter_.store(filter); }
    void BootHeld(bool held) {
        boot_held_.store(held);
        Activity();
    }

    // Called by the existing LVGL indev reader; swallow all of a wake touch, not just down.
    bool Touch(bool down) {
        if (down) {
            if (!touch_down_) {
                consume_touch_ = Input();
            }
            Activity();
            touch_down_ = true;
            return consume_touch_;
        }
        const bool consumed = consume_touch_;
        if (touch_down_) {
            Activity();
        }
        touch_down_ = false;
        consume_touch_ = false;
        return consumed;
    }

    // LVGL thread only. Hardware failures retry at most once per second and log once.
    Change Tick(int minute, bool busy, uint64_t now_ms) {
        if (!configured()) {
            return Change::kNone;
        }
        const bool wanted = policy_.Update(minute, busy || boot_held_.load(),
                                           activity_.exchange(false), now_ms, blanked());
        if (wanted == blanked()) {
            failed_ = false;
            return Change::kNone;
        }
        if (failed_ && last_wanted_ == wanted && now_ms - last_attempt_ms_ < 1000) {
            return Change::kNone;
        }
        const bool first_failure = !failed_ || last_wanted_ != wanted;
        last_wanted_ = wanted;
        last_attempt_ms_ = now_ms;
        if (!apply_(context_, wanted)) {
            failed_ = true;
            return first_failure ? Change::kFailed : Change::kNone;
        }
        failed_ = false;
        blanked_.store(wanted);
        return wanted ? Change::kBlanked : Change::kAwake;
    }

private:
    NightPolicy policy_;
    Apply apply_ = nullptr;
    void* context_ = nullptr;
    uint64_t last_attempt_ms_ = 0;
    std::atomic<bool> blanked_{false};
    std::atomic<bool> activity_{false};
    std::atomic<bool> boot_held_{false};
    std::atomic<InputFilter> input_filter_{nullptr};
    bool failed_ = false;
    bool last_wanted_ = false;
    bool touch_down_ = false;
    bool consume_touch_ = false;
};

}  // namespace dafeiyu
