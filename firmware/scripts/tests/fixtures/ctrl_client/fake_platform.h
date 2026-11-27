#pragma once

// Host-only deterministic FreeRTOS/network boundary for the actual ctrl_client.cc.
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <memory>
#include <string>

using TickType_t = uint32_t;
using StackType_t = uint8_t;
using UBaseType_t = unsigned;
struct StaticTask_t {};
struct StaticQueue_t {};
struct FakeTask;
struct FakeQueue;
using TaskHandle_t = FakeTask*;
using QueueHandle_t = FakeQueue*;
constexpr int pdTRUE = 1;
constexpr int pdFALSE = 0;
constexpr TickType_t portMAX_DELAY = UINT32_MAX;
#define pdMS_TO_TICKS(ms) (ms)
TaskHandle_t xTaskCreateStatic(void (*entry)(void*), const char*, uint32_t, void*, unsigned,
                               StackType_t*, StaticTask_t*);
void xTaskNotifyGive(TaskHandle_t);
uint32_t ulTaskNotifyTake(int, TickType_t);
UBaseType_t uxTaskGetStackHighWaterMark(TaskHandle_t);
QueueHandle_t xQueueCreateStatic(size_t, size_t, uint8_t*, StaticQueue_t*);
int xQueueSend(QueueHandle_t, const void*, TickType_t);
int xQueueReceive(QueueHandle_t, void*, TickType_t);
int xQueueReset(QueueHandle_t);

int64_t esp_timer_get_time();
constexpr int MALLOC_CAP_INTERNAL = 1;
inline size_t heap_caps_get_free_size(int) { return 123456; }
inline size_t heap_caps_get_largest_free_block(int) { return 65432; }
struct esp_app_desc_t {
    const char* version = "host-test";
};
inline const esp_app_desc_t* esp_app_get_description() {
    static esp_app_desc_t desc;
    return &desc;
}
void FakeLog(const char* format, ...);
#define ESP_LOGI(tag, ...)    \
    do {                      \
        (void)(tag);          \
        FakeLog(__VA_ARGS__); \
    } while (0)
#define ESP_LOGW(tag, ...) ESP_LOGI(tag, __VA_ARGS__)
#define ESP_LOGE(tag, ...) ESP_LOGI(tag, __VA_ARGS__)

struct NetworkError {
    const char* Message() const { return "injected failure"; }
};
struct FakeResult {
    bool success;
    bool has_value() const { return success; }
    NetworkError error() const { return {}; }
};
class Tcp {
public:
    virtual ~Tcp() = default;
    virtual void Disconnect() = 0;
};
class Http {};
class Udp {};
class Mqtt {};
class WebSocket;
class NetworkInterface {
public:
    virtual ~NetworkInterface() = default;
    virtual std::unique_ptr<Tcp> CreateTcp(int) = 0;
    virtual std::unique_ptr<Tcp> CreateSsl(int) = 0;
    virtual std::unique_ptr<Http> CreateHttp(int) = 0;
    virtual std::unique_ptr<Udp> CreateUdp(int) = 0;
    virtual std::unique_ptr<Mqtt> CreateMqtt(int) = 0;
    virtual std::unique_ptr<WebSocket> CreateWebSocket(int) = 0;
};
class WebSocket {
public:
    WebSocket(NetworkInterface*, int);
    ~WebSocket();
    FakeResult Connect(const char*);
    bool Send(const void*, size_t, bool);
    void OnDisconnected(std::function<void()> cb) { disconnected = std::move(cb); }
    void OnData(std::function<void(const char*, size_t, bool)> cb) { data = std::move(cb); }
    void OnError(std::function<void(const NetworkError&)> cb) { error = std::move(cb); }
    NetworkInterface* network;
    std::unique_ptr<Tcp> tcp;
    std::function<void()> disconnected;
    std::function<void(const char*, size_t, bool)> data;
    std::function<void(const NetworkError&)> error;
};
class Board {
public:
    static Board& GetInstance() {
        static Board board;
        return board;
    }
    NetworkInterface* GetNetwork();
};
struct SystemInfo {
    static std::string GetMacAddress() { return "00:11:22:33:44:55"; }
};
