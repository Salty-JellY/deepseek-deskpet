#pragma once
#include <cassert>
#include <string>

namespace fake_settings {
inline std::string url;
inline int writes = 0;
}  // namespace fake_settings
class Settings {
public:
    Settings(const std::string& ns, bool writable = false) : writable_(writable) {
        assert(ns == "wifi");
    }
    std::string GetString(const std::string& key) {
        assert(key == "ota_url");
        return fake_settings::url;
    }
    void SetString(const std::string& key, const std::string& value) {
        assert(writable_ && key == "ota_url");
        fake_settings::url = value;
        ++fake_settings::writes;
    }

private:
    bool writable_;
};
