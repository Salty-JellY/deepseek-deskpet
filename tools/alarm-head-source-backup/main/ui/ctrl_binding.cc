// 控制通道消息 → UI 数据绑定（ui.todo / ui.weather / ui.prompt / ui.calendar）
//
// 线程模型：CtrlClient 在自己的 WS 任务里回调，这里立刻把 JSON 拷到堆上并
// lv_async_call 切到 LVGL 线程，再解析与刷界面（避免跨线程操作 LVGL）。

#include <esp_log.h>

#include <climits>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "cJSON.h"
#include "dafeiyu_ui.h"

namespace {

constexpr const char* TAG = "DafeiyuUi";

int ReadCount(cJSON* root, const char* key, int fallback) {
    const cJSON* value = cJSON_GetObjectItem(root, key);
    if (cJSON_IsNumber(value) && value->valuedouble >= 0 && value->valuedouble <= INT_MAX &&
        value->valuedouble == value->valueint) {
        return value->valueint;
    }
    return fallback;
}

// 把 ISO 时间（2026-11-22T15:00:00+08:00）压成短展示（11-22 15:00）
void ShortDue(const char* iso, char* out, size_t out_len)
{
    if (iso == nullptr || iso[0] == '\0') {
        std::snprintf(out, out_len, "无截止");
        return;
    }
    // 期望长度至少 16: YYYY-MM-DDTHH:MM
    if (std::strlen(iso) >= 16 && iso[10] == 'T') {
        std::snprintf(out, out_len, "%.5s %.5s", iso + 5, iso + 11);
        out[11] = '\0';
        return;
    }
    std::snprintf(out, out_len, "%.*s", static_cast<int>(out_len - 1), iso);
}

}  // namespace

void DafeiyuUi::OnCtrlJson(const char* json, int len)
{
    if (json == nullptr || len <= 0) {
        return;
    }
    auto* copy = static_cast<char*>(std::malloc(static_cast<size_t>(len) + 1));
    if (copy == nullptr) {
        return;
    }
    std::memcpy(copy, json, static_cast<size_t>(len));
    copy[len] = '\0';
    lv_async_call(ApplyCtrlJsonAsync, copy);
}

void DafeiyuUi::ApplyCtrlJsonAsync(void* arg)
{
    auto* text = static_cast<char*>(arg);
    if (text == nullptr) {
        return;
    }
    GetInstance().ApplyCtrlJson(text, static_cast<int>(std::strlen(text)));
    std::free(text);
}

void DafeiyuUi::ApplyCtrlJson(const char* json, int len)
{
    cJSON* root = cJSON_ParseWithLength(json, static_cast<size_t>(len));
    if (root == nullptr) {
        ESP_LOGW(TAG, "ctrl json parse failed");
        return;
    }
    const char* type = cJSON_GetStringValue(cJSON_GetObjectItem(root, "type"));
    if (type == nullptr) {
        cJSON_Delete(root);
        return;
    }

    if (std::strcmp(type, "ui.todo") == 0) {
        cJSON* items = cJSON_GetObjectItem(root, "items");
        if (!cJSON_IsArray(items)) {
            ESP_LOGW(TAG, "ui.todo ignored: items is not an array");
            cJSON_Delete(root);
            return;
        }
        int n = 0;
        int open = 0;
        cJSON* item = nullptr;
        cJSON_ArrayForEach(item, items)
        {
            if (n >= kTodoMax) {
                break;
            }
            const char* title = cJSON_GetStringValue(cJSON_GetObjectItem(item, "title"));
            const char* due = cJSON_GetStringValue(cJSON_GetObjectItem(item, "due_at"));
            cJSON* done = cJSON_GetObjectItem(item, "done");
            cJSON* id = cJSON_GetObjectItem(item, "id");
            todos_[n].id = cJSON_IsNumber(id) ? id->valueint : -1;
            std::snprintf(todos_[n].title, sizeof(todos_[n].title), "%s", title ? title : "");
            ShortDue(due, todos_[n].due, sizeof(todos_[n].due));
            todos_[n].order = n;               // 服务端已按时间排好，保持顺序
            todos_[n].done = cJSON_IsTrue(done);
            if (!todos_[n].done) {
                ++open;
            }
            todos_[n].today = false;
            ++n;
        }
        todo_total_ = n;
        const int received = cJSON_GetArraySize(items);
        todo_server_total_ = ReadCount(root, "total", received);
        if (todo_server_total_ < received) {
            todo_server_total_ = received;
        }
        todo_server_open_ = ReadCount(root, "open_count", -1);
        if (todo_server_open_ < open || todo_server_open_ > todo_server_total_) {
            todo_server_open_ = -1;  // 旧后端/无效计数：回退到已接收条目的未完成数。
        }
        got_server_todo_ = true;
        ReorderTodos();
        RefreshTodoLists();
        ESP_LOGI(TAG, "ui.todo applied: shown=%d total=%d open=%d", n, todo_server_total_,
                 todo_server_open_ >= 0 ? todo_server_open_ : open);
    } else if (std::strcmp(type, "ui.prompt") == 0) {
        const char* text = cJSON_GetStringValue(cJSON_GetObjectItem(root, "text"));
        if (text != nullptr) {
            SetPrompt(text);
        }
    } else if (std::strcmp(type, "ui.weather") == 0) {
        cJSON* now = cJSON_GetObjectItem(root, "now");
        if (now != nullptr) {
            cJSON* temp = cJSON_GetObjectItem(now, "temp");
            if (weather_temp_ != nullptr && cJSON_IsNumber(temp)) {
                lv_label_set_text_fmt(weather_temp_, "%.0f", cJSON_GetNumberValue(temp));
            }
            const char* text = cJSON_GetStringValue(cJSON_GetObjectItem(now, "text"));
            if (weather_text_ != nullptr && text != nullptr) {
                lv_label_set_text(weather_text_, text);
            }
        }
        cJSON* today = cJSON_GetObjectItem(root, "today");
        if (today != nullptr && weather_highlow_ != nullptr) {
            cJSON* high = cJSON_GetObjectItem(today, "high");
            cJSON* low = cJSON_GetObjectItem(today, "low");
            cJSON* rain = cJSON_GetObjectItem(today, "rain");
            if (cJSON_IsNumber(high) && cJSON_IsNumber(low)) {
                lv_label_set_text_fmt(weather_highlow_, "高 %.0f°  低 %.0f°  降水 %.0f%%",
                                      cJSON_GetNumberValue(high), cJSON_GetNumberValue(low),
                                      cJSON_IsNumber(rain) ? cJSON_GetNumberValue(rain) : 0.0);
            }
        }
        cJSON* days = cJSON_GetObjectItem(root, "days");
        int i = 0;
        cJSON* day = nullptr;
        cJSON_ArrayForEach(day, days)
        {
            if (i >= 3 || weather_days_[i] == nullptr) {
                break;
            }
            cJSON* high = cJSON_GetObjectItem(day, "high");
            cJSON* low = cJSON_GetObjectItem(day, "low");
            if (cJSON_IsNumber(high) && cJSON_IsNumber(low)) {
                lv_label_set_text_fmt(weather_days_[i], "%.0f/%.0f", cJSON_GetNumberValue(high),
                                      cJSON_GetNumberValue(low));
            }
            ++i;
        }
        cJSON* stale = cJSON_GetObjectItem(root, "stale");
        if (weather_updated_ != nullptr) {
            const char* fetched = cJSON_GetStringValue(cJSON_GetObjectItem(root, "fetched_at"));
            if (cJSON_IsTrue(stale)) {
                lv_label_set_text(weather_updated_, "离线数据（网络异常）· 数据源 open-meteo");
            } else if (fetched != nullptr && std::strlen(fetched) >= 16) {
                lv_label_set_text_fmt(weather_updated_, "更新于 %.5s · 数据源 open-meteo",
                                      fetched + 11);
            }
        }
        ESP_LOGI(TAG, "ui.weather applied");
    } else if (std::strcmp(type, "ui.calendar") == 0) {
        const auto month =
            dafeiyu::CalendarMonth::Parse(cJSON_GetStringValue(cJSON_GetObjectItem(root, "month")));
        cJSON* days = cJSON_GetObjectItem(root, "days");
        if (!month.IsValid() || !cJSON_IsArray(days)) {
            ESP_LOGW(TAG, "ui.calendar ignored: invalid month or days");
        } else {
            // 全量替换日期位图：空数组清圆点，重复/无效/跨月日期不污染网格。
            uint32_t event_days = 0;
            int count = 0;
            cJSON* entry = nullptr;
            cJSON_ArrayForEach (entry, days) {
                const int day =
                    month.ParseDay(cJSON_GetStringValue(cJSON_GetObjectItem(entry, "date")));
                if (day == 0) {
                    continue;
                }
                const uint32_t bit = uint32_t{1} << (day - 1);
                if ((event_days & bit) == 0) {
                    ++count;
                }
                event_days |= bit;
            }
            calendar_data_month_ = month;
            calendar_event_days_ = event_days;
            RefreshCalendar(true);
            ESP_LOGI(TAG, "ui.calendar applied: month=%04d-%02d event_days=%d", month.year,
                     month.month, count);
        }
    } else if (std::strcmp(type, "toast") == 0) {
        const char* text = cJSON_GetStringValue(cJSON_GetObjectItem(root, "text"));
        ESP_LOGI(TAG, "toast: %s", text ? text : "");
    } else if (std::strcmp(type, "pong") == 0) {
        // 心跳应答，无需处理
    } else {
        ESP_LOGD(TAG, "ctrl message ignored: %s", type);
    }
    cJSON_Delete(root);
}
