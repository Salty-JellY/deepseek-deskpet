#include "ctrl_client.h"

#include <esp_app_desc.h>
#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_timer.h>

#include <algorithm>
#include <climits>
#include <cstdio>
#include <cstring>
#include <iterator>
#include <new>
#include <string>

#include "backend_config.h"
#include "offline_cache.h"
#include "alarm_controller.h"
#include "board.h"
#include "cJSON.h"
#include "network_interface.h"
#include "system_info.h"
#include "web_socket.h"

namespace {
constexpr const char* TAG = "CtrlClient";
constexpr uint32_t kPingMs = 20000;
constexpr uint32_t kPongTimeoutMs = 30000;
constexpr uint32_t kRetryMs[] = {1000, 2000, 4000, 8000, 15000, 30000};
constexpr int kConnectId = 1;  // 0 被音频通道占用。

uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

uint32_t Remaining(uint32_t since, uint32_t interval) {
    const uint32_t elapsed = NowMs() - since;
    return elapsed >= interval ? 0 : interval - elapsed;
}

std::string BuildUri() {
    return backend_config::ControlUri(SystemInfo::GetMacAddress());
}
}  // namespace

// 上游 WebSocket::Close 只发送关闭帧；析构在握手失败/被动关闭时也未先等待 TCP
// 接收任务。通过这个局部网络视图保留非拥有的 transport 指针，统一先 Disconnect
// （当前 EspTcp 实现会等待接收任务退出），再析构 WebSocket。不改上游文件。
class CtrlConnection final : public NetworkInterface {
public:
    explicit CtrlConnection(NetworkInterface& network)
        : socket(this, kConnectId), network_(network) {}
    ~CtrlConnection() override {
        if (transport_ != nullptr) {
            transport_->Disconnect();
        }
    }
    std::unique_ptr<Tcp> CreateTcp(int id) override {
        auto tcp = network_.CreateTcp(id);
        transport_ = tcp.get();
        return tcp;
    }
    std::unique_ptr<Tcp> CreateSsl(int id) override {
        auto tcp = network_.CreateSsl(id);
        transport_ = tcp.get();
        return tcp;
    }
    std::unique_ptr<Http> CreateHttp(int) override { return nullptr; }
    std::unique_ptr<Udp> CreateUdp(int) override { return nullptr; }
    std::unique_ptr<Mqtt> CreateMqtt(int) override { return nullptr; }
    std::unique_ptr<WebSocket> CreateWebSocket(int) override { return nullptr; }

    WebSocket socket;

private:
    NetworkInterface& network_;
    Tcp* transport_ = nullptr;  // socket 拥有；其析构前先等待接收任务退出。
};

CtrlClient& CtrlClient::GetInstance() {
    static CtrlClient instance;
    return instance;
}

void CtrlClient::Wake() {
    if (auto task = task_.load()) {
        xTaskNotifyGive(task);
    }
}

void CtrlClient::Start() {
    running_ = true;
    bool expected = false;
    if (task_created_.compare_exchange_strong(expected, true)) {
        queue_ = xQueueCreateStatic(kQueueLength, sizeof(Outgoing), queue_buffer_, &queue_storage_);
        if (queue_ == nullptr) {
            task_created_ = false;
            running_ = false;
            ESP_LOGE(TAG, "cannot create static send queue");
            return;
        }
        auto task = xTaskCreateStatic(TaskEntry, "ctrl_owner", kStackBytes, this, 2, stack_,
                                      &task_storage_);
        task_.store(task);
        if (task == nullptr) {
            task_created_ = false;
            running_ = false;
            ESP_LOGE(TAG, "cannot create static owner task");
            return;
        }
    }
    Wake();
}

void CtrlClient::Stop() {
    running_ = false;
    ready_ = false;
    stop_requested_ = true;  // 快速 Stop→Start 也必须先回收旧连接。
    Wake();
}

bool CtrlClient::IsCurrent(uint32_t generation) const {
    return running_ && !stop_requested_ && generation_.load() == generation;
}

void CtrlClient::TaskEntry(void* arg) { static_cast<CtrlClient*>(arg)->Run(); }

void CtrlClient::LogMemory(const char* phase) const {
    ESP_LOGI(TAG, "%s gen=%lu internal_free=%u internal_largest=%u stack_min=%u", phase,
             static_cast<unsigned long>(generation_.load()),
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)),
             static_cast<unsigned>(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL)),
             static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
}

void CtrlClient::Cleanup() {
    ready_ = false;
    awaiting_pong_ = false;
    ++generation_;  // 先使旧回调和队列条目失效，再等待接收任务退出。
    delete connection_;
    connection_ = nullptr;
    xQueueReset(queue_);
    LogMemory("released");
}

bool CtrlClient::Connect() {
    if (!running_ || stop_requested_) {
        return false;
    }
    const auto uri = BuildUri();
    if (uri.empty()) {
        ESP_LOGW(TAG, "backend URL unavailable; correct config AP URL and restart");
        return false;
    }
    auto* network = Board::GetInstance().GetNetwork();
    if (network == nullptr) {
        ESP_LOGW(TAG, "network not ready");
        return false;
    }
    connection_ = new (std::nothrow) CtrlConnection(*network);
    if (connection_ == nullptr) {
        ESP_LOGW(TAG, "cannot allocate control connection");
        return false;
    }
    const auto generation = ++generation_;
    connection_->socket.OnDisconnected([this, generation]() {
        if (IsCurrent(generation)) {
            ready_ = false;
            lost_generation_ = generation;
            Wake();
        }
    });
    connection_->socket.OnData([this, generation](const char* data, size_t len, bool binary) {
        if (!binary && IsCurrent(generation)) {
            HandleText(generation, data, len);
        }
    });
    connection_->socket.OnError([this, generation](const NetworkError& err) {
        if (IsCurrent(generation)) {
            ESP_LOGW(TAG, "socket error gen=%lu: %s", static_cast<unsigned long>(generation),
                     err.Message());
            ready_ = false;
            lost_generation_ = generation;
            Wake();
        }
    });
    ESP_LOGI(TAG, "connecting gen=%lu", static_cast<unsigned long>(generation));
    const auto result = connection_->socket.Connect(uri.c_str());
    if (!result.has_value()) {
        ESP_LOGW(TAG, "connect failed: %s", result.error().Message());
        return false;
    }
    // Connect 已返回才发 hello；不在 OnConnected 回调/esp_timer 里发送。
    if (!IsCurrent(generation) || lost_generation_.load() == generation || !SendHello()) {
        return false;
    }
    last_pong_ms_ = NowMs();
    ready_ = true;
    LogMemory("hello sent");
    return true;
}

void CtrlClient::Run() {
    uint32_t retry_since = NowMs();
    uint32_t retry_wait = 0;
    uint32_t last_ping = NowMs();
    size_t retry_step = 0;
    LogMemory("owner started");
    while (true) {
        if (stop_requested_.exchange(false) || !running_) {
            if (connection_ != nullptr) {
                Cleanup();
            }
            retry_wait = 0;
            retry_step = 0;
            if (!running_) {
                ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
                continue;
            }
        }
        if (connection_ != nullptr && (!ready_ || lost_generation_.load() == generation_.load() ||
                                       Remaining(last_pong_ms_, kPongTimeoutMs) == 0)) {
            ESP_LOGW(TAG, "connection lost or pong timeout gen=%lu",
                     static_cast<unsigned long>(generation_.load()));
            Cleanup();
            retry_since = NowMs();
            retry_wait = kRetryMs[retry_step];
            retry_step = std::min(retry_step + 1, std::size(kRetryMs) - 1);
            ESP_LOGI(TAG, "retry in %lu ms", static_cast<unsigned long>(retry_wait));
        }
        if (connection_ == nullptr && Remaining(retry_since, retry_wait) == 0) {
            if (!Connect()) {
                Cleanup();
                retry_since = NowMs();
                retry_wait = kRetryMs[retry_step];
                retry_step = std::min(retry_step + 1, std::size(kRetryMs) - 1);
                ESP_LOGI(TAG, "retry in %lu ms", static_cast<unsigned long>(retry_wait));
            } else {
                retry_step = 0;
                last_ping = NowMs() - kPingMs;  // hello 后立即验证 pong，此后每 20s。
            }
        }
        if (connected()) {
            if (Remaining(last_ping, kPingMs) == 0) {
                last_ping = NowMs();
                if (!SendPing()) {
                    ready_ = false;
                }
            }
            Outgoing message;
            for (size_t count = 0; count < kQueueLength && connected(); ++count) {
                if (xQueueReceive(queue_, &message, 0) != pdTRUE) {
                    break;
                }
                if (message.generation == generation_.load() &&
                    !connection_->socket.Send(message.text, std::strlen(message.text), false)) {
                    ESP_LOGW(TAG, "queued send failed; discarding connection queue");
                    ready_ = false;
                }
            }
        }
        const int cache_write = dafeiyu::OfflineCache::Get().Flush(NowMs());
        if (cache_write != 0) {
            ESP_LOGI(TAG, "display cache flush: %s", cache_write > 0 ? "saved" : "failed; retry >=60s");
        }
        uint32_t wait_ms = 1000;
        if (connection_ == nullptr) {
            wait_ms = std::min(wait_ms, Remaining(retry_since, retry_wait));
        } else if (!ready_) {
            wait_ms = 0;
        } else {
            wait_ms = std::min(
                {wait_ms, Remaining(last_ping, kPingMs), Remaining(last_pong_ms_, kPongTimeoutMs)});
        }
        ulTaskNotifyTake(pdTRUE, std::max<TickType_t>(1, pdMS_TO_TICKS(wait_ms)));
    }
}

bool CtrlClient::SendHello() {
    cJSON* root = cJSON_CreateObject();
    if (root == nullptr) {
        return false;
    }
    const bool fields_ok =
        cJSON_AddStringToObject(root, "type", "hello") &&
        cJSON_AddStringToObject(root, "fw", esp_app_get_description()->version) &&
        cJSON_AddStringToObject(root, "board", "esp32-s3-touch-amoled-2.16") &&
        cJSON_AddStringToObject(root, "tz", "Asia/Shanghai");
    cJSON* caps = cJSON_AddArrayToObject(root, "caps");
    if (!fields_ok || caps == nullptr) {
        cJSON_Delete(root);
        return false;
    }
    for (const char* cap : {"todo", "weather", "calendar", "alarm", "ptt"}) {
        cJSON* item = cJSON_CreateString(cap);
        if (!cJSON_AddItemToArray(caps, item)) {
            cJSON_Delete(item);
            cJSON_Delete(root);
            return false;
        }
    }
    if (dafeiyu::AlarmController::GetInstance().Ready()) {
        cJSON_AddItemToArray(caps, cJSON_CreateString("alarm.v1"));
    }
    char* text = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (text == nullptr) {
        return false;
    }
    const bool ok = connection_->socket.Send(text, std::strlen(text), false);
    cJSON_free(text);
    return ok;
}

bool CtrlClient::SendPing() {
    char buf[64];
    const auto seq = ++ping_seq_;
    awaiting_pong_ = true;  // Send 期间也可能收到快速 pong。
    std::snprintf(buf, sizeof(buf), "{\"type\":\"ping\",\"ts\":%lu}",
                  static_cast<unsigned long>(seq));
    return connection_->socket.Send(buf, std::strlen(buf), false);
}

bool CtrlClient::SendText(const char* json, uint32_t expected_generation) {
    const auto generation = generation_.load();
    if (!connected() || json == nullptr || (expected_generation && expected_generation != generation)) {
        return false;
    }
    Outgoing message{};
    const size_t len = strnlen(json, sizeof(message.text));
    if (len == 0 || len >= sizeof(message.text)) {
        ESP_LOGW(TAG, "send rejected: invalid length");
        return false;
    }
    message.generation = generation;
    std::memcpy(message.text, json, len);
    if (!connected() || generation_.load() != generation) {
        return false;
    }
    if (xQueueSend(queue_, &message, 0) != pdTRUE) {
        ESP_LOGW(TAG, "send rejected: queue full");
        return false;
    }
    Wake();
    return true;
}

void CtrlClient::ReportState(int battery, bool charging, int rssi, const char* screen) {
    if (!connected()) {
        return;
    }
    cJSON* root = cJSON_CreateObject();
    if (root == nullptr) {
        return;
    }
    cJSON_AddStringToObject(root, "type", "state");
    cJSON_AddNumberToObject(root, "battery", battery);
    cJSON_AddBoolToObject(root, "charging", charging);
    cJSON_AddNumberToObject(root, "rssi", rssi);
    if (screen != nullptr) {
        cJSON_AddStringToObject(root, "screen", screen);
    }
    char* text = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (text != nullptr) {
        SendText(text);
        cJSON_free(text);
    }
}

void CtrlClient::HandleText(uint32_t generation, const char* data, size_t len) {
    if (data == nullptr || len == 0 || len > INT_MAX) {
        return;
    }
    cJSON* root = cJSON_ParseWithLength(data, len);
    const cJSON* type = cJSON_GetObjectItemCaseSensitive(root, "type");
    const bool pong = cJSON_IsString(type) && std::strcmp(type->valuestring, "pong") == 0;
    if (pong) {
        const cJSON* ts = cJSON_GetObjectItemCaseSensitive(root, "ts");
        if (IsCurrent(generation) && cJSON_IsNumber(ts) && ts->valuedouble == ping_seq_.load() &&
            awaiting_pong_) {
            last_pong_ms_ = NowMs();
            awaiting_pong_ = false;
        }
    }
    const bool alarm = cJSON_IsString(type) && std::strcmp(type->valuestring, "alarm.sync") == 0;
    if (alarm && IsCurrent(generation)) {
        dafeiyu::AlarmController::GetInstance().Submit(data, len, generation);
    }
    cJSON_Delete(root);
    if (!pong && !alarm && IsCurrent(generation)) {
        if (auto callback = callback_.load()) {
            callback(data, static_cast<int>(len));
        }
    }
}
