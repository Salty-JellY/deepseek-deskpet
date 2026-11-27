// 后端指向实现（见 backend_config.h）。

#include "backend_config.h"

#include <esp_log.h>

#include <string>

#include "backend_url.h"
#include "settings.h"

#if DESKPET_USE_OFFICIAL
#include "sdkconfig.h"
#endif

namespace {

constexpr const char* TAG = "BackendConfig";
constexpr const char* kWifiNs = "wifi";
constexpr const char* kUrlKey = "ota_url";

std::string g_url;
std::string g_control_origin;

#if !DESKPET_USE_OFFICIAL
std::string SelfOtaUrl() {
    return std::string("http://") + DESKPET_BACKEND_HOST + ":" +
           std::to_string(DESKPET_BACKEND_PORT) + "/xiaozhi/ota/";
}
#endif

}  // namespace

namespace backend_config {

void Ensure() {
    g_url.clear();
    g_control_origin.clear();
#if DESKPET_USE_OFFICIAL
    Settings settings(kWifiNs, false);
    g_url = settings.GetString(kUrlKey);
    if (g_url.empty())
        g_url = CONFIG_OTA_URL;
    if (g_url.size() > kMaxUrlLength)
        g_url.clear();
    ESP_LOGW(TAG, "official debug mode; self-backend control disabled");
    return;
#else
    Settings settings(kWifiNs, true);
    std::string current = settings.GetString(kUrlKey);
    // Only migrate the known old default; never replace a user's custom server.
    if (current.empty() || IsLegacyDefault(current)) {
        const std::string desired = SelfOtaUrl();
        std::string origin;
        if (!ParseControlOrigin(desired, origin)) {
            ESP_LOGE(TAG, "invalid build default; self-backend control disabled");
            return;
        }
        settings.SetString(kUrlKey, desired);
        current = desired;
    }
    if (current.size() <= kMaxUrlLength)
        g_url = current;
    if (!ParseControlOrigin(current, g_control_origin)) {
        ESP_LOGE(TAG,
                 "invalid backend URL; use http(s)://host[:port]/xiaozhi/ota/ in config AP and "
                 "restart; control disabled");
        return;
    }
    ESP_LOGI(TAG, "bootstrap=%s control_origin=%s (restart to apply config changes)", g_url.c_str(),
             g_control_origin.c_str());
#endif
}

const char* CurrentOtaUrl() { return g_url.c_str(); }

std::string ControlUri(std::string_view device_id) {
    if (g_control_origin.empty() || !IsDeviceMac(device_id))
        return {};
    return g_control_origin + "/api/v1/device/ctrl?device_id=" + std::string(device_id);
}

}  // namespace backend_config
