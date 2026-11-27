// lv_async_call creates timers at the head of LVGL's list: do not let an older
// snapshot overwrite a newer one if both callbacks run in the same LVGL cycle.
#pragma once

#include <atomic>
#include <cstdint>
#include <cstring>

namespace dafeiyu {
class CtrlUiOrder {
public:
    uint32_t Next() { return next_.fetch_add(1) + 1; }
    bool Accept(const char* type, uint32_t sequence) {
        static const char* types[] = {"ui.todo", "ui.weather", "ui.calendar", "ui.prompt"};
        for (int i = 0; i < 4; ++i) {
            if (std::strcmp(type, types[i]) != 0)
                continue;
            const uint32_t delta = sequence - last_[i];
            if ((seen_ & (1u << i)) && (delta == 0 || delta > INT32_MAX))
                return false;
            seen_ |= 1u << i;
            last_[i] = sequence;
            return true;
        }
        return true;
    }

private:
    std::atomic<uint32_t> next_{0};
    uint32_t last_[4]{};
    uint8_t seen_ = 0;
};
}  // namespace dafeiyu
