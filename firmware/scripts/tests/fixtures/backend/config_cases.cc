#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <string>
#include "backend_config.h"
#include "settings.h"

int main(int argc, char** argv) {
    assert(argc == 7);
    const std::string saved = argv[1], expected_url = argv[2], expected_control = argv[3];
    const std::string expected_saved = argv[4];
    const int writes = std::atoi(argv[5]);
    const bool reload = std::atoi(argv[6]);
    fake_settings::url = saved;
    assert(backend_config::ControlUri("00:11:22:33:44:55").empty());
    backend_config::Ensure();
    assert(backend_config::CurrentOtaUrl() == expected_url);
    assert(backend_config::ControlUri("00:11:22:33:44:55") == expected_control);
    assert(fake_settings::url == expected_saved && fake_settings::writes == writes);
    // A second boot must retain the saved configuration without a redundant write.
    backend_config::Ensure();
    assert(backend_config::CurrentOtaUrl() == expected_url);
    assert(backend_config::ControlUri("00:11:22:33:44:55") == expected_control);
    assert(fake_settings::url == expected_saved && fake_settings::writes == writes);
    for (const char* id : {"", "invalid", "00:11:22:33:44:5g", "00:11:22:33:44:55&x=1"})
        assert(backend_config::ControlUri(id).empty());
    if (reload) {
        fake_settings::url = "https://new.example:9443/xiaozhi/ota/";
        assert(backend_config::ControlUri("00:11:22:33:44:55") == expected_control);
        backend_config::Ensure();
        assert(backend_config::ControlUri("00:11:22:33:44:55") ==
               "wss://new.example:9443/api/v1/device/ctrl?device_id=00:11:22:33:44:55");
    }
    std::puts("backend configuration checks passed");
}
