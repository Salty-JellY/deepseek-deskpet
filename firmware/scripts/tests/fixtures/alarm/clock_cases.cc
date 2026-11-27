// Execute the real UI night callback and alarm owner against OTA's shifted clock.
constexpr const char* TAG = "DafeiyuUi";
class FishView {
public:
    static FishView& GetInstance() {
        static FishView value;
        return value;
    }
    void SetSuspended(bool) {}
};
void lv_timer_pause(void*) {}
void lv_timer_resume(void*) {}
void lv_obj_invalidate(void*) {}
int64_t now_ms() { return host_ms; }
class DafeiyuUi {
public:
    struct SettingsPanel { void Close() {} } settings_panel_;
    bool touching_ = false;
    int last_todo_tap_idx_ = -1, last_minute_ = -1;
    int64_t last_todo_tap_ms_ = 0, last_interaction_ms_ = 0;
    void* tick_timer_ = nullptr;
    void* screen_ = nullptr;
    void UpdateClock() {}
    void UpdateListeningDot() {}
    void UpdateFishState() {}
    void UpdateNightDisplay();
};
// PRODUCTION_NIGHT_UPDATE

int main(int argc, char** argv) {
    assert(argc == 2);
    std::ifstream tone(argv[1], std::ios::binary);
    Assets::GetInstance().tone.assign(std::istreambuf_iterator<char>(tone), {});
    using namespace dafeiyu;
    using namespace dafeiyu::alarm;
    auto utc = [](const char* text) {
        Entry e{};
        assert(ParseAt(text, e));
        return e.at;
    };
    auto& night = NightDisplay::GetInstance();
    auto& app = Application::GetInstance();
    DafeiyuUi ui;
    struct Boundary {
        const char* date;
        bool dark;
    };
    const Boundary boundaries[] = {
        {"2026-11-30T14:30:00+08:00", false}, {"2026-11-30T22:29:59+08:00", false},
        {"2026-11-30T22:30:00+08:00", true},  {"2026-11-30T23:59:59+08:00", true},
        {"2026-12-01T00:00:00+08:00", true},  {"2026-12-01T06:59:59+08:00", true},
        {"2026-12-01T07:00:00+08:00", false},
    };
    for (const auto& boundary : boundaries) {
        night.~NightDisplay();
        new (&night) NightDisplay;
        night.Configure([](void*, bool) { return true; }, nullptr);
        host_utc = utc(boundary.date);
        ui.UpdateNightDisplay();
        assert(night.blanked() == boundary.dark);
    }
    // Raw system epoch zero before OTA must remain visible and clock-invalid.
    host_utc = -28800;
    ui.UpdateNightDisplay();
    assert(!night.blanked());
    auto& ctrl = CtrlClient::GetInstance();
    ctrl.online = true;
    {
        AlarmController::State s;
        s.SendAck(1, true, ctrl.epoch);
        assert(std::strstr(s.ack, "\"clock_valid\":false"));
        s.Step();
        assert(!s.token.load());
    }

    auto check = [&](const char* start, const char* at, const char* repeat, int seconds,
                     int busy_seconds = 0, bool missed = false) {
        host_ms = 0;
        host_utc = utc(start);
        auto s = std::make_unique<AlarmController::State>();
        AlarmController::GetInstance().state_.store(s.get());
        assert(s->Tone());
        char json[256];
        std::snprintf(json, sizeof(json),
                      "{\"version\":2,\"items\":[{\"id\":1,\"at\":\"%s\",\"label\":\"clock\","
                      "\"repeat\":\"%s\",\"enabled\":true}]}",
                      at, repeat);
        s->pending = static_cast<char*>(std::malloc(std::strlen(json) + 1));
        std::strcpy(s->pending, json);
        s->pending_connection = ctrl.epoch;
        s->Process();
        assert(std::strstr(s->ack, "\"clock_valid\":true"));
        assert(s->image.count == 1);
        const auto scheduled = Due(s->image.entries[0], host_utc + seconds);
        assert(scheduled == host_utc + seconds);
        ctrl.sent.clear();
        const int before = app.audio_service_.packets;
        s->Step();
        app.Drain();
        assert(!s->token.load() && app.audio_service_.packets == before);
        host_ms = seconds * 1000;
        host_utc += seconds;
        app.waiting = busy_seconds > 0;
        s->Step();
        app.Drain();
        if (busy_seconds) {
            s->Step();
            app.Drain();
            assert(!app.HasLocalAlarm());
            host_ms += busy_seconds * 1000;
            host_utc += busy_seconds;
            app.waiting = false;
        }
        const auto base = host_utc;
        const auto mono = host_ms;
        for (int i = 0; i < 200; ++i) {
            host_ms = mono + i * 20;
            host_utc = base + i / 50;
            app.audio_service_.drained = true;
            s->Step();
            app.Drain();
        }
        assert(!app.HasLocalAlarm());
        assert(app.audio_service_.packets == before + (missed ? 0 : 150));
        const auto* record = Last(s->image, 1);
        assert(record && record->scheduled == scheduled);
        assert(record->result == (missed ? kMissed : kCompleted));
        char result[192];
        std::snprintf(result, sizeof(result),
                      "{\"type\":\"ack\",\"id\":\"alarm.result\",\"alarm_id\":1,\"scheduled_at\":%"
                      "lld,\"status\":\"%s\"}",
                      static_cast<long long>(scheduled), missed ? "missed" : "completed");
        bool reported = false;
        for (const auto& message : ctrl.sent)
            reported |= message == result;
        assert(reported);
        AlarmController::GetInstance().state_.store(nullptr);
    };
    check("2026-11-30T23:59:30+08:00", "2026-12-01T00:00:30+08:00", "none", 60);
    check("2026-12-31T23:59:30+08:00", "2027-01-01T00:00:30+08:00", "none", 60);
    check("2026-11-23T12:00:00+08:00", "2026-11-23T12:02:00+08:00", "none", 120);
    check("2026-11-23T07:59:59+08:00", "08:00", "weekday", 1);
    check("2026-11-27T23:59:59+08:00", "00:00", "weekend", 1);
    check("2026-11-22T23:59:59+08:00", "00:00", "weekday", 1);
    check("2026-11-23T07:59:59+08:00", "08:00", "daily", 1, 120);
    check("2026-11-23T07:59:59+08:00", "08:00", "daily", 1, 121, true);
    std::puts("alarm clock integration checks passed");
}
