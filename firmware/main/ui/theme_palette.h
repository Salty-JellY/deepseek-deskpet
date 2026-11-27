// ADR-007: bounded colour-only themes, shared by the four pages and overlays.
#pragma once

#include <cJSON.h>
#include <lvgl.h>
#include <nvs.h>

#include <dirent.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <memory>
#include <new>

namespace dafeiyu {

enum class UiColor {
    Bg,
    Card,
    Card2,
    Line,
    Primary,
    Accent,
    Text,
    Text2,
    Text3,
    Danger,
    Ok,
    OnPrimary,
    Count
};

class UiTheme {
public:
    static constexpr int kColors = static_cast<int>(UiColor::Count);
    static constexpr int kMaxThemes = 11;
    struct Palette {
        char id[25]{};
        char name[49]{};
        uint32_t colors[kColors]{};
        float statusbar_opacity = 0.5f;
        bool repaired = false;
    };

    static UiTheme& Get() {
        static UiTheme instance;
        return instance;
    }
    void Init() {
        if (initialized_)
            return;
        const Palette defaults = {"deepsea",
                                  "深海",
                                  {0x07090D, 0x101720, 0x13202B, 0x1B2532, 0x5AC8FA, 0xFFD166,
                                   0xF4F7FA, 0x7F8A9B, 0x4C5666, 0xFF6B6B, 0x66D9A0, 0x04121B}};
        palettes_[0] = defaults;
        palettes_[1] = defaults;
        std::strcpy(palettes_[1].id, "pure_black");
        std::strcpy(palettes_[1].name, "纯黑");
        palettes_[1].colors[0] = 0;
        const Palette warm = {"warm",
                              "暖光",
                              {0x0D0B09, 0x171310, 0x1E1814, 0x2A221B, 0xF2B880, 0xFFD166, 0xF6F1EA,
                               0x9A8C7E, 0x5C5147, 0xFF6B6B, 0x7ED9A6, 0x171310}};
        palettes_[2] = warm;
        nvs_handle_t handle;
        if (nvs_open("ui", NVS_READONLY, &handle) == ESP_OK) {
            size_t size = sizeof(saved_id_);
            if (nvs_get_str(handle, "theme", saved_id_, &size) != ESP_OK)
                std::strcpy(saved_id_, "deepsea");
            nvs_close(handle);
        }
        for (int i = 0; i < kColors; ++i) {
            lv_style_init(&background_[i]);
            lv_style_init(&border_[i]);
            lv_style_init(&text_[i]);
        }
        initialized_ = true;
        for (int i = 0; i < 3; ++i)
            if (std::strcmp(saved_id_, palettes_[i].id) == 0)
                selected_ = i;
        Apply();
    }

    // Called once after the existing SD mount completes. No directory polling or hot-plug owner.
    void LoadSd(const char* directory = "/sdcard/theme") {
        if (scanned_)
            return;
        scanned_ = true;
        DIR* dir = opendir(directory);
        // Limit directory work too, even when a card contains many unrelated files.
        int examined = 0;
        if (dir) {
            while (const dirent* entry = readdir(dir)) {
                if (++examined > 64 || count_ >= kMaxThemes)
                    break;
                if (!ValidId(entry->d_name) || Find(entry->d_name) >= 0)
                    continue;
                Palette value{};
                if (ReadPalette(directory, entry->d_name, value))
                    palettes_[count_++] = value;
                else
                    warning_ = true;
            }
            closedir(dir);
        }
        std::sort(palettes_ + 3, palettes_ + count_,
                  [](const Palette& a, const Palette& b) { return std::strcmp(a.id, b.id) < 0; });
        const int found = Find(saved_id_);
        if (found >= 0)
            selected_ = found;
        else
            warning_ = true;  // Missing card/theme: display deepsea, retain saved ID for next boot.
        Apply();
    }

    int count() const { return count_; }
    int selected() const { return selected_; }
    const Palette& palette(int index) const { return palettes_[index]; }
    bool TakeWarning() {
        const bool value = warning_;
        warning_ = false;
        return value;
    }

    // Save first: do not report a persistent selection when NVS commit failed.
    bool Select(int index) {
        if (index < 0 || index >= count_)
            return false;
        nvs_handle_t handle;
        if (nvs_open("ui", NVS_READWRITE, &handle) != ESP_OK)
            return false;
        esp_err_t error = nvs_set_str(handle, "theme", palettes_[index].id);
        if (error == ESP_OK)
            error = nvs_commit(handle);
        nvs_close(handle);
        if (error != ESP_OK)
            return false;
        std::strcpy(saved_id_, palettes_[index].id);
        selected_ = index;
        warning_ = warning_ || palettes_[index].repaired;
        Apply();
        return true;
    }

    void Background(lv_obj_t* obj, UiColor color) { Bind(obj, background_, color); }
    void Border(lv_obj_t* obj, UiColor color) { Bind(obj, border_, color); }
    void Text(lv_obj_t* obj, UiColor color) { Bind(obj, text_, color); }
    void Status(lv_obj_t* obj) { lv_obj_add_style(obj, &status_, 0); }

    static bool ValidId(const char* value) {
        const size_t size = std::strlen(value);
        if (size < 1 || size > 24)
            return false;
        for (size_t i = 0; i < size; ++i)
            if (!((value[i] >= 'a' && value[i] <= 'z') || (value[i] >= '0' && value[i] <= '9') ||
                  value[i] == '_' || value[i] == '-'))
                return false;
        return true;
    }

private:
    UiTheme() { lv_style_init(&status_); }
    static double Luminance(uint32_t rgb) {
        double result = 0;
        const double weights[] = {0.2126, 0.7152, 0.0722};
        for (int i = 0; i < 3; ++i) {
            const double channel = ((rgb >> (16 - i * 8)) & 255) / 255.0;
            result += weights[i] * (channel <= 0.04045 ? channel / 12.92
                                                       : std::pow((channel + 0.055) / 1.055, 2.4));
        }
        return result;
    }
    static bool Hex(const char* value, uint32_t& out) {
        if (!value || std::strlen(value) != 7 || value[0] != '#')
            return false;
        uint32_t rgb = 0;
        for (int i = 1; i <= 6; ++i) {
            const char c = value[i];
            const int digit = c >= '0' && c <= '9'   ? c - '0'
                              : c >= 'a' && c <= 'f' ? c - 'a' + 10
                              : c >= 'A' && c <= 'F' ? c - 'A' + 10
                                                     : -1;
            if (digit < 0)
                return false;
            rgb = (rgb << 4) | digit;
        }
        out = rgb;
        return true;
    }
    bool ReadPalette(const char* directory, const char* id, Palette& out) {
        char path[320];
        const int length = std::snprintf(path, sizeof(path), "%s/%s/theme.json", directory, id);
        if (length < 0 || static_cast<size_t>(length) >= sizeof(path))
            return false;
        FILE* file = std::fopen(path, "rb");
        if (!file)
            return false;
        auto bytes = std::unique_ptr<char[]>(new (std::nothrow) char[4097]);
        const size_t size = bytes ? std::fread(bytes.get(), 1, 4097, file) : 0;
        const bool failed = std::ferror(file);
        std::fclose(file);
        if (failed || size == 0 || size > 4096 || std::memchr(bytes.get(), 0, size))
            return false;
        bytes[size] = 0;
        // Bound cJSON recursion and node allocations before parsing untrusted SD text.
        int depth = 0, nodes = 0;
        bool quoted = false, escaped = false;
        for (size_t i = 0; i < size; ++i) {
            const char c = bytes[i];
            if (quoted) {
                if (escaped)
                    escaped = false;
                else if (c == '\\')
                    escaped = true;
                else if (c == '"')
                    quoted = false;
            } else if (c == '"')
                quoted = true;
            else if (c == '{' || c == '[') {
                if (++depth > 4)
                    return false;
            } else if (c == '}' || c == ']')
                --depth;
            if (!quoted && (c == ':' || c == ',')) {
                if (++nodes > 64)
                    return false;
            }
        }
        cJSON* root = cJSON_ParseWithLengthOpts(bytes.get(), size + 1, nullptr, true);
        if (!root)
            return false;
        const char* json_id = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(root, "id"));
        const char* name = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(root, "name"));
        const auto* version = cJSON_GetObjectItemCaseSensitive(root, "version");
        const auto* colors = cJSON_GetObjectItemCaseSensitive(root, "colors");
        bool valid = json_id && std::strcmp(id, json_id) == 0 && name && std::strlen(name) > 0 &&
                     std::strlen(name) < sizeof(out.name) && cJSON_IsNumber(version) &&
                     version->valuedouble == 1 && cJSON_IsObject(colors);
        if (valid) {
            for (const unsigned char* p = reinterpret_cast<const unsigned char*>(name); *p; ++p)
                if (*p < 32 || *p == 127)
                    valid = false;
        }
        if (valid) {
            out = palettes_[0];
            std::strcpy(out.id, id);
            std::strcpy(out.name, name);
            static const char* keys[] = {"bg",   "card",  "card2", "line",   "primary", "accent",
                                         "text", "text2", "text3", "danger", "ok"};
            for (int i = 0; i < 11; ++i)
                if (!Hex(cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(colors, keys[i])),
                         out.colors[i]))
                    out.repaired = true;
            for (int i = 1; i <= 2; ++i) {
                if (Luminance(out.colors[i]) > 0.1) {
                    out.colors[i] = palettes_[0].colors[i];
                    out.repaired = true;
                }
            }
            const auto* opacity = cJSON_GetObjectItemCaseSensitive(root, "statusbar_opacity");
            if (cJSON_IsNumber(opacity) && opacity->valuedouble >= 0 && opacity->valuedouble <= 1)
                out.statusbar_opacity = opacity->valuedouble;
            else
                out.repaired = true;
            const double a = Luminance(out.colors[static_cast<int>(UiColor::Text)]);
            const double b = Luminance(out.colors[0]);
            if ((std::max(a, b) + 0.05) / (std::min(a, b) + 0.05) < 4.5 || b > 0.05) {
                // A theme must not turn the AMOLED into a bright static panel.
                out.colors[0] = palettes_[0].colors[0];
                out.colors[static_cast<int>(UiColor::Text)] = palettes_[0].colors[6];
                out.repaired = true;
            }
            const double primary = Luminance(out.colors[4]);
            out.colors[11] = primary > 0.179 ? 0x000000 : 0xFFFFFF;
        }
        cJSON_Delete(root);
        return valid;
    }
    int Find(const char* id) const {
        for (int i = 0; i < count_; ++i)
            if (std::strcmp(id, palettes_[i].id) == 0)
                return i;
        return -1;
    }
    void Apply() {
        for (int i = 0; i < kColors; ++i) {
            const auto color = lv_color_hex(palettes_[selected_].colors[i]);
            lv_style_set_bg_color(&background_[i], color);
            lv_style_set_border_color(&border_[i], color);
            lv_style_set_text_color(&text_[i], color);
        }
        lv_style_set_opa(&status_,
                         static_cast<lv_opa_t>(255 * palettes_[selected_].statusbar_opacity));
        lv_obj_report_style_change(nullptr);
    }
    static void Bind(lv_obj_t* obj, lv_style_t* styles, UiColor color) {
        for (int i = 0; i < kColors; ++i)
            lv_obj_remove_style(obj, &styles[i], 0);
        lv_obj_add_style(obj, &styles[static_cast<int>(color)], 0);
    }

    Palette palettes_[kMaxThemes]{};
    lv_style_t background_[kColors]{}, border_[kColors]{}, text_[kColors]{}, status_{};
    char saved_id_[25] = "deepsea";
    int selected_ = 0, count_ = 3;
    bool initialized_ = false, scanned_ = false, warning_ = false;
};

}  // namespace dafeiyu
