// T15: lazy, reusable fullscreen controls. Uses existing Board/Application APIs only.
#pragma once

#include <esp_app_desc.h>
#include <esp_timer.h>
#include <esp_vfs_fat.h>

#include <atomic>
#include <cstdio>
#include <cstdlib>

#include "application.h"
#include "audio_codec.h"
#include "backend_config.h"
#include "board.h"
#include "device_state.h"
#include "sd_card.h"
#include "system_info.h"
#include "theme_palette.h"
#if CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16
#include "wifi_board.h"
#endif

namespace dafeiyu {

class SettingsPanel {
public:
    void CreateEntry(lv_obj_t* parent, lv_obj_t* overlay_parent, const lv_font_t* font) {
        host_ = overlay_parent;
        font_ = font;
        auto* button = Button(parent, 422, 8, 44, 44, LV_SYMBOL_SETTINGS, 1);
        lv_obj_set_style_text_font(lv_obj_get_child(button, 0), &lv_font_montserrat_14, 0);
    }
    bool visible() const { return root_ && !lv_obj_has_flag(root_, LV_OBJ_FLAG_HIDDEN); }
    void Close() {
        if (root_)
            lv_obj_add_flag(root_, LV_OBJ_FLAG_HIDDEN);
    }
    // Return true on timeout; the owner then returns to the main page.
    bool Tick() {
        if (SdCard::GetInstance().IsMounted())
            UiTheme::Get().LoadSd();
        if (!visible())
            return false;
        const int result = result_.exchange(0);
        if (result) {
            pending_ = false;
            if (result < 0)
                Message(result == -2 ? "正在忙，请稍后重试" : "操作未受理，请重试");
            else if (view_ == 4)
                Message("请求已受理，等待热点启动");
            else if (view_ == 2 || view_ == 3)
                Render();
        }
        if (Now() - touched_at_ >= 30000) {
            Close();
            return true;
        }
        return false;
    }

private:
    static uint32_t Now() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }
    static bool Idle() {
        auto& app = Application::GetInstance();
        return app.GetDeviceState() == kDeviceStateIdle && !app.IsPttRequested() &&
               !app.AwaitingVoiceReply() && !app.HasLocalAlarm() && app.GetAudioService().IsIdle();
    }
    lv_obj_t* Label(lv_obj_t* parent, const char* text, int x, int y, int width, UiColor color) {
        auto* value = lv_label_create(parent);
        lv_obj_set_style_text_font(value, font_, 0);
        UiTheme::Get().Text(value, color);
        lv_obj_set_pos(value, x, y);
        lv_obj_set_width(value, width);
        lv_label_set_long_mode(value, LV_LABEL_LONG_DOT);
        lv_obj_remove_flag(value, LV_OBJ_FLAG_CLICKABLE);
        lv_label_set_text(value, text);
        return value;
    }
    lv_obj_t* Button(lv_obj_t* parent, int x, int y, int width, int height, const char* text,
                     intptr_t action) {
        auto* button = lv_obj_create(parent);
        lv_obj_remove_style_all(button);
        lv_obj_set_pos(button, x, y);
        lv_obj_set_size(button, width, height);
        lv_obj_remove_flag(button, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_set_style_radius(button, 15, 0);
        lv_obj_set_style_bg_opa(button, LV_OPA_COVER, 0);
        UiTheme::Get().Background(button, UiColor::Card);
        UiTheme::Get().Border(button, UiColor::Line);
        lv_obj_set_style_border_width(button, 1, 0);
        lv_obj_set_user_data(button, reinterpret_cast<void*>(action));
        lv_obj_add_event_cb(button, Event, LV_EVENT_ALL, this);
        auto* label = Label(button, text, 0, 0, width - 16, UiColor::Text);
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_center(label);
        return button;
    }
    void Open() {
        if (!Idle())
            return;
        if (!root_) {
            root_ = lv_obj_create(host_);
            lv_obj_remove_style_all(root_);
            lv_obj_set_size(root_, 480, 480);
            lv_obj_remove_flag(root_, LV_OBJ_FLAG_SCROLLABLE);
            UiTheme::Get().Background(root_, UiColor::Bg);
            lv_obj_set_style_bg_opa(root_, LV_OPA_COVER, 0);
            lv_obj_add_event_cb(root_, Event, LV_EVENT_ALL, this);
            Button(root_, 22, 18, 100, 48, "返回", 2);
            title_ = Label(root_, "设置", 145, 26, 310, UiColor::Text);
            for (int i = 0; i < 5; ++i)
                rows_[i] = Button(root_, 22, 84 + 61 * i, 436, 54, "", 10 + i);
            for (int i = 0; i < 2; ++i) {
                nav_[i] =
                    Button(root_, 22 + i * 250, 391, 186, 48, i ? "下一页" : "上一页", 20 + i);
            }
            footer_ = Label(root_, "", 22, 445, 436, UiColor::Text2);
        }
        view_ = 0;
        theme_page_ = 0;
        touched_at_ = Now();
        lv_obj_remove_flag(root_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_move_foreground(root_);
        Render();
    }
    void Message(const char* text) { lv_label_set_text(footer_, text); }
    void Row(int i, const char* text, bool active = false) {
        auto* label = lv_obj_get_child(rows_[i], 0);
        lv_label_set_text(label, text);
        UiTheme::Get().Text(label, active ? UiColor::Primary : UiColor::Text);
        lv_obj_remove_flag(rows_[i], LV_OBJ_FLAG_HIDDEN);
    }
    void Render() {
        static const char* titles[] = {"设置", "主题", "音量", "亮度", "网络", "关于"};
        lv_label_set_text(title_, titles[view_]);
        for (auto* row : rows_)
            lv_obj_add_flag(row, LV_OBJ_FLAG_HIDDEN);
        for (auto* nav : nav_)
            lv_obj_add_flag(nav, LV_OBJ_FLAG_HIDDEN);
        Message("");
        char line[160];
        if (view_ == 0) {
            for (int i = 0; i < 5; ++i)
                Row(i, titles[i + 1]);
        } else if (view_ == 1) {
            auto& themes = UiTheme::Get();
            for (int row = 0; row < 5 && theme_page_ * 5 + row < themes.count(); ++row) {
                const int index = theme_page_ * 5 + row;
                std::snprintf(line, sizeof(line), "%s%s", themes.selected() == index ? "* " : "",
                              themes.palette(index).name);
                Row(row, line, themes.selected() == index);
            }
            if (theme_page_ > 0)
                lv_obj_remove_flag(nav_[0], LV_OBJ_FLAG_HIDDEN);
            if ((theme_page_ + 1) * 5 < themes.count())
                lv_obj_remove_flag(nav_[1], LV_OBJ_FLAG_HIDDEN);
            if (themes.TakeWarning())
                Message("部分主题无效，已用深海补全");
        } else if (view_ == 2 || view_ == 3) {
            std::snprintf(line, sizeof(line), "当前 %d%%", value_);
            Row(0, line);
            Row(1, "- 10");
            Row(2, "+ 10");
            Message(view_ == 2 ? "范围 0-80，0为本次静音" : "范围 10-100，夜间仍会熄屏");
        } else if (view_ == 4) {
            Row(0, "进入 Wi-Fi 配网");
            Row(1, "手机连接 Xiaozhi 热点");
            Row(2, "打开 192.168.4.1");
            Row(3, "先保存地址，再连接 Wi-Fi");
            Row(4, "保存后手动重启设备");
        } else {
            std::snprintf(line, sizeof(line), "固件 %s / UI 2.18",
                          esp_app_get_description()->version);
            Row(0, line);
            std::snprintf(line, sizeof(line), "ID %s", SystemInfo::GetMacAddress().c_str());
            Row(1, line);
            int level = 0;
            bool charging = false, discharging = false;
            if (Board::GetInstance().GetBatteryLevel(level, charging, discharging)) {
                std::snprintf(line, sizeof(line), "电量 %d%%%s", level, charging ? " 充电中" : "");
                Row(2, line);
            } else
                Row(2, "电量：未提供");
            uint64_t total = 0, free = 0;
            if (SdCard::GetInstance().IsMounted() &&
                esp_vfs_fat_info("/sdcard", &total, &free) == ESP_OK) {
                std::snprintf(line, sizeof(line), "SD剩余 %llu MiB",
                              static_cast<unsigned long long>(free / 1048576));
                Row(3, line);
            } else
                Row(3, "SD：未挂载或不可读");
            Row(4, "素材：内置版本未标注");
        }
    }
    void Action(int action) {
        touched_at_ = Now();
        if (action == 1) {
            Open();
            return;
        }
        if (!visible())
            return;
        if (action == 2) {
            if (view_ == 0)
                Close();
            else {
                view_ = 0;
                Render();
            }
            return;
        }
        if (action == 20 || action == 21) {
            if (view_ == 1) {
                theme_page_ = std::clamp(theme_page_ + (action == 20 ? -1 : 1), 0,
                                         (UiTheme::Get().count() - 1) / 5);
                Render();
            }
            return;
        }
        const int row = action - 10;
        if (row < 0 || row > 4)
            return;
        if (pending_) {
            Message("正在处理，请稍候");
            return;
        }
        if (view_ == 0) {
            view_ = row + 1;
            if (view_ == 2) {
                auto* codec = Board::GetInstance().GetAudioCodec();
                value_ = codec ? codec->output_volume() : 0;
            } else if (view_ == 3) {
                auto* light = Board::GetInstance().GetBacklight();
                value_ = light ? std::clamp<int>(light->brightness(), 10, 100) : 10;
            }
            Render();
        } else if (view_ == 1) {
            if (theme_page_ * 5 + row >= UiTheme::Get().count())
                return;
            if (UiTheme::Get().Select(theme_page_ * 5 + row))
                Render();
            else
                Message("主题未保存，请重试");
        } else if ((view_ == 2 || view_ == 3) && (row == 1 || row == 2)) {
            const int kind = view_;
            const int target = std::clamp(value_ + (row == 1 ? -10 : 10), kind == 2 ? 0 : 10,
                                          kind == 2 ? 80 : 100);
            pending_ = true;
            Message("正在处理…");
            Application::GetInstance().Schedule([this, kind, target]() {
                auto& board = Board::GetInstance();
                if (kind == 2 && board.GetAudioCodec()) {
                    board.GetAudioCodec()->SetOutputVolume(target);
                    result_.store(1);
                } else if (kind == 3 && board.GetBacklight()) {
                    board.GetBacklight()->SetBrightness(target, true);
                    result_.store(1);
                } else
                    result_.store(-1);
            });
            value_ = target;
        } else if (view_ == 4 && row == 0) {
            if (!Idle()) {
                Message("正在忙，请稍后重试");
                return;
            }
            pending_ = true;
            Application::GetInstance().Schedule([this]() {
                if (!Idle()) {
                    result_.store(-2);
                    return;
                }
#if CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16
                auto& wifi = static_cast<WifiBoard&>(Board::GetInstance());
                result_.store(wifi.EnterWifiConfigMode() ? 1 : -1);
#else
                result_.store(-1);
#endif
            });
            Message("正在请求配网…");
        }
    }
    static void Event(lv_event_t* e) {
        auto* self = static_cast<SettingsPanel*>(lv_event_get_user_data(e));
        const auto code = lv_event_get_code(e);
        if (code == LV_EVENT_PRESSED) {
            self->touched_at_ = self->pressed_at_ = Now();
            if (lv_indev_active())
                lv_indev_get_point(lv_indev_active(), &self->pressed_);
        } else if (code == LV_EVENT_PRESSING)
            self->touched_at_ = Now();
        else if (code == LV_EVENT_CLICKED) {
            lv_point_t point = self->pressed_;
            if (lv_indev_active())
                lv_indev_get_point(lv_indev_active(), &point);
            if (std::abs(point.x - self->pressed_.x) > 22 ||
                std::abs(point.y - self->pressed_.y) > 22 || Now() - self->pressed_at_ >= 500)
                return;
            auto* object = static_cast<lv_obj_t*>(lv_event_get_current_target(e));
            self->Action(
                static_cast<int>(reinterpret_cast<intptr_t>(lv_obj_get_user_data(object))));
        }
    }

    lv_obj_t* host_ = nullptr;
    lv_obj_t* root_ = nullptr;
    lv_obj_t* title_ = nullptr;
    lv_obj_t* footer_ = nullptr;
    lv_obj_t* rows_[5]{};
    lv_obj_t* nav_[2]{};
    const lv_font_t* font_ = nullptr;
    lv_point_t pressed_{};
    uint32_t pressed_at_ = 0, touched_at_ = 0;
    std::atomic<int> result_{0};
    int view_ = 0, theme_page_ = 0, value_ = 0;
    bool pending_ = false;
};

}  // namespace dafeiyu
