#pragma once

#include <cstdint>
#include <ctime>

namespace dafeiyu::device_clock {

// Upstream Ota adds timezone_offset=480 before settimeofday. Its system epoch
// already represents Shanghai wall time; keep that convention at this boundary.
constexpr int64_t kShanghaiOffset = 8 * 60 * 60;

inline int64_t Utc(time_t system_time) {
    return static_cast<int64_t>(system_time) - kShanghaiOffset;
}

inline int LocalMinute(time_t system_time) {
    struct tm local{};
    if (!gmtime_r(&system_time, &local) || local.tm_year < 120)
        return -1;
    return local.tm_hour * 60 + local.tm_min;
}

}  // namespace dafeiyu::device_clock
