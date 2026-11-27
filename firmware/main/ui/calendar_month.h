// Gregorian month calculations and strict parsing for ui.calendar dates.
#ifndef DAFEIYU_CALENDAR_MONTH_H
#define DAFEIYU_CALENDAR_MONTH_H

#include <cstring>

namespace dafeiyu {

struct CalendarMonth {
    int year = 0;
    int month = 0;

    bool IsValid() const { return year >= 1970 && year <= 9999 && month >= 1 && month <= 12; }

    bool operator==(const CalendarMonth& other) const {
        return year == other.year && month == other.month;
    }

    int Days() const {
        if (!IsValid()) {
            return 0;
        }
        constexpr int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
        const bool leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
        return days[month - 1] + (month == 2 && leap ? 1 : 0);
    }

    // Monday = 0. Gregorian arithmetic avoids timezone/DST and time_t limits.
    int MondayOffset() const {
        if (!IsValid()) {
            return 0;
        }
        constexpr int offsets[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
        const int y = year - (month < 3 ? 1 : 0);
        const int sunday_offset = (y + y / 4 - y / 100 + y / 400 + offsets[month - 1] + 1) % 7;
        return (sunday_offset + 6) % 7;
    }

    bool Shift(int step) {
        if (!IsValid() || (step != -1 && step != 1)) {
            return false;
        }
        CalendarMonth next = *this;
        next.month += step;
        if (next.month == 0) {
            next.month = 12;
            --next.year;
        } else if (next.month == 13) {
            next.month = 1;
            ++next.year;
        }
        if (!next.IsValid()) {
            return false;
        }
        *this = next;
        return true;
    }

    static CalendarMonth Parse(const char* text) {
        if (text == nullptr || std::strlen(text) != 7 || text[4] != '-') {
            return {};
        }
        constexpr int digit_positions[] = {0, 1, 2, 3, 5, 6};
        for (int i : digit_positions) {
            if (text[i] < '0' || text[i] > '9') {
                return {};
            }
        }
        const CalendarMonth result = {
            (text[0] - '0') * 1000 + (text[1] - '0') * 100 + (text[2] - '0') * 10 + text[3] - '0',
            (text[5] - '0') * 10 + text[6] - '0',
        };
        return result.IsValid() ? result : CalendarMonth{};
    }

    // Return 0 for malformed dates, impossible days, or a different month.
    int ParseDay(const char* text) const {
        if (!IsValid() || text == nullptr || std::strlen(text) != 10 || text[7] != '-') {
            return 0;
        }
        char prefix[8];
        std::memcpy(prefix, text, 7);
        prefix[7] = '\0';
        if (!(Parse(prefix) == *this) || text[8] < '0' || text[8] > '9' || text[9] < '0' ||
            text[9] > '9') {
            return 0;
        }
        const int day = (text[8] - '0') * 10 + text[9] - '0';
        return day >= 1 && day <= Days() ? day : 0;
    }
};

}  // namespace dafeiyu

#endif  // DAFEIYU_CALENDAR_MONTH_H
