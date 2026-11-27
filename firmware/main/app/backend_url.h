#pragma once

#include <string>
#include <string_view>

#include "http_parser.h"
#include "ota_url.h"

namespace backend_config {
constexpr size_t kMaxUrlLength = 255;

inline bool ParseControlOrigin(std::string_view url, std::string& origin) {
    origin.clear();
    if (url.empty() || url.size() > kMaxUrlLength ||
        url.find_first_of("@?#") != std::string_view::npos || !wifi_config::IsValidOtaUrl(url))
        return false;
    http_parser_url parsed{};
    if (http_parser_parse_url(url.data(), url.size(), 0, &parsed) != 0 ||
        !(parsed.field_set & (1 << UF_PATH)))
        return false;
    const auto path = parsed.field_data[UF_PATH];
    if (url.substr(path.off, path.len) != "/xiaozhi/ota/")
        return false;
    // The shared parser has already checked schema, host, port and ASCII encoding.
    const auto authority = parsed.field_data[UF_SCHEMA].len + 3;
    origin = parsed.field_data[UF_SCHEMA].len == 5 ? "wss://" : "ws://";
    origin.append(url.substr(authority, path.off - authority));
    return true;
}

inline bool IsLegacyDefault(std::string_view url) {
    return url == "https://api.tenclass.net/xiaozhi/ota/";
}

inline bool IsDeviceMac(std::string_view id) {
    if (id.size() != 17)
        return false;
    for (size_t i = 0; i < id.size(); ++i) {
        const char c = id[i];
        if (i % 3 == 2
                ? c != ':'
                : !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')))
            return false;
    }
    return true;
}
}  // namespace backend_config
