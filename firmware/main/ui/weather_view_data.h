// Render the existing ui.weather contract; absent values must never become sample data.
#pragma once

#include <cJSON.h>
#include <cmath>
#include <cstdio>
#include <cstring>

#include "calendar_month.h"

namespace dafeiyu {

struct WeatherViewData {
    char temperature[16] = "--";
    char description[96] = "等待数据";
    char summary[96] = "";
    char day_names[3][16] = {"--", "--", "--"};
    char day_values[3][32] = {"--", "--", "--"};
    char details[5][64] = {"--", "--", "--", "--", "--"};
    char updated[112] = "等待后端数据 · 数据源 open-meteo";
    char fetched_at[40] = "";  // Original source timestamp, retained across offline restarts.
    bool stale = true;

    static bool Number(const cJSON* object, const char* key, double& value, double low,
                       double high) {
        const auto* field = cJSON_GetObjectItemCaseSensitive(object, key);
        if (!cJSON_IsNumber(field) || !std::isfinite(field->valuedouble) ||
            field->valuedouble < low || field->valuedouble > high)
            return false;
        value = field->valuedouble;
        return true;
    }
    static bool Date(const char* text) {
        if (!text || std::strlen(text) < 10)
            return false;
        char month[8]{};
        std::memcpy(month, text, 7);
        char day[11]{};
        std::memcpy(day, text, 10);
        return CalendarMonth::Parse(month).ParseDay(day) != 0;
    }
    static bool Clock(const char* text) {
        return Date(text) && std::strlen(text) >= 16 && text[10] == 'T' && text[13] == ':' &&
               text[11] >= '0' && text[11] <= '2' && text[12] >= '0' && text[12] <= '9' &&
               (text[11] != '2' || text[12] <= '3') && text[14] >= '0' && text[14] <= '5' &&
               text[15] >= '0' && text[15] <= '9';
    }
    static WeatherViewData Parse(const cJSON* root) {
        WeatherViewData view;
        const auto* now = cJSON_GetObjectItemCaseSensitive(root, "now");
        const auto* today = cJSON_GetObjectItemCaseSensitive(root, "today");
        const auto* days = cJSON_GetObjectItemCaseSensitive(root, "days");
        double value = 0, high = 0, low = 0, rain = 0;
        if (Number(now, "temp", value, -100, 100))
            std::snprintf(view.temperature, sizeof(view.temperature), "%.0f", value);
        const char* text = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(now, "text"));
        if (text && std::strlen(text) < 49) {
            double feels = 0;
            if (Number(now, "feels", feels, -100, 100))
                std::snprintf(view.description, sizeof(view.description), "%s 体感%.0f°", text,
                              feels);
            else
                std::snprintf(view.description, sizeof(view.description), "%s", text);
        }
        if (Number(today, "high", high, -100, 100) && Number(today, "low", low, -100, 100)) {
            std::snprintf(view.details[0], sizeof(view.details[0]), "%.0f° / %.0f°", high, low);
            std::snprintf(view.summary, sizeof(view.summary), "高 %.0f°  低 %.0f°", high, low);
        }
        if (Number(today, "rain", rain, 0, 100)) {
            std::snprintf(view.details[1], sizeof(view.details[1]), "%.0f%%", rain);
            const size_t used = std::strlen(view.summary);
            std::snprintf(view.summary + used, sizeof(view.summary) - used, "  降水 %.0f%%", rain);
        }
        if (Number(now, "wind", value, 0, 500)) {
            double direction = 0;
            static const char* names[] = {"北", "东北", "东", "东南", "南", "西南", "西", "西北"};
            const char* name = Number(now, "wind_dir", direction, 0, 360)
                                   ? names[static_cast<int>((direction + 22.5) / 45) % 8]
                                   : "";
            std::snprintf(view.details[2], sizeof(view.details[2]), "%s %.0fkm/h", name, value);
        }
        if (Number(now, "humidity", value, 0, 100))
            std::snprintf(view.details[3], sizeof(view.details[3]), "%.0f%%", value);
        const char* rise = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(today, "sunrise"));
        const char* set = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(today, "sunset"));
        if (Clock(rise) && Clock(set))
            std::snprintf(view.details[4], sizeof(view.details[4]), "%.5s / %.5s", rise + 11,
                          set + 11);
        for (int i = 0; i < 3; ++i) {
            const auto* day = cJSON_GetArrayItem(days, i);
            const char* date = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(day, "date"));
            if (!Date(date) || std::strlen(date) != 10)
                continue;
            std::snprintf(view.day_names[i], sizeof(view.day_names[i]), "%.5s", date + 5);
            if (Number(day, "high", high, -100, 100) && Number(day, "low", low, -100, 100))
                std::snprintf(view.day_values[i], sizeof(view.day_values[i]), "%.0f/%.0f", high,
                              low);
        }
        const char* fetched =
            cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(root, "fetched_at"));
        view.stale =
            !cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(root, "stale")) || !Clock(fetched);
        if (Clock(fetched) && std::strlen(fetched) < sizeof(view.fetched_at))
            std::snprintf(view.fetched_at, sizeof(view.fetched_at), "%s", fetched);
        if (Clock(fetched))
            std::snprintf(view.updated, sizeof(view.updated), "%s %.5s %.5s · open-meteo",
                          view.stale ? "旧数据" : "更新于", fetched + 5, fetched + 11);
        else if (view.stale)
            std::snprintf(view.updated, sizeof(view.updated), "暂无有效更新时间 · open-meteo");
        return view;
    }
};

}  // namespace dafeiyu
