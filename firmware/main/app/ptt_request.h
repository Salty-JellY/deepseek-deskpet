#ifndef DAFEIYU_PTT_REQUEST_H
#define DAFEIYU_PTT_REQUEST_H

#include <atomic>
#include <cstdint>

// One atomic word publishes both the press generation and its desired state.
// Main-loop work may block in Connect; a release can still invalidate it immediately.
class PttRequest {
public:
    enum Phase : uint32_t { kIdle = 0, kHeld = 1, kReleased = 2, kCancelled = 3 };
    uint32_t Begin() {
        auto previous = word_.load();
        uint32_t next;
        do {
            next = (previous & ~3U) + 4;
            if (next == 0)
                next = 4;
            next |= kHeld;
        } while (!word_.compare_exchange_weak(previous, next));
        return Token(next);
    }
    bool Release() {
        auto previous = word_.load();
        while (State(previous) == kHeld) {
            if (word_.compare_exchange_weak(previous, Token(previous) | kReleased))
                return true;
        }
        return false;
    }
    void Cancel() {
        auto previous = word_.load();
        while (!word_.compare_exchange_weak(previous, Token(previous) | kCancelled)) {
        }
    }
    void Complete(uint32_t token) {
        auto previous = word_.load();
        while (Token(previous) == token && !word_.compare_exchange_weak(previous, token | kIdle)) {
        }
    }
    bool Held(uint32_t token) const { return token != 0 && word_.load() == (token | kHeld); }
    uint32_t Snapshot() const { return word_.load(); }
    static uint32_t Token(uint32_t word) { return word & ~3U; }
    static Phase State(uint32_t word) { return static_cast<Phase>(word & 3U); }

private:
    std::atomic<uint32_t> word_{0};
};

#endif  // DAFEIYU_PTT_REQUEST_H
