#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace dafeiyu::alarm {
constexpr int kMax = 20;
constexpr int64_t kValidTime = 1577836800;  // 2020-01-01 UTC
enum Result : uint8_t { kReserved, kPlaying, kCompleted, kStopped, kMissed, kFailed, kMuted };
struct Entry {
    int64_t at = 0;
    int32_t id = 0;
    uint16_t minute = 0;
    uint8_t repeat = 0;  // none, daily, weekday, weekend
    uint8_t enabled = 0;
    char label[73] = {};
};
struct Journal {
    int64_t scheduled = 0;
    int32_t id = 0;
    uint8_t result = 0;
    uint8_t padding[3] = {};
};
struct Image {
    uint32_t magic = 0x314d4c41;
    uint32_t version = 0;
    uint32_t count = 0;
    uint32_t format = 1;
    Entry entries[kMax]{};
    Journal journal[kMax]{};
    uint32_t checksum = 0;
};
static_assert(sizeof(Image) <= 4096, "NVS alarm image must stay bounded");

inline uint32_t Checksum(const Image& image) {
    auto* data = reinterpret_cast<const uint8_t*>(&image);
    uint32_t hash = 2166136261u;
    for (size_t i = 0; i < offsetof(Image, checksum); ++i)
        hash = (hash ^ data[i]) * 16777619u;
    return hash;
}
inline bool Label(const char* text) {
    size_t i = 0;
    int chars = 0;
    bool visible = false;
    while (i < 73 && text[i]) {
        const auto c = static_cast<uint8_t>(text[i]);
        int n = c < 128 ? 1
                        : (c >= 0xc2 && c <= 0xdf
                               ? 2
                               : (c >= 0xe0 && c <= 0xef ? 3 : (c >= 0xf0 && c <= 0xf4 ? 4 : 0)));
        if (!n || c < 32 || i + n > 72)
            return false;
        visible = visible || c != ' ';
        for (int j = 1; j < n; ++j)
            if ((static_cast<uint8_t>(text[i + j]) & 0xc0) != 0x80)
                return false;
        if (n == 3 && ((c == 0xe0 && static_cast<uint8_t>(text[i + 1]) < 0xa0) ||
                       (c == 0xed && static_cast<uint8_t>(text[i + 1]) >= 0xa0)))
            return false;
        if (n == 4 && ((c == 0xf0 && static_cast<uint8_t>(text[i + 1]) < 0x90) ||
                       (c == 0xf4 && static_cast<uint8_t>(text[i + 1]) >= 0x90)))
            return false;
        i += n;
        ++chars;
    }
    return i <= 72 && chars > 0 && chars <= 24 && visible;
}
inline bool Valid(const Image& image) {
    if (image.magic != 0x314d4c41 || image.format != 1 || image.count > kMax ||
        image.version > INT32_MAX || Checksum(image) != image.checksum)
        return false;
    for (size_t i = 0; i < image.count; ++i) {
        const auto& e = image.entries[i];
        if (e.id <= 0 || e.enabled > 1 || e.repeat > 3 || e.minute >= 1440 || !Label(e.label) ||
            (!e.repeat && (e.at < kValidTime || e.at > 4102444800LL)))
            return false;
        for (size_t j = 0; j < i; ++j)
            if (image.entries[j].id == e.id)
                return false;
    }
    for (const auto& j : image.journal)
        if (j.result > kMuted || j.id < 0 || j.scheduled < 0)
            return false;
    return true;
}
inline bool Applies(const Entry& e, int64_t days) {
    const int weekday = static_cast<int>((days + 3) % 7);  // Monday=0
    return e.repeat == 1 || (e.repeat == 2 && weekday < 5) || (e.repeat == 3 && weekday >= 5);
}
inline int64_t Due(const Entry& e, int64_t now) {
    if (!e.enabled || now < kValidTime)
        return 0;
    if (!e.repeat)
        return e.at <= now ? e.at : 0;
    const int64_t day = (now + 28800) / 86400;
    for (int delta = 0; delta <= 1; ++delta) {
        const int64_t d = day - delta;
        const int64_t slot = d * 86400 + e.minute * 60 - 28800;
        if (slot <= now && Applies(e, d))
            return slot;
    }
    return 0;
}
inline const Journal* Last(const Image& image, int32_t id) {
    for (const auto& j : image.journal)
        if (j.id == id)
            return &j;
    return nullptr;
}
inline void Mark(Image& image, int32_t id, int64_t scheduled, Result result) {
    Journal* target = &image.journal[0];
    auto active = [&image](int32_t candidate) {
        for (size_t i = 0; i < image.count; ++i)
            if (image.entries[i].id == candidate)
                return true;
        return false;
    };
    for (auto& j : image.journal) {
        if (j.id == id) {
            target = &j;
            break;
        }
        // Churn must not evict a current alarm's guard in favour of a deleted ID.
        const bool stale = !active(j.id), target_stale = !active(target->id);
        if ((stale && !target_stale) || (stale == target_stale && j.scheduled < target->scheduled))
            target = &j;
    }
    *target = Journal{scheduled, id, static_cast<uint8_t>(result), {}};
}
inline int Next(const Image& image, int64_t now, int64_t& scheduled) {
    int found = -1;
    for (size_t i = 0; i < image.count; ++i) {
        const auto& e = image.entries[i];
        const auto due = Due(e, now);
        const auto* last = Last(image, e.id);
        if (!due || (last && due <= last->scheduled))
            continue;
        if (found < 0 || due < scheduled || (due == scheduled && e.id < image.entries[found].id)) {
            found = static_cast<int>(i);
            scheduled = due;
        }
    }
    return found;
}
}  // namespace dafeiyu::alarm
