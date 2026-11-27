#include "cJSON.h"
#include "ctrl_client.h"
#include "alarm_controller.h"
#include "fake_platform.h"
#include "backend_config.h"
#include "settings.h"

#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdarg>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <iostream>
#include <mutex>
#include <thread>

namespace dafeiyu {
int alarm_submissions = 0;
AlarmController& AlarmController::GetInstance() { static AlarmController instance; return instance; }
bool AlarmController::Ready() const { return false; }
bool AlarmController::Submit(const char*,size_t,uint32_t) { ++alarm_submissions; return true; }
}
#include <vector>

using namespace std::chrono_literals;
struct FakeTask {
    std::mutex mutex;
    std::condition_variable cv;
    unsigned wakes = 0;
};
struct FakeQueue {
    std::mutex mutex;
    std::deque<std::vector<char>> items;
    size_t capacity;
    size_t item_size;
};
struct Environment {
    std::mutex mutex;
    std::condition_variable cv;
    std::atomic<uint64_t> now_ms{0};
    std::atomic<bool> network_ready{false}, fail_connect{true}, auto_pong{true};
    std::atomic<bool> block_connect{false}, connect_entered{false};
    std::atomic<bool> block_send{false}, send_entered{false}, fail_send{false};
    std::atomic<int> attempts{0}, live{0}, made{0}, destroyed{0}, tasks{0}, queues{0}, retries{0};
    std::atomic<int> forwarded{0}, ping_count{0}, todo_sends{0};
    std::atomic<bool> ping_delivered{false};
    std::thread::id owner;
    FakeTask* task = nullptr;
    std::function<void()> disconnect;
    std::function<void(const char*, size_t, bool)> data;
    std::vector<uint64_t> attempt_times;
    std::vector<std::string> messages;
};
// Deliberately process-lifetime storage: production worker also persists after Stop.
auto* env = new Environment;
thread_local FakeTask* current_task = nullptr;

void Wait(const char* reason, const std::function<bool()>& predicate) {
    const auto deadline = std::chrono::steady_clock::now() + 3s;
    while (!predicate()) {
        if (std::chrono::steady_clock::now() > deadline) {
            std::cerr << "timed out: " << reason << std::endl;
            std::_Exit(2);
        }
        std::this_thread::sleep_for(1ms);
    }
}
void FakeLog(const char* format, ...) {
    char buffer[256];
    va_list args;
    va_start(args, format);
    std::vsnprintf(buffer, sizeof(buffer), format, args);
    va_end(args);
    std::puts(buffer);
    if (std::strncmp(buffer, "retry in ", 9) == 0) {
        ++env->retries;
    }
}
TaskHandle_t xTaskCreateStatic(void (*entry)(void*), const char*, uint32_t bytes, void* arg,
                               unsigned, StackType_t*, StaticTask_t*) {
    assert(bytes == 4096);
    ++env->tasks;
    auto* task = new FakeTask;
    env->task = task;
    std::thread([=]() {
        current_task = task;
        env->owner = std::this_thread::get_id();
        entry(arg);
    }).detach();
    return task;
}
void xTaskNotifyGive(TaskHandle_t task) {
    std::lock_guard<std::mutex> guard(task->mutex);
    ++task->wakes;
    task->cv.notify_one();
}
uint32_t ulTaskNotifyTake(int, TickType_t ticks) {
    std::unique_lock<std::mutex> guard(current_task->mutex);
    if (ticks == portMAX_DELAY) {
        current_task->cv.wait(guard, []() { return current_task->wakes != 0; });
    } else {
        current_task->cv.wait_for(guard, 10ms, []() { return current_task->wakes != 0; });
    }
    const auto wakes = current_task->wakes;
    current_task->wakes = 0;
    return wakes;
}
UBaseType_t uxTaskGetStackHighWaterMark(TaskHandle_t) { return 2048; }
QueueHandle_t xQueueCreateStatic(size_t count, size_t size, uint8_t*, StaticQueue_t*) {
    ++env->queues;
    auto* queue = new FakeQueue;
    queue->capacity = count;
    queue->item_size = size;
    return queue;
}
int xQueueSend(QueueHandle_t queue, const void* item, TickType_t) {
    std::lock_guard<std::mutex> guard(queue->mutex);
    if (queue->items.size() == queue->capacity)
        return pdFALSE;
    const auto* bytes = static_cast<const char*>(item);
    queue->items.emplace_back(bytes, bytes + queue->item_size);
    return pdTRUE;
}
int xQueueReceive(QueueHandle_t queue, void* item, TickType_t) {
    std::lock_guard<std::mutex> guard(queue->mutex);
    if (queue->items.empty())
        return pdFALSE;
    std::memcpy(item, queue->items.front().data(), queue->item_size);
    queue->items.pop_front();
    return pdTRUE;
}
int xQueueReset(QueueHandle_t queue) {
    std::lock_guard<std::mutex> guard(queue->mutex);
    queue->items.clear();
    return pdTRUE;
}
int64_t esp_timer_get_time() { return env->now_ms.load() * 1000; }
void Advance(uint32_t ms) {
    env->now_ms += ms;
    xTaskNotifyGive(env->task);
}

class FakeTcp final : public Tcp {
public:
    bool stopped = false;
    void Disconnect() override {
        assert(std::this_thread::get_id() == env->owner);
        stopped = true;
        // Also exercise a synchronous disconnection callback during cleanup.
        std::function<void()> callback;
        {
            std::lock_guard<std::mutex> guard(env->mutex);
            callback = env->disconnect;
        }
        if (callback)
            callback();
    }
};
class FakeNetwork final : public NetworkInterface {
public:
    std::unique_ptr<Tcp> CreateTcp(int id) override {
        assert(id == 1);
        return std::make_unique<FakeTcp>();
    }
    std::unique_ptr<Tcp> CreateSsl(int id) override { return CreateTcp(id); }
    std::unique_ptr<Http> CreateHttp(int) override { return nullptr; }
    std::unique_ptr<Udp> CreateUdp(int) override { return nullptr; }
    std::unique_ptr<Mqtt> CreateMqtt(int) override { return nullptr; }
    std::unique_ptr<WebSocket> CreateWebSocket(int) override { std::abort(); }
};
NetworkInterface* Board::GetNetwork() {
    static FakeNetwork network;
    return env->network_ready ? &network : nullptr;
}
WebSocket::WebSocket(NetworkInterface* net, int id) : network(net) {
    assert(id == 1 && std::this_thread::get_id() == env->owner);
    ++env->made;
    assert(++env->live == 1);
}
WebSocket::~WebSocket() {
    assert(std::this_thread::get_id() == env->owner);
    assert(tcp && static_cast<FakeTcp*>(tcp.get())->stopped);
    ++env->destroyed;
    --env->live;
}
FakeResult WebSocket::Connect(const char* uri) {
    assert(std::this_thread::get_id() == env->owner);
    assert(std::string(uri) == "wss://deskpet.test:9443/api/v1/device/ctrl?device_id=00:11:22:33:44:55");
    tcp = network->CreateTcp(1);
    {
        std::unique_lock<std::mutex> guard(env->mutex);
        env->disconnect = disconnected;
        env->data = data;
        env->attempt_times.push_back(env->now_ms);
        env->messages.clear();
        env->ping_delivered = false;
        ++env->attempts;
        env->connect_entered = true;
        env->cv.wait(guard, []() { return !env->block_connect; });
    }
    return {!env->fail_connect};
}
bool WebSocket::Send(const void* bytes, size_t len, bool binary) {
    assert(!binary && std::this_thread::get_id() == env->owner);
    const std::string text(static_cast<const char*>(bytes), len);
    cJSON* json = cJSON_Parse(text.c_str());
    assert(json != nullptr);
    const std::string type = cJSON_GetObjectItem(json, "type")->valuestring;
    const cJSON* ts = cJSON_GetObjectItem(json, "ts");
    const auto seq = ts ? ts->valuedouble : 0;
    cJSON_Delete(json);
    {
        std::unique_lock<std::mutex> guard(env->mutex);
        assert(!env->messages.empty() || type == "hello");
        env->messages.push_back(text);
        if (type == "todo.set") {
            ++env->todo_sends;
            env->send_entered = true;
            env->cv.wait(guard, []() { return !env->block_send; });
        }
    }
    if (env->fail_send)
        return false;
    if (type == "ping") {
        if (env->auto_pong) {
            char pong[64];
            std::snprintf(pong, sizeof(pong), "{\"type\":\"pong\",\"ts\":%.0f}", seq);
            data(pong, std::strlen(pong), false);
        }
        ++env->ping_count;
        env->ping_delivered = true;
    }
    return true;
}
std::function<void()> DisconnectCallback() {
    std::lock_guard<std::mutex> guard(env->mutex);
    return env->disconnect;
}
std::function<void(const char*, size_t, bool)> DataCallback() {
    std::lock_guard<std::mutex> guard(env->mutex);
    return env->data;
}
void Emit(const std::string& text) { DataCallback()(text.data(), text.size(), false); }
void ReleaseBlocks() {
    std::lock_guard<std::mutex> guard(env->mutex);
    env->block_connect = false;
    env->block_send = false;
    env->cv.notify_all();
}
void Connected(CtrlClient& client) {
    Wait("hello and ping", [&]() {
        std::lock_guard<std::mutex> guard(env->mutex);
        return client.connected() && env->messages.size() >= 2 && env->ping_delivered;
    });
}
void Stopped(CtrlClient& client) {
    client.Stop();
    Wait("owner cleanup", []() { return env->live == 0; });
    assert(!client.connected() && !client.SendText("{}"));
}
int main(int argc, char**) {
    fake_settings::url = argc > 1 ? "http://invalid.example/wrong/" : "https://deskpet.test:9443/xiaozhi/ota/";
    backend_config::Ensure();
    auto& client = CtrlClient::GetInstance();
    client.SetCallback([](const char*, int) { ++env->forwarded; });
    assert(!client.SendText("{}"));
    if (argc > 1) {
        env->network_ready = true;
        client.Start();
        Wait("invalid backend retry", []() { return env->retries >= 1; });
        assert(env->attempts == 0 && env->made == 0 && env->live == 0);
        assert(fake_settings::url == "http://invalid.example/wrong/");
        Stopped(client);
        std::cout << "invalid backend rejected without socket allocation" << std::endl;
        std::_Exit(0);
    }
    client.Start();
    Wait("initial unavailable network", []() { return env->retries == 1; });
    assert(env->attempts == 0);
    env->network_ready = true;
    const uint32_t delays[] = {1000, 2000, 4000, 8000, 15000, 30000, 30000};
    for (int i = 0; i < 7; ++i) {
        Advance(delays[i] - 1);
        std::this_thread::sleep_for(15ms);
        assert(env->attempts == i);
        Advance(1);
        Wait("bounded exponential retry", [i]() { return env->retries == i + 2; });
        assert(env->attempts == i + 1 && env->live == 0);
    }
    env->fail_connect = false;
    Advance(30000);
    Connected(client);
    auto stale_disconnect = DisconnectCallback();
    auto stale_data = DataCallback();
    // Retry after a stable connection starts again at one second.
    int retries = env->retries;
    stale_disconnect();
    Wait("passive cleanup", [=]() { return env->retries == retries + 1; });
    assert(env->live == 0);
    Advance(1000);
    Connected(client);
    stale_disconnect();
    const auto old_forwarded = env->forwarded.load();
    const char* update = "{\"type\":\"ui.prompt\",\"text\":\"fresh\"}";
    stale_data(update, std::strlen(update), false);
    assert(client.connected() && env->forwarded == old_forwarded);
    Emit(update);
    assert(env->forwarded == old_forwarded + 1);
    Emit("malformed");
    assert(env->forwarded == old_forwarded + 2);
    Emit("{\"type\":\"alarm.sync\",\"version\":2,\"items\":[]}");
    assert(dafeiyu::alarm_submissions == 1 && env->forwarded == old_forwarded + 2);
    assert(!client.SendText("{\"type\":\"ack\"}", client.connection_epoch() + 1));
    // Bounded, nonblocking enqueue while the owner is held in a network Send.
    assert(!client.SendText(nullptr) && !client.SendText("") &&
           !client.SendText(std::string(256, 'x').c_str()));
    env->block_send = true;
    assert(client.SendText("{\"type\":\"todo.set\",\"id\":1,\"done\":true}"));
    Wait("owner in blocked send", []() { return env->send_entered.load(); });
    for (int i = 0; i < 4; ++i)
        assert(client.SendText("{\"type\":\"todo.set\",\"id\":2,\"done\":true}"));
    assert(!client.SendText("{\"type\":\"todo.set\"}"));
    client.Stop();
    ReleaseBlocks();
    Wait("stop discards pending sends", []() { return env->live == 0; });
    client.Start();
    Connected(client);
    assert(env->todo_sends == 1 && env->tasks == 1 && env->queues == 1);
    // Application messages and a fabricated/old pong do not extend liveness.
    env->auto_pong = false;
    const int attempts = env->attempts;
    retries = env->retries;
    Advance(20000);
    Wait("second ping", []() { return env->ping_count >= 4; });
    Emit("{\"type\":\"pong\",\"ts\":-1}");
    Emit(update);
    Advance(9999);
    std::this_thread::sleep_for(15ms);
    assert(client.connected());
    Advance(1);
    Wait("30s pong timeout", [=]() { return env->retries == retries + 1; });
    assert(env->attempts == attempts && !client.connected());
    env->auto_pong = true;
    Advance(1000);
    Connected(client);
    // Send failure recycles the socket and never replays the failed intent.
    env->fail_send = true;
    retries = env->retries;
    assert(client.SendText("{\"type\":\"todo.set\",\"id\":3,\"done\":true}"));
    Wait("send failure cleanup", [=]() { return env->retries == retries + 1; });
    env->fail_send = false;
    Advance(1000);
    Connected(client);
    assert(env->todo_sends == 2);
    // Repeated passive loss leaves exactly one socket and one persistent worker/queue.
    for (int i = 0; i < 20; ++i) {
        retries = env->retries;
        DisconnectCallback()();
        Wait("reconnect stress cleanup", [=]() { return env->retries == retries + 1; });
        assert(env->made == env->destroyed);
        Advance(1000);
        Connected(client);
        assert(env->live == 1 && env->tasks == 1 && env->queues == 1);
    }
    Stopped(client);
    const auto stopped_attempts = env->attempts.load();
    Advance(120000);
    std::this_thread::sleep_for(20ms);
    assert(env->attempts == stopped_attempts);
    // Stop during a blocked Connect must return promptly and suppress hello/retry.
    env->block_connect = true;
    env->connect_entered = false;
    client.Start();
    Wait("blocked connect", []() { return env->connect_entered.load(); });
    client.Stop();
    assert(!client.connected());
    ReleaseBlocks();
    Wait("stop during connect cleanup", []() { return env->live == 0; });
    {
        std::lock_guard<std::mutex> guard(env->mutex);
        assert(env->messages.empty());
    }
    // Fast Stop/Start must retire the old connection, even if the request coalesces.
    client.Start();
    Connected(client);
    const auto previous = env->made.load();
    client.Stop();
    client.Start();
    Wait("fast restart", [&]() { return env->made > previous && client.connected(); });
    Stopped(client);
    assert(env->made == env->destroyed && env->tasks == 1 && env->queues == 1);
    std::cout << "control lifecycle checks passed" << std::endl;
    std::fflush(stdout);
    std::_Exit(0);
}
