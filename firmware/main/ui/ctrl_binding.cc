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
#include "weather_view_data.h"
#include "ctrl_client.h"
#include "fish_view.h"
#include "offline_cache.h"
#include <esp_timer.h>

namespace {

constexpr const char* TAG = "DafeiyuUi";
struct CtrlEnvelope {
    uint32_t epoch;
    uint32_t sequence;
    int length;
};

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
    const auto epoch = CtrlClient::GetInstance().connection_epoch();
    auto* packet = static_cast<CtrlEnvelope*>(std::malloc(sizeof(CtrlEnvelope) + static_cast<size_t>(len) + 1));
    if (packet == nullptr) {
        return;
    }
    packet->epoch = epoch;
    packet->sequence = GetInstance().ctrl_ui_order_.Next();
    packet->length = len;
    auto* copy = reinterpret_cast<char*>(packet + 1);
    std::memcpy(copy, json, static_cast<size_t>(len));
    copy[len] = '\0';
    if (epoch != CtrlClient::GetInstance().connection_epoch() ||
        lv_async_call(ApplyCtrlJsonAsync, packet) != LV_RESULT_OK) std::free(packet);
}

void DafeiyuUi::ApplyCtrlJsonAsync(void* arg)
{
    auto* packet = static_cast<CtrlEnvelope*>(arg);
    if (packet == nullptr) {
        return;
    }
    if (packet->epoch == CtrlClient::GetInstance().connection_epoch())
        GetInstance().ApplyCtrlJson(reinterpret_cast<char*>(packet + 1), packet->length, packet->epoch,
                                   packet->sequence);
    std::free(packet);
}

void DafeiyuUi::ApplyCtrlJson(const char* json, int len, uint32_t epoch, uint32_t sequence)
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
    if (!ctrl_ui_order_.Accept(type, sequence)) {
        ESP_LOGW(TAG, "older UI snapshot discarded: type=%s seq=%lu", type,
                 static_cast<unsigned long>(sequence));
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
        UpdateTodoPending();
        int n = 0;
        int open = 0;
        bool pending_found = false, pending_actual = false;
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
            dafeiyu::OfflineCache::CopyText(todos_[n].title, sizeof(todos_[n].title), title);
            ShortDue(due, todos_[n].due, sizeof(todos_[n].due));
            todos_[n].order = n;               // 服务端已按时间排好，保持顺序
            todos_[n].done = cJSON_IsTrue(done);
            todo_delivery_.Remember(n, todos_[n].done);
            if (todos_[n].id == todo_delivery_.id()) {
                pending_found = true;
                pending_actual = todos_[n].done;
            }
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
        live_topics_ |= dafeiyu::OfflineCache::kTodo;
        cached_topics_ &= ~dafeiyu::OfflineCache::kTodo;
        dafeiyu::OfflineCache::Get().CaptureTodo(todos_, todo_total_, todo_server_total_,
            todo_server_open_, static_cast<uint32_t>(esp_timer_get_time() / 1000));
        const auto receipt = todo_delivery_.Snapshot(epoch, pending_found, pending_actual);
        ReorderTodos();
        RefreshTodoLists();
        if (receipt == dafeiyu::TodoDelivery::Receipt::Confirmed) {
            FishView::GetInstance().PlayOnce(todo_delivery_.desired() ? FishState::kHappy : FishState::kTouch,
                                             todo_delivery_.desired() ? 1200 : 700);
            ESP_LOGI(TAG, "todo.set state confirmed: id=%d", todo_delivery_.id());
        } else if (receipt == dafeiyu::TodoDelivery::Receipt::Different) {
            lv_label_set_text(todo_count_labels_[todo_screen_], "状态不同，请核对");
            ESP_LOGW(TAG, "todo.set state not confirmed: id=%d", todo_delivery_.id());
        }
        ESP_LOGI(TAG, "ui.todo applied: shown=%d total=%d open=%d", n, todo_server_total_,
                 todo_server_open_ >= 0 ? todo_server_open_ : open);
    } else if (std::strcmp(type, "ui.prompt") == 0) {
        const char* text = cJSON_GetStringValue(cJSON_GetObjectItem(root, "text"));
        if (text != nullptr) {
            SetPrompt(text);
        }
    } else if (std::strcmp(type, "ui.weather") == 0) {
        if (weather_temp_ == nullptr) {
            cJSON_Delete(root);
            return;
        }
        const auto data = dafeiyu::WeatherViewData::Parse(root);
        live_topics_ |= dafeiyu::OfflineCache::kWeather;
        cached_topics_ &= ~dafeiyu::OfflineCache::kWeather;
        dafeiyu::OfflineCache::Get().CaptureWeather(data, static_cast<uint32_t>(esp_timer_get_time() / 1000));
        ApplyWeatherView(data);
        UpdateDeviceStatus();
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
            live_topics_ |= dafeiyu::OfflineCache::kCalendar;
            cached_topics_ &= ~dafeiyu::OfflineCache::kCalendar;
            dafeiyu::OfflineCache::Get().CaptureCalendar(month, event_days,
                static_cast<uint32_t>(esp_timer_get_time() / 1000));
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

void DafeiyuUi::ApplyWeatherView(const dafeiyu::WeatherViewData& data)
{
    lv_label_set_text(weather_temp_, data.temperature);
    lv_label_set_text(weather_text_, data.description);
    lv_label_set_text(weather_highlow_, data.summary);
    for (int i = 0; i < 3; ++i) {
        lv_label_set_text(weather_day_names_[i], data.day_names[i]);
        lv_label_set_text(weather_days_[i], data.day_values[i]);
    }
    for (int i = 0; i < 5; ++i) lv_label_set_text(weather_details_[i], data.details[i]);
    lv_label_set_text(weather_updated_, data.updated);
    weather_stale_ = data.stale;
    lv_label_set_text(weather_offline_, cached_topics_ & dafeiyu::OfflineCache::kWeather ? "离线缓存" : "离线");
}

void DafeiyuUi::RestoreOfflineCache()
{
    auto& cache = dafeiyu::OfflineCache::Get();
    if (cache_checked_ || !cache.ready()) return;
    cache_checked_ = true;
    if (!(live_topics_ & dafeiyu::OfflineCache::kTodo) &&
        cache.RestoreTodo(todos_, todo_total_, todo_server_total_, todo_server_open_)) {
        cached_topics_ |= dafeiyu::OfflineCache::kTodo;
        // This must not call TodoDelivery::Snapshot: a cache is never a live receipt.
        for (int i = 0; i < todo_total_; ++i) todo_delivery_.Remember(i, todos_[i].done);
        ReorderTodos();
        RefreshTodoLists();
    }
    dafeiyu::WeatherViewData weather;
    if (!(live_topics_ & dafeiyu::OfflineCache::kWeather) && cache.RestoreWeather(weather)) {
        cached_topics_ |= dafeiyu::OfflineCache::kWeather;
        weather.stale = true;
        ApplyWeatherView(weather);
        UpdateDeviceStatus();
    }
    if (!(live_topics_ & dafeiyu::OfflineCache::kCalendar) &&
        cache.RestoreCalendar(calendar_data_month_, calendar_event_days_)) {
        cached_topics_ |= dafeiyu::OfflineCache::kCalendar;
        RefreshCalendar(true);
    }
    ESP_LOGI(TAG, "offline display restored: topics=%u", cached_topics_);
}
