int main() {
    // Complete press/release can coalesce before main gets any CPU time.
    {
        Application app;
        app.StartPttListening();
        app.StopPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.protocol.opens == 0);
        assert(app.protocol.starts == 0 && app.protocol.stops == 0);
    }
    // Release after scheduling, before the network call.
    {
        Application app;
        app.StartPttListening();
        app.Tick();
        assert(app.state == kDeviceStateConnecting);
        app.StopPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.protocol.opens == 0);
    }
    // Release during the blocking Connect invalidates its result, before mic start.
    {
        Application app;
        app.protocol.during_open = [&]() { app.StopPttListening(); };
        app.StartPttListening();
        app.Drain();
        assert(app.protocol.opens == 1 && app.protocol.closes == 1);
        assert(app.protocol.starts == 0 && app.audio_service_.enabled == 0);
        assert(app.state == kDeviceStateIdle && app.ptt_started_ms_ == 0);
    }
    // Re-press while Connect is blocked: retire old result, accept only latest press.
    {
        Application app;
        int calls = 0;
        app.protocol.during_open = [&]() {
            if (calls++ == 0) {
                app.StopPttListening();
                app.StartPttListening();
            }
        };
        app.StartPttListening();
        app.Drain();
        assert(app.state == kDeviceStateListening && app.protocol.starts == 1);
        assert(app.audio_service_.enabled == 1 && app.ptt_started_ms_ != 0);
        app.StopPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.protocol.stops == 1);
    }
    // Connection failure never records; the next physical press can recover.
    {
        Application app;
        app.protocol.fail_open = true;
        app.StartPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.audio_service_.enabled == 0);
        assert(PttRequest::State(app.ptt_request_.Snapshot()) == PttRequest::kIdle);
        app.protocol.fail_open = false;
        app.StartPttListening();
        app.Drain();
        assert(app.protocol.starts == 1);
    }
    // Cancellation between state transition and audio-start callback sends no start.
    {
        Application app;
        app.protocol.opened = true;
        app.StartPttListening();
        app.Tick();
        assert(app.state == kDeviceStateListening && app.protocol.starts == 0);
        app.StopPttListening();
        app.Drain();
        assert(app.protocol.starts == 0 && app.protocol.stops == 0);
    }
    // Release during send-start does not enable the audio processor afterward.
    {
        Application app;
        app.protocol.during_start = [&]() { app.StopPttListening(); };
        app.StartPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.audio_service_.enabled == 0);
        assert(app.protocol.stops == 0 && app.protocol.closes == 1);
    }
    // AEC/processor initialization failure must not publish a recording timestamp.
    {
        Application app;
        app.audio_service_.fail_start = true;
        app.StartPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.ptt_started_ms_ == 0);
    }
    // Speaking can be interrupted and then manually recorded.
    {
        Application app;
        app.state = kDeviceStateSpeaking;
        app.protocol.opened = true;
        app.StartPttListening();
        app.Drain();
        assert(app.aborts == 1 && app.protocol.starts == 1);
        app.StopPttListening();
        app.Drain();
        assert(app.protocol.stops == 1 && !app.audio_service_.voice);
        // BOOT after release also cancels the pending response/playback.
        app.state = kDeviceStateSpeaking;
        app.CancelPttListening();
        app.Drain();
        assert(app.state == kDeviceStateIdle && app.protocol.closes == 1 && app.aborts == 2);
    }
    // Early KEY does not leave activation or turn on the audio testing mode.
    for (auto state : {kDeviceStateStarting, kDeviceStateActivating, kDeviceStateWifiConfiguring}) {
        Application app;
        app.state = state;
        app.StartPttListening();
        app.Drain();
        assert(app.state == state && app.protocol.opens == 0);
    }
    // Completing a stale press must never erase a more recent request.
    {
        PttRequest request;
        const auto old = request.Begin();
        request.Release();
        const auto current = request.Begin();
        request.Complete(old);
        assert(request.Held(current) && !request.Held(old));
        request.Cancel();
        assert(!request.Held(current));
    }
    std::puts("PTT application boundary checks passed");
}
