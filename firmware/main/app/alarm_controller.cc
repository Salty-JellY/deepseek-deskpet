#include "alarm_controller.h"
#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <nvs.h>
#include <sys/time.h>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <memory>
#include <mutex>
#include <new>
#include "alarm_model.h"
#include "application.h"
#include "assets.h"
#include "audio_codec.h"
#include "board.h"
#include "cJSON.h"
#include "ctrl_client.h"
#include "device_clock.h"
#include "night_display.h"

namespace dafeiyu {
using namespace alarm;
namespace {
constexpr const char* TAG = "AlarmController";
const char* kResults[] = {"reserved", "playing", "completed", "stopped",
                          "missed",   "failed",  "muted"};
int64_t Millis() { return esp_timer_get_time() / 1000; }
int64_t UtcNow() { return device_clock::Utc(time(nullptr)); }
bool Number(const cJSON* value, int32_t& out) {
    if (!cJSON_IsNumber(value) || value->valuedouble < 1 || value->valuedouble > INT32_MAX ||
        std::floor(value->valuedouble) != value->valuedouble)
        return false;
    out = static_cast<int32_t>(value->valuedouble);
    return true;
}
// Strict fixed-width civil parser; do not depend on TZ or mktime normalization.
bool ParseAt(const char* text, Entry& e) {
    if (!text)
        return false;
    const size_t length = std::strlen(text);
    if (e.repeat && length == 5 && text[2] == ':') {
        for (int i : {0, 1, 3, 4})
            if (text[i] < '0' || text[i] > '9')
                return false;
        const int h = (text[0] - '0') * 10 + text[1] - '0',
                  m = (text[3] - '0') * 10 + text[4] - '0';
        if (h > 23 || m > 59)
            return false;
        e.minute = h * 60 + m;
        return true;
    }
    if (e.repeat || length != 25 || text[4] != '-' || text[7] != '-' || text[10] != 'T' ||
        text[13] != ':' || text[16] != ':' || std::strcmp(text + 19, "+08:00"))
        return false;
    auto digits = [text](int pos, int n) {
        int v = 0;
        for (int i = 0; i < n; ++i) {
            if (text[pos + i] < '0' || text[pos + i] > '9')
                return -1;
            v = v * 10 + text[pos + i] - '0';
        }
        return v;
    };
    int y = digits(0, 4), m = digits(5, 2), d = digits(8, 2), h = digits(11, 2),
        min = digits(14, 2), sec = digits(17, 2);
    if (y < 2020 || y > 2099 || m < 1 || m > 12 || d < 1 || h < 0 || h > 23 || min < 0 ||
        min > 59 || sec < 0 || sec > 59)
        return false;
    const int mdays[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    const bool leap = y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);
    if (d > mdays[m - 1] + (m == 2 && leap))
        return false;
    int64_t days = 0;
    for (int year = 1970; year < y; ++year)
        days += 365 + (year % 4 == 0 && (year % 100 != 0 || year % 400 == 0));
    for (int month = 1; month < m; ++month)
        days += mdays[month - 1] + (month == 2 && leap);
    e.at = (days + d - 1) * 86400 + h * 3600 + min * 60 + sec - 28800;
    return true;
}
bool Parse(const char* data, Image& image, int32_t& ver) {
    std::unique_ptr<cJSON, decltype(&cJSON_Delete)> root(cJSON_Parse(data), cJSON_Delete);
    if (!root || !Number(cJSON_GetObjectItem(root.get(), "version"), ver))
        return false;
    const auto* items = cJSON_GetObjectItem(root.get(), "items");
    if (!cJSON_IsArray(items) || cJSON_GetArraySize(items) > kMax)
        return false;
    image.version = ver;
    image.count = cJSON_GetArraySize(items);
    for (size_t i = 0; i < image.count; ++i) {
        const auto* item = cJSON_GetArrayItem(items, i);
        auto& e = image.entries[i];
        if (!Number(cJSON_GetObjectItem(item, "id"), e.id))
            return false;
        for (size_t j = 0; j < i; ++j)
            if (image.entries[j].id == e.id)
                return false;
        const char* label = cJSON_GetStringValue(cJSON_GetObjectItem(item, "label"));
        const char* repeat = cJSON_GetStringValue(cJSON_GetObjectItem(item, "repeat"));
        const auto* enabled = cJSON_GetObjectItem(item, "enabled");
        if (!label || std::strlen(label) > 72 || !repeat || !cJSON_IsBool(enabled))
            return false;
        std::memcpy(e.label, label, std::strlen(label) + 1);
        if (!Label(e.label))
            return false;
        const char* repeats[] = {"none", "daily", "weekday", "weekend"};
        int r = 0;
        while (r < 4 && std::strcmp(repeat, repeats[r]))
            ++r;
        if (r == 4)
            return false;
        e.repeat = r;
        e.enabled = cJSON_IsTrue(enabled);
        if (!ParseAt(cJSON_GetStringValue(cJSON_GetObjectItem(item, "at")), e))
            return false;
    }
    return true;
}
uint16_t U16(const uint8_t* p) { return p[0] | (p[1] << 8); }
}  // namespace

struct AlarmController::State {
    Image image{};
    std::mutex mutex;
    char* pending = nullptr;
    uint32_t pending_connection = 0;
    StackType_t stack[4096 / sizeof(StackType_t)]{};
    StaticTask_t task_storage{};
    TaskHandle_t task = nullptr;
    std::atomic<bool> ready{false}, visible{false}, stop{false};
    std::atomic<uint32_t> token{0};
    std::atomic<int> grant{0};
    const uint8_t* tone = nullptr;
    size_t tone_size = 0, tone_offset = 0;
    uint16_t frames = 0, frame = 0;
    uint32_t connection = 0, ack_connection = 0, result_connection = 0, result_mask = 0;
    char ack[256]{};
    Entry current{};
    char banner_label[73]{};
    int64_t banner_scheduled = 0;
    int64_t scheduled = 0, started = 0, next_packet = 0, banner_until = 0, retry_at = 0;
    uint32_t sequence = 0;
    bool playing = false, releasing = false;

    void LogResources(const char* phase) const {
        ESP_LOGI(TAG, "%s state=%u image=%u internal_free=%u internal_largest=%u stack_min=%u",
                 phase, static_cast<unsigned>(sizeof(State)), static_cast<unsigned>(sizeof(Image)),
                 static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)),
                 static_cast<unsigned>(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL)),
                 static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
    }

    bool Save(Image& value) {
        value.checksum = Checksum(value);
        nvs_handle_t handle = 0;
        if (nvs_open("alarm", NVS_READWRITE, &handle) != ESP_OK)
            return false;
        auto err = nvs_set_blob(handle, "mirror", &value, sizeof(value));
        if (err == ESP_OK)
            err = nvs_commit(handle);
        nvs_close(handle);
        if (err != ESP_OK)
            ESP_LOGE(TAG, "NVS commit failed: %s", esp_err_to_name(err));
        return err == ESP_OK;
    }
    void Load() {
        nvs_handle_t handle = 0;
        if (nvs_open("alarm", NVS_READONLY, &handle) == ESP_OK) {
            size_t size = sizeof(image);
            const auto err = nvs_get_blob(handle, "mirror", &image, &size);
            nvs_close(handle);
            if (err != ESP_OK || size != sizeof(image) || !Valid(image)) {
                image = Image{};
                ESP_LOGW(TAG, "no valid local alarm image; waiting for full snapshot");
            }
        }
        // A crash after reservation is never reported as audible completion.
        for (auto& j : image.journal)
            if (j.id && (j.result == kReserved || j.result == kPlaying))
                j.result = kFailed;
    }
    bool Tone() {
        void* ptr = nullptr;
        if (!Assets::GetInstance().GetAssetData("alarm_tone.bin", ptr, tone_size) || !ptr ||
            tone_size < 10 || tone_size > 16384)
            return false;
        tone = static_cast<const uint8_t*>(ptr);
        if (std::memcmp(tone, "ALR1", 4) || U16(tone + 4) != 24000 || U16(tone + 6) != 20 ||
            U16(tone + 8) != 150)
            return false;
        frames = U16(tone + 8);
        size_t p = 10;
        for (int i = 0; i < frames; ++i) {
            if (p + 2 > tone_size)
                return false;
            const auto n = U16(tone + p);
            p += 2;
            if (!n || n > 256 || p + n > tone_size)
                return false;
            p += n;
        }
        return p == tone_size;
    }
    void SendAck(int32_t version, bool ok, uint32_t epoch) {
        const auto* codec = Board::GetInstance().GetAudioCodec();
        std::snprintf(ack, sizeof(ack),
                      "{\"type\":\"ack\",\"id\":\"alarm.sync\",\"ok\":%s,\"version\":%ld,\"clock_"
                      "valid\":%s,\"volume\":%d}",
                      ok ? "true" : "false", static_cast<long>(version),
                      UtcNow() >= kValidTime ? "true" : "false",
                      codec ? codec->output_volume() : 0);
        ack_connection = epoch;
    }
    void Process() {
        char* data = nullptr;
        uint32_t epoch = 0;
        {
            std::lock_guard<std::mutex> lock(mutex);
            data = pending;
            epoch = pending_connection;
            pending = nullptr;
        }
        if (!data)
            return;
        auto next = std::unique_ptr<Image>(new (std::nothrow) Image);
        if (!next) {
            std::free(data);
            SendAck(0, false, epoch);
            ESP_LOGE(TAG, "alarm snapshot allocation failed; old image retained");
            return;
        }
        int32_t ver = 0;
        bool ok = Parse(data, *next, ver);
        std::free(data);
        if (ok) {
            if (image.version == next->version && image.version != 0) {
                // Same version must also mean identical content, not silent replacement.
                ok = image.count == next->count &&
                     std::memcmp(image.entries, next->entries, sizeof(image.entries)) == 0;
            } else {
                std::memcpy(next->journal, image.journal, sizeof(image.journal));
                ok = Save(*next);
                if (ok) {
                    std::lock_guard<std::mutex> lock(mutex);
                    image = *next;
                }
                if (ok && token.load()) {
                    bool keep = false;
                    for (size_t i = 0; i < image.count; ++i) {
                        const auto& e = image.entries[i];
                        if (e.enabled && e.id == current.id && e.at == current.at &&
                            e.minute == current.minute && e.repeat == current.repeat)
                            keep = true;
                    }
                    if (!keep)
                        stop = true;
                }
            }
        }
        SendAck(ver, ok, epoch);
        ESP_LOGI(TAG, "alarm sync: v=%ld ok=%d items=%lu", static_cast<long>(ver), ok,
                 static_cast<unsigned long>(image.count));
        LogResources("after_sync");
    }
    bool Record(Result result) {
        // Only this owner writes image; UI copies the label of current under the mutex.
        Image* saved = new (std::nothrow) Image(image);
        if (!saved)
            return false;
        Mark(*saved, current.id, scheduled, result);
        bool ok = Save(*saved);
        if (ok)
            image = *saved;
        else
            Mark(image, current.id, scheduled,
                 kFailed);  // suppress repeated failed writes this boot
        delete saved;
        if (ok)
            result_mask = 0;  // resend latest bounded journal on this connection
        ESP_LOGI(TAG, "alarm result: id=%ld scheduled=%lld status=%s persisted=%d",
                 static_cast<long>(current.id), static_cast<long long>(scheduled), kResults[result],
                 ok);
        return ok;
    }
    void Finish(Result result) {
        const uint32_t t = token.load();
        playing = false;
        releasing = true;
        Record(result);
        Application::GetInstance().Schedule([this, t]() {
            Application::GetInstance().EndLocalAlarm(t);
            grant = 0;
        });
        retry_at = Millis() + 500;
        LogResources("after_ring");
    }
    void Reports() {
        auto& ctrl = CtrlClient::GetInstance();
        if (!ctrl.connected())
            return;
        const auto epoch = ctrl.connection_epoch();
        if (result_connection != epoch) {
            result_connection = epoch;
            result_mask = 0;
        }
        if (ack[0] && !Application::GetInstance().HasLocalAlarm()) {
            if (epoch != ack_connection || ctrl.SendText(ack, epoch))
                ack[0] = 0;
        }
        for (int i = 0; i < kMax; ++i) {
            if (result_mask & (1u << i))
                continue;
            const auto& j = image.journal[i];
            if (!j.id) {
                result_mask |= 1u << i;
                continue;
            }
            char text[192];
            std::snprintf(text, sizeof(text),
                          "{\"type\":\"ack\",\"id\":\"alarm.result\",\"alarm_id\":%ld,\"scheduled_"
                          "at\":%lld,\"status\":\"%s\"}",
                          static_cast<long>(j.id), static_cast<long long>(j.scheduled),
                          kResults[j.result]);
            if (ctrl.SendText(text, epoch))
                result_mask |= 1u << i;
            break;
        }
    }
    void Step() {
        Process();
        const auto ms = Millis();
        auto& app = Application::GetInstance();
        if (visible && ms >= banner_until && !token.load())
            visible = false;
        if (stop.exchange(false)) {
            visible = false;
            if (token.load() && !releasing)
                Finish(kStopped);
            // Consume all currently due members of this batch, not tomorrow's repeats.
            int64_t slot = 0;
            int index = 0;
            while ((index = Next(image, UtcNow(), slot)) >= 0) {
                const auto e = image.entries[index];
                const auto old = current;
                const auto old_slot = scheduled;
                current = e;
                scheduled = slot;
                bool ok = Record(UtcNow() - slot > 120 ? kMissed : kStopped);
                current = old;
                scheduled = old_slot;
                if (!ok)
                    break;
            }
        }
        if (releasing) {
            if (grant.load() != 0 || app.HasLocalAlarm()) {
                Reports();
                return;
            }
            token = 0;
            releasing = false;
        }
        const auto t = token.load();
        if (t) {
            if (!playing && !releasing && UtcNow() - scheduled > 120) {
                Finish(kMissed);
                Reports();
                return;
            }
            if (grant.load() == 2) {
                token = 0;
                grant = 0;
                retry_at = ms + 1000;
            } else if (grant.load() == 1) {
                if (!app.OwnsLocalAlarm(t)) {
                    Finish(kStopped);
                    Reports();
                    return;
                }
                if (!playing) {
                    if (!Record(kReserved)) {
                        {
                            std::lock_guard<std::mutex> lock(mutex);
                            std::snprintf(banner_label, sizeof(banner_label), "闹钟存储异常");
                            banner_scheduled = scheduled;
                            banner_until = ms + 10000;
                            visible = true;
                        }
                        NightDisplay::GetInstance().Activity();
                        Finish(kFailed);
                        Reports();
                        return;
                    }
                    playing = true;
                    frame = 0;
                    tone_offset = 10;
                    started = ms;
                    next_packet = ms;
                    {
                        std::lock_guard<std::mutex> lock(mutex);
                        banner_until = ms + 10000;
                        std::memcpy(banner_label, current.label, sizeof(banner_label));
                        banner_scheduled = scheduled;
                        visible = true;
                    }
                    NightDisplay::GetInstance().Activity();
                    const auto* codec = Board::GetInstance().GetAudioCodec();
                    if (!codec || codec->output_volume() == 0) {
                        Finish(kMuted);
                        Reports();
                        return;
                    }
                }
                if (ms - started > 6000) {
                    Finish(kFailed);
                    Reports();
                    return;
                }
                if (frame < frames && ms >= next_packet) {
                    const auto size = U16(tone + tone_offset);
                    auto packet =
                        std::unique_ptr<AudioStreamPacket>(new (std::nothrow) AudioStreamPacket);
                    if (!packet) {
                        Finish(kFailed);
                        Reports();
                        return;
                    }
                    packet->sample_rate = 24000;
                    packet->frame_duration = 20;
                    packet->payload.assign(tone + tone_offset + 2, tone + tone_offset + 2 + size);
                    if (app.QueueLocalAlarm(t, std::move(packet))) {
                        tone_offset += 2 + size;
                        ++frame;
                        next_packet = ms + 20;
                    }
                }
                if (frame == frames && app.GetAudioService().IsPlaybackIdle())
                    Finish(kCompleted);
            }
        } else if (ms >= retry_at) {
            int64_t slot = 0;
            const int index = Next(image, UtcNow(), slot);
            if (index >= 0) {
                {
                    std::lock_guard<std::mutex> lock(mutex);
                    current = image.entries[index];
                    scheduled = slot;
                }
                if (UtcNow() - slot > 120) {
                    Record(kMissed);
                    retry_at = ms + 1000;
                } else {
                    if (++sequence == 0)
                        ++sequence;
                    token = sequence;
                    grant = 0;
                    app.Schedule([this, t = sequence]() {
                        if (token.load() != t)
                            return;
                        grant = Application::GetInstance().TryBeginLocalAlarm(t) ? 1 : 2;
                    });
                }
            }
        }
        Reports();
    }
    void Run() {
        ready = true;
        ESP_LOGI(TAG, "ready: state=%u bytes stack=4096 image=%u items=%lu",
                 static_cast<unsigned>(sizeof(State)), static_cast<unsigned>(sizeof(Image)),
                 static_cast<unsigned long>(image.count));
        LogResources("ready");
        for (;;) {
            Step();
            timeval tv{};
            gettimeofday(&tv, nullptr);
            int delay = token.load() ? 20 : 1000 - static_cast<int>(tv.tv_usec / 1000);
            const auto remaining = retry_at - Millis();
            if (remaining > 0 && remaining < delay)
                delay = static_cast<int>(remaining);
            ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(delay > 0 ? delay : 1));
        }
    }
};
AlarmController& AlarmController::GetInstance() {
    static AlarmController instance;
    return instance;
}
void AlarmController::Start() {
    static_assert(sizeof(State) <= 8192, "Alarm owner including stack must fit 8KiB");
    if (state_.load())
        return;
    // The embedded StaticTask_t must be internal, byte-accessible memory even
    // when ESP-IDF permits external task stacks. Ordinary new may use PSRAM.
    void* storage = heap_caps_malloc(sizeof(State), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (!storage) {
        ESP_LOGE(TAG, "cannot allocate %u internal bytes; local alarms disabled",
                 static_cast<unsigned>(sizeof(State)));
        return;
    }
    auto* s = new (storage) State;
    const auto release = [s]() {
        s->~State();
        heap_caps_free(s);
    };
    s->Load();
    if (!s->Tone()) {
        ESP_LOGE(TAG, "alarm tone absent/invalid; capability disabled");
        release();
        return;
    }
    s->ready = true;
    s->task = xTaskCreateStatic([](void* p) { static_cast<State*>(p)->Run(); }, "alarm_owner", 4096,
                                s, 2, s->stack, &s->task_storage);
    if (!s->task) {
        ESP_LOGE(TAG, "cannot create alarm owner task; local alarms disabled");
        release();
        return;
    }
    state_.store(s);
    NightDisplay::GetInstance().SetInputFilter([]() { return GetInstance().Input(); });
}
bool AlarmController::Ready() const {
    const auto* s = state_.load();
    return s && s->ready;
}
bool AlarmController::Submit(const char* data, size_t size, uint32_t epoch) {
    if (!Ready() || !data || !size || size > 4096 || std::memchr(data, 0, size))
        return false;
    auto* copy = static_cast<char*>(std::malloc(size + 1));
    if (!copy)
        return false;
    std::memcpy(copy, data, size);
    copy[size] = 0;
    auto* s = state_.load();
    {
        std::lock_guard<std::mutex> lock(s->mutex);
        std::free(s->pending);
        s->pending = copy;
        s->pending_connection = epoch;
    }
    xTaskNotifyGive(s->task);
    return true;
}
bool AlarmController::Input() {
    auto* s = state_.load();
    if (!s || !s->visible.exchange(false))
        return false;
    s->stop = true;
    xTaskNotifyGive(s->task);
    return true;
}
bool AlarmController::Banner(char* label, size_t size, int64_t& scheduled) {
    auto* s = state_.load();
    if (!s || !s->visible)
        return false;
    std::lock_guard<std::mutex> lock(s->mutex);
    std::snprintf(label, size, "%s", s->banner_label);
    scheduled = s->banner_scheduled;
    return true;
}
}  // namespace dafeiyu
