#pragma once

namespace dafeiyu {

// Button callbacks run in one button task. Preserve wake/stop consumption across
// the complete gesture, including the two downs that make a double click.
class BootProvisioning {
public:
    void Down(bool consumed, bool eligible) {
        wake_only_ = wake_only_ || consumed;
        long_press_ = false;
        eligible_down_ = eligible;
    }

    bool LongPress() {
        if (long_press_)
            return false;
        long_press_ = true;
        const bool allowed = !wake_only_ && eligible_down_;
        wake_only_ = false;
        return allowed;
    }

    bool ConsumeClick() {
        const bool consumed = wake_only_ || long_press_;
        wake_only_ = false;
        return consumed;
    }

private:
    bool wake_only_ = false;
    bool long_press_ = false;
    bool eligible_down_ = false;
};

}  // namespace dafeiyu
