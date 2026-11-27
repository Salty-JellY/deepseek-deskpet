void Advance(dafeiyu::AlarmController::State& s, int milliseconds = 20) {
    host_ms += milliseconds;
    host_utc = 1795406400 + host_ms / 1000;  // overwritten by base in main if necessary
    Application::GetInstance().audio_service_.drained = true;
    s.Step();
    Application::GetInstance().Drain();
}
int main(int argc, char** argv) {
    assert(argc == 2 || argc == 3);
    std::ifstream tone(argv[1], std::ios::binary);
    Assets::GetInstance().tone.assign(std::istreambuf_iterator<char>(tone), {});
    using namespace dafeiyu;
    using namespace dafeiyu::alarm;
    if (argc == 3) {
        auto& controller = AlarmController::GetInstance();
        fail_internal_alloc = true;
        controller.Start();
        assert(!controller.Ready() && task_create_calls == 0 && internal_blocks.empty());
        fail_internal_alloc = false;
        auto& data = Assets::GetInstance().tone;
        const auto header = data[0];
        data[0] = 'X';
        controller.Start();
        assert(!controller.Ready() && task_create_calls == 0 && internal_blocks.empty());
        data[0] = header;
        fail_task_create = true;
        controller.Start();
        assert(!controller.Ready() && task_create_calls == 1 && internal_blocks.empty());
        fail_task_create = false;
        controller.Start();
        assert(controller.Ready() && task_create_calls == 2 && internal_blocks.size() == 1);
        controller.Start();
        assert(controller.Ready() && task_create_calls == 2 && internal_blocks.size() == 1);
        auto* state = controller.state_.exchange(nullptr);
        assert(InternalMemory(&state->task_storage, sizeof(state->task_storage)));
        assert(InternalMemory(state->stack, sizeof(state->stack)));
        state->~State();
        heap_caps_free(state);
        assert(internal_blocks.empty() && !controller.Ready() && commits == 0);
        std::puts("alarm startup internal allocation checks passed");
        return 0;
    }
    auto s = std::make_unique<AlarmController::State>();
    assert(s->Tone());
    AlarmController::GetInstance().state_.store(s.get());
    NightDisplay::GetInstance().SetInputFilter(
        []() { return AlarmController::GetInstance().Input(); });
    Entry base{};
    assert(ParseAt("2026-11-23T12:00:00+08:00", base));
    // 2026-11-23 12:00 Shanghai = this constant; match the virtual pump.
    assert(base.at == 1795406400);
    host_utc = base.at;
    auto submit = [&](const char* json) {
        s->pending = static_cast<char*>(std::malloc(std::strlen(json) + 1));
        std::strcpy(s->pending, json);
        s->pending_connection = 1;
        s->Process();
    };
    const char* good =
        R"({"type":"alarm.sync","version":2,"items":[{"id":1,"at":"2026-11-23T12:00:02+08:00","label":"wake","repeat":"none","enabled":true}]})";
    submit(good);
    assert(s->image.version == 2 && s->image.count == 1 && commits == 1);
    submit(good);
    assert(commits == 1);
    submit(
        R"({"version":3,"items":[{"id":1,"at":"24:00","label":"bad","repeat":"daily","enabled":true}]})");
    assert(s->image.version == 2 && commits == 1);
    fail_nvs = true;
    submit(R"({"version":3,"items":[]})");
    assert(s->image.version == 2 && commits == 1);
    fail_nvs = false;

    auto& app = Application::GetInstance();
    app.waiting = true;
    Advance(*s, 2000);
    Advance(*s);
    assert(app.audio_service_.packets == 0 && s->token.load() == 0);
    app.waiting = false;
    Advance(*s, 1000);  // request a main-loop focus grant
    for (int i = 0; i < 160; ++i)
        Advance(*s);
    assert(app.audio_service_.packets == 150 && !app.HasLocalAlarm());
    assert(Last(s->image, 1) && Last(s->image, 1)->result == kCompleted);
    auto reboot = std::make_unique<AlarmController::State>();
    reboot->Load();
    int64_t slot = 0;
    assert(Next(reboot->image, host_utc, slot) < 0);  // reboot/reconnect cannot ring it again
    assert(NightDisplay::GetInstance().Input());      // first input dismisses the visible banner
    Advance(*s);
    assert(!s->visible);

    // Different version, two simultaneous repeating alarms. First touch stops the batch.
    submit(
        R"({"version":1,"items":[{"id":2,"at":"12:00","label":"a","repeat":"daily","enabled":true},{"id":3,"at":"12:00","label":"b","repeat":"daily","enabled":true}]})");
    assert(s->image.version == 1);  // version rollback from DB restore is accepted
    Advance(*s, 1000);
    Advance(*s);
    assert(s->visible);
    assert(NightDisplay::GetInstance().Touch(true));
    Advance(*s);
    Advance(*s);
    assert(NightDisplay::GetInstance().Touch(false));
    assert(!s->visible && !app.HasLocalAlarm());
    assert(Next(s->image, host_utc, slot) < 0);
    assert(Last(s->image, 2)->result == kStopped && Last(s->image, 3)->result == kStopped);
    const int packets = app.audio_service_.packets;

    // Missed window, duplicate IDs, invalid leap day: never enqueue audio.
    submit(
        R"({"version":4,"items":[{"id":4,"at":"2026-11-23T11:50:00+08:00","label":"old","repeat":"none","enabled":true}]})");
    Advance(*s, 1000);
    assert(Last(s->image, 4)->result == kMissed);
    submit(
        R"({"version":5,"items":[{"id":4,"at":"12:00","label":"x","repeat":"daily","enabled":true},{"id":4,"at":"12:00","label":"y","repeat":"daily","enabled":true}]})");
    assert(s->image.version == 4);
    Entry invalid{};
    assert(!ParseAt("2026-02-30T00:00:00+08:00", invalid));
    assert(app.audio_service_.packets == packets);

    // ACK/results are retried on the right connection, not carried to another epoch.
    auto& ctrl = CtrlClient::GetInstance();
    ctrl.online = true;
    ctrl.epoch = 2;
    s->SendAck(4, true, 1);
    s->Reports();
    assert(s->ack[0] == 0);
    s->SendAck(4, true, 2);
    ctrl.full = true;
    s->Reports();
    assert(s->ack[0]);
    ctrl.full = false;
    s->Reports();
    assert(s->ack[0] == 0 && !ctrl.sent.empty());
    // Exercise the extracted production focus functions against late tokens and busy states.
    app.state = kDeviceStateSpeaking;
    assert(!app.TryBeginLocalAlarm(55));
    app.state = kDeviceStateIdle;
    app.ptt = true;
    assert(!app.TryBeginLocalAlarm(55));
    app.ptt = false;
    app.notify_player_.active = true;
    assert(!app.TryBeginLocalAlarm(55));
    app.notify_player_.active = false;
    assert(app.TryBeginLocalAlarm(55));
    const int resets = app.audio_service_.resets;
    app.EndLocalAlarm(54);
    assert(app.OwnsLocalAlarm(55) && app.audio_service_.resets == resets);
    assert(!app.QueueLocalAlarm(54, std::make_unique<AudioStreamPacket>()));
    app.state = kDeviceStateUpgrading;
    assert(!app.QueueLocalAlarm(55, std::make_unique<AudioStreamPacket>()));
    app.EndLocalAlarm(55);
    assert(!app.HasLocalAlarm() && app.state == kDeviceStateUpgrading);
    Image damaged = s->image;
    damaged.count = 21;
    assert(!Valid(damaged));
    assert(!Label(" ") && !Label("\xc0\x80"));
    Entry leap{};
    assert(ParseAt("2028-02-29T23:59:59+08:00", leap));
    // Shanghai week boundaries, invalid clock and clock rollback.
    Entry repeat{};
    repeat.enabled = 1;
    repeat.repeat = 2;
    repeat.minute = 720;
    const int64_t monday = base.at, saturday = monday + 5 * 86400, sunday = monday + 6 * 86400;
    assert(Due(repeat, monday) == monday);
    assert(Due(repeat, saturday) == monday + 4 * 86400);
    assert(Due(repeat, sunday) == 0);
    repeat.repeat = 3;
    assert(Due(repeat, saturday) == saturday && Due(repeat, sunday) == sunday);
    assert(Due(repeat, 0) == 0);
    Image guards{};
    guards.count = 20;
    for (int i = 0; i < 20; ++i) {
        guards.entries[i].id = i + 1;
        Mark(guards, i + 1, monday + i, kCompleted);
    }
    guards.entries[19].id = 21;  // deleted ID 20 is newer than active ID 1
    Mark(guards, 21, saturday, kCompleted);
    assert(Last(guards, 1) && !Last(guards, 20) && Last(guards, 21));
    guards.entries[0].enabled = 1;
    guards.entries[0].at = monday;
    assert(Next(guards, monday - 1, slot) < 0);
    assert(Next(guards, monday, slot) < 0);

    app.state = kDeviceStateIdle;
    // Muting leaves the visible reminder, with no audio packets or false completion.
    submit(
        R"({"version":6,"items":[{"id":6,"at":"12:00","label":"muted","repeat":"daily","enabled":true}]})");
    Board::GetInstance().codec.volume = 0;
    const int before_mute = app.audio_service_.packets;
    Advance(*s, 1000);
    Advance(*s);
    Advance(*s);
    assert(Last(s->image, 6)->result == kMuted && s->visible);
    assert(app.audio_service_.packets == before_mute);
    Board::GetInstance().codec.volume = 40;
    // A full decoder queue has a bounded deadline; it cannot deadlock the owner.
    submit(
        R"({"version":7,"items":[{"id":7,"at":"12:00","label":"full","repeat":"daily","enabled":true}]})");
    app.audio_service_.full = true;
    for (int i = 0; i < 370; ++i)
        Advance(*s);
    assert(Last(s->image, 7)->result == kFailed && !app.HasLocalAlarm());
    app.audio_service_.full = false;
    // A reserved occurrence loaded after a crash is failed, never replayed.
    auto persisted = std::make_unique<Image>(s->image);
    Mark(*persisted, 7, monday, kReserved);
    assert(s->Save(*persisted));
    reboot->Load();
    assert(Last(reboot->image, 7)->result == kFailed && Next(reboot->image, host_utc, slot) < 0);
    std::printf("alarm owner checks passed; host state=%zu image=%zu\n", sizeof(*s), sizeof(Image));
}
