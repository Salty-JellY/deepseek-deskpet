#pragma once
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <iterator>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

inline int64_t host_ms = 0, host_utc = 0;
inline int64_t esp_timer_get_time() { return host_ms * 1000; }
using esp_err_t = int;
using nvs_handle_t = int;
constexpr int ESP_OK = 0, NVS_READWRITE = 1, NVS_READONLY = 0;
inline std::vector<uint8_t> disk, staged;
inline bool fail_nvs = false;
inline int commits = 0;
inline int nvs_open(const char*, int, nvs_handle_t* h) {
    *h = 1;
    return fail_nvs ? -1 : 0;
}
inline int nvs_set_blob(nvs_handle_t, const char*, const void* p, size_t n) {
    const auto* b = static_cast<const uint8_t*>(p);
    staged.assign(b, b + n);
    return fail_nvs ? -1 : 0;
}
inline int nvs_commit(nvs_handle_t) {
    if (fail_nvs)
        return -1;
    disk = staged;
    ++commits;
    return 0;
}
inline void nvs_close(nvs_handle_t) {}
inline int nvs_get_blob(nvs_handle_t, const char*, void* p, size_t* n) {
    if (disk.size() != *n)
        return -1;
    std::memcpy(p, disk.data(), *n);
    return 0;
}
inline const char* esp_err_to_name(int) { return "injected"; }
constexpr int MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2;
struct InternalBlock {
    void* pointer;
    size_t size;
};
inline std::vector<InternalBlock> internal_blocks;
inline bool fail_internal_alloc = false, fail_task_create = false;
inline int task_create_calls = 0;
inline bool InternalMemory(const void* pointer, size_t size) {
    const auto address = reinterpret_cast<uintptr_t>(pointer);
    for (const auto& block : internal_blocks) {
        const auto base = reinterpret_cast<uintptr_t>(block.pointer);
        if (address >= base && address - base <= block.size &&
            size <= block.size - (address - base))
            return true;
    }
    return false;
}
inline void* heap_caps_malloc(size_t size, int caps) {
    assert(caps == (MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
    if (fail_internal_alloc)
        return nullptr;
    void* pointer = std::malloc(size);
    if (pointer)
        internal_blocks.push_back({pointer, size});
    return pointer;
}
inline void heap_caps_free(void* pointer) {
    for (auto i = internal_blocks.begin(); i != internal_blocks.end(); ++i) {
        if (i->pointer == pointer) {
            std::free(pointer);
            internal_blocks.erase(i);
            return;
        }
    }
    assert(false && "internal allocation must be released with its matching allocator");
}
inline size_t heap_caps_get_free_size(int) { return 123456; }
inline size_t heap_caps_get_largest_free_block(int) { return 65432; }
inline size_t uxTaskGetStackHighWaterMark(void*) { return 2048; }
#define ESP_LOGI(tag, ...)            \
    do {                              \
        (void)(tag);                  \
        if (false)                    \
            std::printf(__VA_ARGS__); \
    } while (0)
#define ESP_LOGW(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
#define ESP_LOGE(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
using StackType_t = uint32_t;
struct StaticTask_t {
    uint8_t data[160];
};
using TaskHandle_t = void*;
inline TaskHandle_t xTaskCreateStatic(void (*)(void*), const char*, int stack_bytes, void*, int,
                                      StackType_t* stack, StaticTask_t* task_buffer) {
    ++task_create_calls;
    // Match the ESP-IDF target constraint, absent from the original host fake.
    assert(InternalMemory(task_buffer, sizeof(*task_buffer)) &&
           "xPortCheckValidTCBMem(pxTaskBuffer)");
    assert(InternalMemory(stack, stack_bytes));
    if (fail_task_create)
        return nullptr;
    return reinterpret_cast<void*>(1);
}
inline void xTaskNotifyGive(TaskHandle_t) {}
inline void ulTaskNotifyTake(int, int) {}
inline void vTaskSuspend(void*) {}
constexpr int pdTRUE = 1;
#define pdMS_TO_TICKS(ms) (ms)
struct AudioStreamPacket {
    int sample_rate = 0, frame_duration = 0;
    std::vector<uint8_t> payload;
};
class AudioService {
public:
    bool drained = true, full = false;
    int packets = 0, resets = 0;
    bool IsPlaybackIdle() { return drained; }
    bool IsIdle() { return drained; }
    bool PushPacketToDecodeQueue(std::unique_ptr<AudioStreamPacket>, bool wait) {
        assert(!wait);
        if (full)
            return false;
        ++packets;
        drained = false;
        return true;
    }
    void ResetDecoder() {
        ++resets;
        drained = true;
    }
};
class AudioCodec {
public:
    int volume = 40;
    int output_volume() const { return volume; }
};
class Board {
public:
    AudioCodec codec;
    static Board& GetInstance() {
        static Board value;
        return value;
    }
    AudioCodec* GetAudioCodec() { return &codec; }
};
enum DeviceState {
    kDeviceStateIdle,
    kDeviceStateNotifying,
    kDeviceStateListening,
    kDeviceStateSpeaking,
    kDeviceStateUpgrading
};
class Application {
public:
    std::atomic<uint32_t> local_alarm_token_{0};
    std::mutex local_alarm_mutex_;
    bool busy = false, ptt = false, waiting = false;
    DeviceState state = kDeviceStateIdle;
    AudioService audio_service_;
    struct Notify {
        bool active = false;
        bool IsBusy() const { return active; }
    } notify_player_;
    std::vector<std::function<void()>> tasks;
    static Application& GetInstance() {
        static Application app;
        return app;
    }
    bool HasLocalAlarm() const { return local_alarm_token_.load() != 0; }
    bool OwnsLocalAlarm(uint32_t token) const {
        return token && local_alarm_token_.load() == token;
    }
    bool AwaitingVoiceReply() const { return waiting; }
    bool IsPttRequested() const { return ptt; }
    DeviceState GetDeviceState() const { return state; }
    bool SetDeviceState(DeviceState next) {
        state = next;
        return true;
    }
    bool TryBeginLocalAlarm(uint32_t token);
    void EndLocalAlarm(uint32_t token);
    bool QueueLocalAlarm(uint32_t token, std::unique_ptr<AudioStreamPacket> packet);
    AudioService& GetAudioService() { return audio_service_; }
    void Schedule(std::function<void()> f) { tasks.push_back(std::move(f)); }
    void Drain() {
        auto pending = std::move(tasks);
        tasks.clear();
        for (auto& f : pending)
            f();
    }
};
class Assets {
public:
    std::vector<uint8_t> tone;
    static Assets& GetInstance() {
        static Assets a;
        return a;
    }
    bool GetAssetData(const char*, void*& p, size_t& n) {
        p = tone.data();
        n = tone.size();
        return n > 0;
    }
};
class CtrlClient {
public:
    bool online = false, full = false;
    uint32_t epoch = 1;
    std::vector<std::string> sent;
    static CtrlClient& GetInstance() {
        static CtrlClient c;
        return c;
    }
    bool connected() const { return online; }
    uint32_t connection_epoch() const { return epoch; }
    bool SendText(const char* text, uint32_t expected) {
        if (!online || full || epoch != expected)
            return false;
        sent.emplace_back(text);
        return true;
    }
};
