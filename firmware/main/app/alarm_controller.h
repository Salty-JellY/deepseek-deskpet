#pragma once
#include <atomic>
#include <cstddef>
#include <cstdint>

namespace dafeiyu {
class AlarmController {
public:
    static AlarmController& GetInstance();
    void Start();
    bool Ready() const;
    bool Submit(const char* data, size_t size, uint32_t connection);
    bool Input();
    bool Banner(char* label, size_t size, int64_t& scheduled);

private:
    struct State;
    std::atomic<State*> state_{nullptr};
};
}  // namespace dafeiyu
