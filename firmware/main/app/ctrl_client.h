// 常连控制通道（ADR-002 / ADR-010）；网络操作只在固定的所有者任务中执行。
#ifndef DAFEIYU_CTRL_CLIENT_H
#define DAFEIYU_CTRL_CLIENT_H

#include <atomic>
#include <cstddef>
#include <cstdint>

#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>

using CtrlMessageCallback = void (*)(const char* json, int len);
class CtrlConnection;

class CtrlClient {
public:
    static CtrlClient& GetInstance();

    void Start();
    // 异步请求停止；正在进行的底层 Connect/Send 返回后，由所有者任务完成回收。
    void Stop();
    void SetCallback(CtrlMessageCallback cb) { callback_.store(cb); }
    bool connected() const { return running_ && !stop_requested_ && ready_; }
    void ReportState(int battery, bool charging, int rssi, const char* screen);

    // true 仅表示已入队，不代表送达或后端确认。断线、队满、长度 >=256 均返回 false。
    // 断线清空队列，不跨连接重放旧操作。
    bool SendText(const char* json, uint32_t expected_generation = 0);
    uint32_t connection_epoch() const { return generation_.load(); }

private:
    CtrlClient() = default;
    CtrlClient(const CtrlClient&) = delete;
    CtrlClient& operator=(const CtrlClient&) = delete;

    static constexpr size_t kStackBytes = 4096;
    static constexpr size_t kQueueLength = 4;
    struct Outgoing {
        uint32_t generation;
        char text[256];
    };
    static void TaskEntry(void* arg);
    void Run();
    void Wake();
    bool IsCurrent(uint32_t generation) const;
    bool Connect();
    void Cleanup();
    bool SendHello();
    bool SendPing();
    void HandleText(uint32_t generation, const char* data, size_t len);
    void LogMemory(const char* phase) const;

    // 生命周期固定：Start 首次创建，Stop 后保留休眠，不因重连重复分配任务/队列。
    StaticTask_t task_storage_{};
    StackType_t stack_[kStackBytes / sizeof(StackType_t)]{};
    StaticQueue_t queue_storage_{};
    uint8_t queue_buffer_[kQueueLength * sizeof(Outgoing)]{};
    QueueHandle_t queue_ = nullptr;
    std::atomic<TaskHandle_t> task_{nullptr};
    std::atomic<bool> task_created_{false};
    std::atomic<bool> running_{false};
    std::atomic<bool> stop_requested_{false};
    std::atomic<bool> ready_{false};
    std::atomic<uint32_t> generation_{0};
    std::atomic<uint32_t> lost_generation_{0};
    std::atomic<uint32_t> ping_seq_{0};
    std::atomic<uint32_t> last_pong_ms_{0};
    std::atomic<bool> awaiting_pong_{false};
    std::atomic<CtrlMessageCallback> callback_{nullptr};
    CtrlConnection* connection_ = nullptr;  // 只由所有者任务访问。
};

#endif  // DAFEIYU_CTRL_CLIENT_H
