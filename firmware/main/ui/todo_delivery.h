// ADR-022: a single in-flight UI intent; ui.todo remains the authority.
#pragma once

#include <cstdint>

namespace dafeiyu {

class TodoDelivery {
public:
    static constexpr int kItems = 24;
    static constexpr uint32_t kTimeoutMs = 3000;
    enum class Receipt { None, Confirmed, Different };

    bool Ready(bool connected, uint32_t epoch) const {
        return connected && snapshot_seen_ && snapshot_epoch_ == epoch && !waiting_;
    }
    void Begin(int id, bool desired, int original_open, uint32_t epoch, uint32_t now) {
        id_ = id;
        desired_ = desired;
        before_open_ = original_open;
        epoch_ = epoch;
        started_ = now;
        waiting_ = true;
    }
    // At disconnect/timeout only the cached server state is restored. Never resend here.
    bool Expire(bool connected, uint32_t epoch, uint32_t now) {
        if (!waiting_ || (connected && epoch == epoch_ && now - started_ < kTimeoutMs))
            return false;
        waiting_ = false;
        return true;
    }
    Receipt Snapshot(uint32_t epoch, bool found, bool actual) {
        snapshot_epoch_ = epoch;
        snapshot_seen_ = true;
        if (!waiting_)
            return Receipt::None;
        waiting_ = false;
        return epoch == epoch_ && found && actual == desired_ ? Receipt::Confirmed
                                                              : Receipt::Different;
    }
    void Remember(int index, bool done) {
        if (index >= 0 && index < kItems) {
            const uint32_t bit = uint32_t{1} << index;
            if (done)
                server_done_ |= bit;
            else
                server_done_ &= ~bit;
        }
    }
    bool confirmed(int index) const { return (server_done_ & (uint32_t{1} << index)) != 0; }
    bool waiting() const { return waiting_; }
    int id() const { return id_; }
    bool desired() const { return desired_; }
    int before_open() const { return before_open_; }

private:
    uint32_t server_done_ = 0;
    uint32_t snapshot_epoch_ = 0, epoch_ = 0, started_ = 0;
    int id_ = 0, before_open_ = -1;
    bool desired_ = false, waiting_ = false, snapshot_seen_ = false;
};

static_assert(sizeof(TodoDelivery) <= 64,
              "ADR-022 todo delivery must stay within the agreed budget");

}  // namespace dafeiyu
