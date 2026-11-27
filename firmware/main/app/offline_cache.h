// ADR-023: bounded display cache. Only Init/Flush touch files; the UI only copies fields.
#pragma once

#include <unistd.h>
#include <atomic>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <mutex>
#ifdef _WIN32
#include <io.h>
#endif

#include "../ui/weather_view_data.h"

namespace dafeiyu {
class OfflineCache {
public:
    static constexpr unsigned kTodo = 1, kWeather = 2, kCalendar = 4;
    static constexpr size_t kSlotBytes = 4096;
    static constexpr size_t kHeader = 296, kTodoOffset = kHeader;
    static constexpr size_t kRecordBytes = 77, kTodoBytes = 9 + 24 * kRecordBytes;
    static constexpr size_t kWeatherOffset = kTodoOffset + kTodoBytes;
    static constexpr size_t kWeatherBytes = 825;
    static constexpr size_t kCalendarOffset = kWeatherOffset + kWeatherBytes;
    static constexpr size_t kBytes = kCalendarOffset + 8;
    static_assert(kBytes <= kSlotBytes);

    static OfflineCache& Get() {
        static OfflineCache instance;
        return instance;
    }
    bool ready() const { return ready_.load(); }

    // Startup caller only, after SD mount. No runtime mount/reload or third buffer.
    bool Init(const char* root, const char* device, const char* url) {
        if (!root || std::strlen(root) >= sizeof(root_) || !device || std::strlen(device) != 17 ||
            !url || std::strlen(url) > 255 ||
            (std::strncmp(url, "http://", 7) && std::strncmp(url, "https://", 8)))
            return false;
        for (int i = 0; i < 17; ++i) {
            const char c = device[i];
            if (i % 3 == 2
                    ? c != ':'
                    : !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')))
                return false;
        }
        std::snprintf(root_, sizeof(root_), "%s", root);
        {
            std::lock_guard<std::mutex> lock(mutex_);
            std::memcpy(data_, "DFYC", 4);
            Put16(data_ + 4, 1);
            Put16(data_ + 6, kBytes);
            CopyText(reinterpret_cast<char*>(data_ + 16), 18, device);
            CopyText(reinterpret_cast<char*>(data_ + 34), 256, url);
        }
        int best = -1;
        uint32_t sequence = 0;
        for (int slot = 0; slot < 2; ++slot) {
            if (ReadSlot(slot) && (best < 0 || Newer(Get32(scratch_ + 8), sequence))) {
                best = slot;
                sequence = Get32(scratch_ + 8);
            }
        }
        if (best >= 0 && !ReadSlot(best))
            best = -1;
        if (best >= 0) {
            std::lock_guard<std::mutex> lock(mutex_);
            for (unsigned bit : {kTodo, kWeather, kCalendar}) {
                if ((scratch_[290] & bit) && !(live_ & bit)) {
                    const size_t offset = Offset(bit), size = Size(bit);
                    std::memcpy(data_ + offset, scratch_ + offset, size);
                    data_[290] |= bit;
                }
            }
            sequence_ = sequence;
            slot_ = best;
        }
        ready_ = true;
        return best >= 0;
    }

    template <class Todo>
    void CaptureTodo(const Todo* items, int count, int total, int open, uint32_t now) {
        if (count < 0 || count > 24 || total < count || open < -1 || open > total)
            return;
        std::lock_guard<std::mutex> lock(mutex_);
        bool changed = false;
        const uint8_t n = static_cast<uint8_t>(count);
        changed |= Set(kTodoOffset, &n, 1);
        changed |= Set32(kTodoOffset + 1, total);
        changed |= Set32(kTodoOffset + 5, static_cast<uint32_t>(open));
        for (int i = 0; i < 24; ++i) {
            uint8_t record[kRecordBytes]{};
            if (i < count) {
                Put32(record, static_cast<uint32_t>(items[i].id));
                CopyText(reinterpret_cast<char*>(record + 4), 48, items[i].title);
                CopyText(reinterpret_cast<char*>(record + 52), 24, items[i].due);
                record[76] = items[i].done ? 1 : 0;
            }
            changed |= Set(kTodoOffset + 9 + i * kRecordBytes, record, sizeof(record));
        }
        Mark(kTodo, changed, now);
    }
    void CaptureWeather(const WeatherViewData& view, uint32_t now) {
        std::lock_guard<std::mutex> lock(mutex_);
        size_t offset = kWeatherOffset;
        bool changed = false;
        WeatherFields(view, [&](const char* text, size_t size) {
            // All production fields are zero terminated; discard unused tail bytes.
            uint8_t field[112]{};
            CopyText(reinterpret_cast<char*>(field), size, text);
            changed |= Set(offset, field, size);
            offset += size;
        });
        const uint8_t stale = view.stale ? 1 : 0;
        changed |= Set(offset, &stale, 1);
        Mark(kWeather, changed, now);
    }
    void CaptureCalendar(CalendarMonth month, uint32_t days, uint32_t now) {
        if (!month.IsValid() || (days >> month.Days()))
            return;
        std::lock_guard<std::mutex> lock(mutex_);
        bool changed = Set32(kCalendarOffset, month.year * 100 + month.month);
        changed |= Set32(kCalendarOffset + 4, days);
        Mark(kCalendar, changed, now);
    }

    // Copies only. The UI independently ignores any topic already supplied live.
    template <class Todo>
    bool RestoreTodo(Todo* items, int& count, int& total, int& open) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!Available(kTodo))
            return false;
        count = data_[kTodoOffset];
        total = Get32(data_ + kTodoOffset + 1);
        open = static_cast<int32_t>(Get32(data_ + kTodoOffset + 5));
        for (int i = 0; i < count; ++i) {
            const auto* p = data_ + kTodoOffset + 9 + i * kRecordBytes;
            items[i].id = static_cast<int32_t>(Get32(p));
            std::memcpy(items[i].title, p + 4, 48);
            std::memcpy(items[i].due, p + 52, 24);
            items[i].done = p[76] != 0;
            items[i].today = false;
            items[i].order = i;
        }
        return true;
    }
    bool RestoreWeather(WeatherViewData& view) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!Available(kWeather))
            return false;
        size_t offset = kWeatherOffset;
        WeatherFields(view, [&](char* text, size_t size) {
            std::memcpy(text, data_ + offset, size);
            offset += size;
        });
        view.stale = data_[offset] != 0;
        return true;
    }
    bool RestoreCalendar(CalendarMonth& month, uint32_t& days) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!Available(kCalendar))
            return false;
        const auto encoded = Get32(data_ + kCalendarOffset);
        month = {static_cast<int>(encoded / 100), static_cast<int>(encoded % 100)};
        days = Get32(data_ + kCalendarOffset + 4);
        return true;
    }

    // Called only by the existing control owner, including its reconnect idle cycles.
    // 0=no I/O, 1=durable slot, -1=failed (retry no sooner than 60s).
    int Flush(uint32_t now) {
        if (!ready_)
            return 0;
        uint32_t revision;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (!dirty_ || now - changed_at_ < 10000 || (failed_ && now - attempted_at_ < 60000))
                return 0;
            std::memcpy(scratch_, data_, kBytes);
            revision = revision_;
        }
        attempted_at_ = now;
        Put32(scratch_ + 8, sequence_ + 1);
        Put32(scratch_ + 12, Crc(scratch_));
        if (!Validate()) {
            failed_ = true;
            return -1;  // Never replace a good slot with data we would reject at next boot.
        }
        const int target = slot_ == 0 ? 1 : 0;
        char path[96];
        Path(path, sizeof(path), target);
        FILE* file = std::fopen(path, "wb");
        bool ok = false;
        if (file) {
            ok = std::fwrite(scratch_, 1, kBytes, file) == kBytes;
            if (std::fflush(file) != 0)
                ok = false;
#ifdef _WIN32
            if (_commit(fileno(file)) != 0)
                ok = false;
#else
            if (fsync(fileno(file)) != 0)
                ok = false;
#endif
            if (std::fclose(file) != 0)
                ok = false;
        }
        failed_ = !ok;
        if (!ok)
            return -1;
        slot_ = target;
        ++sequence_;
        std::lock_guard<std::mutex> lock(mutex_);
        if (revision == revision_)
            dirty_ = false;
        return 1;
    }

    // Explicit wire codec, independent of C++ padding, bool layout or host endianness.
    static uint32_t Get32(const uint8_t* p) {
        return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
    }
    static void Put32(uint8_t* p, uint32_t n) {
        for (int i = 0; i < 4; ++i)
            p[i] = static_cast<uint8_t>(n >> (8 * i));
    }
    static uint32_t Crc(const uint8_t* bytes) {
        uint32_t crc = ~uint32_t{0};
        for (size_t i = 0; i < kBytes; ++i) {
            crc ^= i >= 12 && i < 16 ? 0 : bytes[i];
            for (int j = 0; j < 8; ++j)
                crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
        }
        return ~crc;
    }
    static void CopyText(char* out, size_t size, const char* text) {
        std::memset(out, 0, size);
        size_t used = 0;
        while (text && *text && used + 1 < size) {
            const unsigned char c = static_cast<unsigned char>(*text);
            const size_t n = c < 0x80                 ? 1
                             : c >= 0xc2 && c <= 0xdf ? 2
                             : c >= 0xe0 && c <= 0xef ? 3
                             : c >= 0xf0 && c <= 0xf4 ? 4
                                                      : 0;
            if (!n || used + n >= size)
                break;
            bool valid = c >= 0x20 && c != 0x7f;
            for (size_t j = 1; j < n && valid; ++j)
                valid = text[j] && (static_cast<unsigned char>(text[j]) & 0xc0) == 0x80;
            if (n >= 3 && valid) {
                const unsigned char second = static_cast<unsigned char>(text[1]);
                valid = !(c == 0xe0 && second < 0xa0) && !(c == 0xed && second >= 0xa0) &&
                        !(c == 0xf0 && second < 0x90) && !(c == 0xf4 && second >= 0x90);
            }
            if (!valid)
                break;
            std::memcpy(out + used, text, n);
            used += n;
            text += n;
        }
    }

private:
    uint8_t data_[kSlotBytes]{}, scratch_[kSlotBytes]{};
    std::mutex mutex_;
    std::atomic<bool> ready_{false};
    char root_[64]{};
    unsigned live_ = 0;
    uint32_t revision_ = 0, changed_at_ = 0, sequence_ = 0, attempted_at_ = 0;
    int slot_ = -1;
    bool dirty_ = false, failed_ = false;

    static bool Newer(uint32_t a, uint32_t b) { return a != b && a - b <= INT32_MAX; }
    static void Put16(uint8_t* p, uint16_t n) {
        p[0] = n & 255;
        p[1] = n >> 8;
    }
    static size_t Offset(unsigned bit) {
        return bit == kTodo ? kTodoOffset : bit == kWeather ? kWeatherOffset : kCalendarOffset;
    }
    static size_t Size(unsigned bit) {
        return bit == kTodo ? kTodoBytes : bit == kWeather ? kWeatherBytes : 8;
    }
    bool Available(unsigned bit) const { return ready_ && (data_[290] & bit) && !(live_ & bit); }
    bool Set(size_t offset, const void* bytes, size_t size) {
        if (std::memcmp(data_ + offset, bytes, size) == 0)
            return false;
        std::memcpy(data_ + offset, bytes, size);
        return true;
    }
    bool Set32(size_t offset, uint32_t n) {
        uint8_t bytes[4];
        Put32(bytes, n);
        return Set(offset, bytes, sizeof(bytes));
    }
    void Mark(unsigned bit, bool changed, uint32_t now) {
        live_ |= bit;
        if (!(data_[290] & bit))
            changed = true;
        data_[290] |= bit;
        if (changed) {
            ++revision_;
            changed_at_ = now;
            dirty_ = true;
        }
    }
    template <class View, class Field>
    static void WeatherFields(View& v, Field field) {
        field(v.temperature, sizeof(v.temperature));
        field(v.description, sizeof(v.description));
        field(v.summary, sizeof(v.summary));
        for (auto& name : v.day_names)
            field(name, sizeof(name));
        for (auto& value : v.day_values)
            field(value, sizeof(value));
        for (auto& detail : v.details)
            field(detail, sizeof(detail));
        field(v.updated, sizeof(v.updated));
        field(v.fetched_at, sizeof(v.fetched_at));
    }
    void Path(char* out, size_t size, int slot) const {
        std::snprintf(out, size, "%s/dfy-cache-%d.bin", root_, slot);
    }
    static bool TextValid(const uint8_t* p, size_t size) {
        // Re-encode into one bounded field to reject missing NUL, invalid UTF-8 and control bytes.
        if (!std::memchr(p, 0, size))
            return false;
        char field[256]{};
        CopyText(field, size, reinterpret_cast<const char*>(p));
        return std::memcmp(p, field, size) == 0;
    }
    bool Validate() const {
        const auto* b = scratch_;
        if (std::memcmp(b, "DFYC\1\0", 6) || (unsigned(b[6]) | unsigned(b[7]) << 8) != kBytes ||
            Get32(b + 12) != Crc(b) || std::memcmp(b + 16, data_ + 16, 274) || (b[290] & ~7u) ||
            !TextValid(b + 16, 18) || !TextValid(b + 34, 256))
            return false;
        if (b[290] & kTodo) {
            const unsigned count = b[kTodoOffset];
            const auto total = Get32(b + kTodoOffset + 1);
            const auto open = static_cast<int32_t>(Get32(b + kTodoOffset + 5));
            if (count > 24 || total > INT_MAX || total < count || open < -1 ||
                (open >= 0 && static_cast<uint32_t>(open) > total))
                return false;
            for (unsigned i = 0; i < count; ++i) {
                const auto* p = b + kTodoOffset + 9 + i * kRecordBytes;
                if ((Get32(p) != UINT32_MAX && (Get32(p) == 0 || Get32(p) > INT_MAX)) ||
                    !TextValid(p + 4, 48) || !TextValid(p + 52, 24) || !DueValid(p + 52) ||
                    p[76] > 1)
                    return false;
            }
        }
        if (b[290] & kWeather) {
            size_t offset = kWeatherOffset;
            constexpr size_t sizes[] = {16, 96, 96, 16, 16, 16, 32,  32,
                                        32, 64, 64, 64, 64, 64, 112, 40};
            for (auto size : sizes) {
                if (!TextValid(b + offset, size))
                    return false;
                offset += size;
            }
            if (b[offset] > 1)
                return false;
            const char* fetched = reinterpret_cast<const char*>(b + offset - 40);
            if (*fetched && !WeatherViewData::Clock(fetched))
                return false;
        }
        if (b[290] & kCalendar) {
            const auto encoded = Get32(b + kCalendarOffset);
            const CalendarMonth month{static_cast<int>(encoded / 100),
                                      static_cast<int>(encoded % 100)};
            if (!month.IsValid() || Get32(b + kCalendarOffset + 4) >> month.Days())
                return false;
        }
        return true;
    }
    bool ReadSlot(int slot) {
        char path[96];
        Path(path, sizeof(path), slot);
        FILE* file = std::fopen(path, "rb");
        if (!file)
            return false;
        const bool size_ok =
            std::fread(scratch_, 1, kBytes, file) == kBytes && std::fgetc(file) == EOF;
        const bool io_ok = !std::ferror(file);
        const bool closed = std::fclose(file) == 0;
        return size_ok && io_ok && closed && Validate();
    }
    static bool DueValid(const uint8_t* p) {
        const char* text = reinterpret_cast<const char*>(p);
        if (!std::strcmp(text, "无截止"))
            return true;
        if (std::strlen(text) != 11 || text[2] != '-' || text[5] != ' ' || text[8] != ':')
            return false;
        for (int i : {0, 1, 3, 4, 6, 7, 9, 10})
            if (text[i] < '0' || text[i] > '9')
                return false;
        const int month = (text[0] - '0') * 10 + text[1] - '0';
        const int day = (text[3] - '0') * 10 + text[4] - '0';
        return month >= 1 && month <= 12 && day >= 1 && day <= CalendarMonth{2000, month}.Days() &&
               (text[6] - '0') * 10 + text[7] - '0' <= 23 &&
               (text[9] - '0') * 10 + text[10] - '0' <= 59;
    }
};
static_assert(sizeof(OfflineCache) <= 9 * 1024, "ADR-023 resident state budget");
}  // namespace dafeiyu
