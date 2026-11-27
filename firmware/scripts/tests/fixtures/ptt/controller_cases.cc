void Tick(int64_t delta_us) {
    now_us += delta_us;
    assert(timer.running);
    timer.callback(timer.arg);
}
void Reset(bool held_at_boot = false) {
    auto& controller = PttController::GetInstance();
    controller.Stop();
    Application::GetInstance() = Application{};
    now_us = 0;
    level = held_at_boot ? 0 : 1;
    controller.Start();
    Tick(20000);
    Tick(20000);
    Tick(3000000);
}
void Press() {
    level = 0;
    Tick(20000);
    Tick(20000);
}
void Release() {
    level = 1;
    Tick(20000);
    Tick(20000);
}
int main() {
    auto& app = Application::GetInstance();
    auto& controller = PttController::GetInstance();
    Reset(true);
    Tick(10000000);
    assert(app.starts == 0);  // Held at boot cannot arm itself.
    Release();
    Press();
    Tick(280000);
    assert(app.starts == 0);
    Tick(20000);
    assert(app.starts == 1 && controller.active());
    // Network waiting does not consume the actual 60-second recording budget.
    Tick(90000000);
    assert(app.stops == 0);
    app.Listening();
    Tick(59999000);
    assert(app.stops == 0);
    Tick(1000);
    assert(app.stops == 1 && !controller.active());
    Tick(120000000);
    assert(app.starts == 1);
    Release();
    Press();
    Tick(300000);
    assert(app.starts == 2);
    Release();
    assert(app.stops == 2);

    Reset();
    Press();
    Tick(200000);
    Release();
    assert(app.starts == 0 && app.stops == 0);  // Short KEY never records.
    Press();
    Tick(300000);
    assert(app.starts == 1);
    controller.Cancel();
    Tick(20000);
    assert(!controller.active() && !app.requested);
    Tick(1000000);
    assert(app.starts == 1);  // BOOT latches until release.
    Release();
    Press();
    Tick(300000);
    assert(app.starts == 2);

    Reset();
    app.state = kDeviceStateActivating;
    Press();
    Tick(300000);
    assert(app.starts == 0);
    app.state = kDeviceStateIdle;
    Tick(1000000);
    assert(app.starts == 0);  // Reject once per press.
    Release();
    Press();
    Tick(300000);
    assert(app.starts == 1);
    app.requested = false;
    app.state = kDeviceStateIdle;  // Connection failure.
    Tick(20000);
    assert(!controller.active());
    Tick(1000000);
    assert(app.starts == 1);
    Release();
    Press();
    Tick(300000);
    assert(app.starts == 2);

    Reset();
    Press();
    Tick(300000);
    app.Listening();
    app.state = kDeviceStateIdle;  // Disconnect/error interrupted the capture.
    Tick(20000);
    assert(!controller.active() && !app.requested);
    Tick(1000000);
    assert(app.starts == 1);

    // Uptime counter wrapping at ~49.7 days must not suppress the timeout.
    Reset();
    now_us = (static_cast<int64_t>(UINT32_MAX) - 20000) * 1000;
    Press();
    Tick(300000);
    app.Listening();
    Tick(60000000);
    assert(app.stops == 1);
    // First long KEY from a dark display wakes only, even after the display is awake.
    Reset();
    auto& night = dafeiyu::NightDisplay::GetInstance();
    night.Configure([](void*, bool) { return true; }, nullptr);
    night.Tick(23 * 60, false, 0);  // Drain earlier daytime activity.
    night.Tick(23 * 60, false, 30000);
    assert(night.blanked());
    Press();
    night.Tick(23 * 60, false, 30040);
    assert(!night.blanked());
    Tick(60000000);
    assert(app.starts == 0 && app.stops == 0);
    Release();
    Press();
    Tick(300000);
    assert(app.starts == 1);
    Release();
    assert(app.stops == 1);
    controller.Stop();
    std::puts("PTT controller timing checks passed");
}
