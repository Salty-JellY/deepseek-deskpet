// 大肥鱼桌宠 · 自定义 UI（v2）
// 依据 docs/02-ui-spec.md v1.6。只新增模块，不改上游 display/audio/protocols。

#include "dafeiyu_ui.h"

#include <esp_log.h>
#include <esp_system.h>
#include <esp_timer.h>

#include <cstdio>
#include <cstdlib>
#include <ctime>

#include "application.h"
#include "assets.h"
#include "fish_view.h"
#include "ctrl_client.h"
#include "device_state.h"
#include "device_clock.h"
#include "night_display.h"
#include "alarm_controller.h"
#include "offline_cache.h"

LV_FONT_DECLARE(font_d1_120);
LV_FONT_DECLARE(font_d2_96);

namespace {

constexpr const char* TAG = "DafeiyuUi";

// ADR-007: semantic style references keep every existing widget in the selected palette.
using dafeiyu::UiColor;
using dafeiyu::UiTheme;
constexpr auto kBg = UiColor::Bg;
constexpr auto kCard = UiColor::Card;
constexpr auto kCard2 = UiColor::Card2;
constexpr auto kLine = UiColor::Line;
constexpr auto kPrimary = UiColor::Primary;
constexpr auto kAccent = UiColor::Accent;
constexpr auto kText = UiColor::Text;
constexpr auto kText2 = UiColor::Text2;
constexpr auto kText3 = UiColor::Text3;
constexpr auto kDanger = UiColor::Danger;
constexpr auto kOnPrimary = UiColor::OnPrimary;

constexpr int kScreenW = 480;
constexpr int kScreenH = 480;
constexpr int kSwipeMin = 40;      // 手势最小位移
constexpr int kIdleReturnMs = 30000;

uint32_t now_ms()
{
    return static_cast<uint32_t>(esp_timer_get_time() / 1000);
}

}  // namespace

DafeiyuUi& DafeiyuUi::GetInstance()
{
    static DafeiyuUi instance;
    return instance;
}

void DafeiyuUi::Start()
{
    lv_async_call(AsyncBuild, this);
}

void DafeiyuUi::AsyncBuild(void* arg)
{
    auto* self = static_cast<DafeiyuUi*>(arg);
    if (self == nullptr || self->built_) {
        return;
    }
    self->Build();
}

const lv_font_t* LoadOneFont(const char* asset_name)
{
    void* ptr = nullptr;
    size_t size = 0;
    if (!Assets::GetInstance().GetAssetData(asset_name, ptr, size) || ptr == nullptr || size == 0) {
        ESP_LOGW("DafeiyuUi", "font asset missing: %s", asset_name);
        return nullptr;
    }
    lv_font_t* font = lv_binfont_create_from_buffer(ptr, static_cast<uint32_t>(size));
    if (font == nullptr) {
        ESP_LOGW("DafeiyuUi", "font asset invalid: %s (%u bytes)", asset_name,
                 static_cast<unsigned>(size));
        return nullptr;
    }
    ESP_LOGI("DafeiyuUi", "font loaded: %s (%u KB)", asset_name,
             static_cast<unsigned>(size / 1024));
    return font;
}
// 中文字库从 assets 分区加载（bin + mmap）；失败则回落到内置小字体，保证不崩
void DafeiyuUi::LoadAssetFonts()
{
    font_c1_ = LoadOneFont("font_c1_44.bin");
    font_c2_ = LoadOneFont("font_c2_30.bin");
    font_c3_ = LoadOneFont("font_c3_22.bin");
    if (font_c1_ == nullptr) {
        font_c1_ = &lv_font_montserrat_14;
    }
    if (font_c2_ == nullptr) {
        font_c2_ = &lv_font_montserrat_14;
    }
    if (font_c3_ == nullptr) {
        font_c3_ = &lv_font_montserrat_14;
    }
}

lv_obj_t* DafeiyuUi::MakeLabel(lv_obj_t* parent, const lv_font_t* font, UiColor color, int x, int y)
{
    lv_obj_t* label = lv_label_create(parent);
    lv_obj_set_style_text_font(label, font, 0);
    UiTheme::Get().Text(label, color);
    lv_obj_set_pos(label, x, y);
    return label;
}

lv_obj_t* DafeiyuUi::MakeCard(lv_obj_t* parent, int x, int y, int w, int h, int radius,
                              UiColor bg, UiColor border)
{
    lv_obj_t* card = lv_obj_create(parent);
    lv_obj_remove_style_all(card);
    lv_obj_set_size(card, w, h);
    lv_obj_set_pos(card, x, y);
    UiTheme::Get().Background(card, bg);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(card, radius, 0);
    lv_obj_set_style_border_width(card, 1, 0);
    UiTheme::Get().Border(card, border);
    lv_obj_remove_flag(card, LV_OBJ_FLAG_SCROLLABLE);
    return card;
}

bool DafeiyuUi::PageHasSub(int page_index) const
{
    return page_index >= 0 && page_index < 4 && has_sub_[page_index];
}

// 页面 = page(480×480 可视) → vwrap(480×960) → [第一屏 480×480][第二屏 480×480]
lv_obj_t* DafeiyuUi::MakePageWithSub(lv_obj_t* strip_parent, int page_index, bool has_sub,
                                     lv_obj_t** sub_out)
{
    lv_obj_t* page = lv_obj_create(strip_parent);
    lv_obj_remove_style_all(page);
    lv_obj_set_size(page, kScreenW, kScreenH);
    lv_obj_set_pos(page, page_index * kScreenW, 0);
    UiTheme::Get().Background(page, kBg);
    lv_obj_set_style_bg_opa(page, LV_OPA_COVER, 0);
    lv_obj_remove_flag(page, LV_OBJ_FLAG_SCROLLABLE);
    pages_[page_index] = page;

    lv_obj_t* vwrap = lv_obj_create(page);
    lv_obj_remove_style_all(vwrap);
    lv_obj_set_size(vwrap, kScreenW, has_sub ? kScreenH * 2 : kScreenH);
    lv_obj_set_pos(vwrap, 0, 0);
    lv_obj_remove_flag(vwrap, LV_OBJ_FLAG_SCROLLABLE);
    vwrap_[page_index] = vwrap;

    if (has_sub) {
        lv_obj_t* sub = lv_obj_create(vwrap);
        lv_obj_remove_style_all(sub);
        lv_obj_set_size(sub, kScreenW, kScreenH);
        lv_obj_set_pos(sub, 0, kScreenH);
        UiTheme::Get().Background(sub, kBg);
        lv_obj_set_style_bg_opa(sub, LV_OPA_COVER, 0);
        lv_obj_remove_flag(sub, LV_OBJ_FLAG_SCROLLABLE);
        if (sub_out != nullptr) {
            *sub_out = sub;
        }
    } else if (sub_out != nullptr) {
        *sub_out = nullptr;
    }
    has_sub_[page_index] = has_sub;
    return vwrap;
}

void DafeiyuUi::Build()
{
    UiTheme::Get().Init();
    LoadAssetFonts();

    screen_ = lv_scr_act();

    root_ = lv_obj_create(screen_);
    lv_obj_remove_style_all(root_);
    lv_obj_set_size(root_, kScreenW, kScreenH);
    lv_obj_set_pos(root_, 0, 0);
    UiTheme::Get().Background(root_, kBg);
    lv_obj_set_style_bg_opa(root_, LV_OPA_COVER, 0);
    lv_obj_remove_flag(root_, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_move_foreground(root_);

    strip_ = lv_obj_create(root_);
    lv_obj_remove_style_all(strip_);
    lv_obj_set_size(strip_, kScreenW * 4, kScreenH);
    lv_obj_set_pos(strip_, 0, 0);
    lv_obj_remove_flag(strip_, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t* sub = nullptr;
    BuildMainPage(MakePageWithSub(strip_, 0, false, &sub));
    BuildCalendarPage(MakePageWithSub(strip_, 1, false, &sub));   // 日历不再有待办栏
    BuildTodoPage(MakePageWithSub(strip_, 2, true, &sub));        // 待办：动态分页容器
    BuildWeatherPage(MakePageWithSub(strip_, 3, true, &sub));

    BuildWeatherSubPage(sub);

    BuildDots();
    BuildListeningDot();
    InitTodoData();
    RefreshTodoLists();

    AttachGesturesRecursive(root_);
    AttachGesturesRecursive(strip_);
    for (int i = 0; i < 4; ++i) {
        AttachGesturesRecursive(vwrap_[i]);
        AttachGestures(dots_[i]);
    }

    // Create after the generic gesture traversal so button labels remain non-clickable.
    settings_panel_.CreateEntry(vwrap_[0], root_, font_c3_);

    tick_timer_ = lv_timer_create(OnTick, 1000, this);
    raise_timer_ = lv_timer_create(OnRaiseTimer, 250, this);
    last_interaction_ms_ = now_ms();
    built_ = true;

    UpdateClock();
    UpdateDots();
    ESP_LOGI(TAG, "UI v2 built (5 font tiers, sub-screens), free heap=%u",
             static_cast<unsigned>(esp_get_free_heap_size()));
}

// ---------------- 主界面 ----------------
void DafeiyuUi::BuildMainPage(lv_obj_t* parent)
{
    wifi_label_ = MakeLabel(parent, font_c3_, kText3, 14, 12);
    lv_obj_set_style_text_font(wifi_label_, &lv_font_montserrat_14, 0);
    lv_label_set_text(wifi_label_, LV_SYMBOL_WARNING);
    battery_label_ = MakeLabel(parent, font_c3_, kText3, 48, 12);
    lv_obj_set_style_text_font(battery_label_, &lv_font_montserrat_14, 0);
    lv_label_set_text(battery_label_, "?");
    UiTheme::Get().Status(wifi_label_);
    UiTheme::Get().Status(battery_label_);

    time_label_ = lv_label_create(parent);
    lv_obj_set_style_text_font(time_label_, &font_d1_120, 0);
    UiTheme::Get().Text(time_label_, kText);
    lv_obj_set_style_text_letter_space(time_label_, -3, 0);
    lv_label_set_text(time_label_, "--:--");
    lv_obj_set_width(time_label_, kScreenW);
    lv_obj_set_style_text_align(time_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_pos(time_label_, 0, 12);

    date_label_ = lv_label_create(parent);
    lv_obj_set_style_text_font(date_label_, font_c2_, 0);
    UiTheme::Get().Text(date_label_, kText2);
    lv_obj_set_style_text_letter_space(date_label_, 2, 0);
    lv_label_set_text(date_label_, "");
    lv_obj_set_width(date_label_, kScreenW);
    lv_obj_set_style_text_align(date_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_pos(date_label_, 0, 168);

    prompt_label_ = lv_label_create(parent);
    lv_obj_set_style_text_font(prompt_label_, font_c3_, 0);
    UiTheme::Get().Text(prompt_label_, kText2);
    lv_label_set_text(prompt_label_, "等待后端同步");
    lv_obj_set_width(prompt_label_, kScreenW);
    lv_obj_set_style_text_align(prompt_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_pos(prompt_label_, 0, 414);

    // 鲸鱼娘视图（T7）：素材来自 SD /pet/<state>/，缺失时显示兜底占位
    FishView::GetInstance().Create(parent, (kScreenW - 200) / 2, 208, 200);
}

// ---------------- 日历 ----------------
void DafeiyuUi::BuildCalendarPage(lv_obj_t* parent)
{
    static const char* kWeekHead[] = {"一", "二", "三", "四", "五", "六", "日"};
    calendar_month_label_ = MakeLabel(parent, font_c1_, kText, 26, 36);
    lv_obj_set_width(calendar_month_label_, kScreenW - 52);
    calendar_cached_label_ = MakeLabel(parent, font_c3_, kAccent, 26, 86);
    lv_label_set_text(calendar_cached_label_, "");
    const int margin = 22;
    const int col_w = (kScreenW - 2 * margin) / 7;
    for (int i = 0; i < 7; ++i) {
        lv_obj_t* w = MakeLabel(parent, font_c3_, kText2, margin + i * col_w, 112);
        lv_obj_set_width(w, col_w);
        lv_obj_set_style_text_align(w, LV_TEXT_ALIGN_CENTER, 0);
        lv_label_set_text(w, kWeekHead[i]);
    }

    for (int i = 0; i < 31; ++i) {
        lv_obj_t* cell = MakeCard(parent, 0, 0, 44, 44, 22, kPrimary, kPrimary);
        lv_obj_set_style_border_width(cell, 0, 0);
        calendar_cells_[i] = cell;
        lv_obj_t* number = MakeLabel(cell, font_c2_, kText, 0, 2);
        lv_obj_set_width(number, 44);
        lv_obj_set_style_text_align(number, LV_TEXT_ALIGN_CENTER, 0);
        lv_label_set_text_fmt(number, "%d", i + 1);
        calendar_numbers_[i] = number;
        lv_obj_t* dot = MakeCard(cell, 20, 40, 4, 4, 2, kAccent, kAccent);
        lv_obj_set_style_border_width(dot, 0, 0);
        calendar_event_dots_[i] = dot;
    }
    RefreshCalendar(true);
}

void DafeiyuUi::RefreshCalendar(bool force) {
    if (calendar_month_label_ == nullptr) {
        return;
    }
    const time_t now = time(nullptr);
    struct tm tm_now{};
    localtime_r(&now, &tm_now);
    const bool time_valid = tm_now.tm_year >= 120;
    const dafeiyu::CalendarMonth current =
        time_valid ? dafeiyu::CalendarMonth{tm_now.tm_year + 1900, tm_now.tm_mon + 1}
                   : dafeiyu::CalendarMonth{};
    const int today_key =
        time_valid ? current.year * 10000 + current.month * 100 + tm_now.tm_mday : 0;
    if (!force && today_key == calendar_today_key_) {
        return;
    }

    // 校时后及当前月跨月时跟随真实日期；用户浏览其他月份时保留其视图。
    const dafeiyu::CalendarMonth previous = {calendar_today_key_ / 10000,
                                             (calendar_today_key_ / 100) % 100};
    if (!calendar_view_.IsValid() ||
        (time_valid && (calendar_today_key_ <= 0 || calendar_view_ == previous))) {
        calendar_view_ = current.IsValid() ? current : calendar_data_month_;
    }
    calendar_today_key_ = today_key;
    lv_label_set_text(calendar_cached_label_,
        cached_topics_ & dafeiyu::OfflineCache::kCalendar ? "离线缓存" : "");
    if (!calendar_view_.IsValid()) {
        lv_label_set_text(calendar_month_label_, "-- 年 -- 月");
    } else {
        lv_label_set_text_fmt(calendar_month_label_, "%d 年 %d 月", calendar_view_.year,
                              calendar_view_.month);
    }

    const int lead = calendar_view_.MondayOffset();
    const int days = calendar_view_.Days();
    const bool show_events = calendar_view_ == calendar_data_month_;
    for (int i = 0; i < 31; ++i) {
        lv_obj_t* cell = calendar_cells_[i];
        if (i >= days) {
            lv_obj_add_flag(cell, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        const int index = lead + i;
        lv_obj_set_pos(cell, 22 + (index % 7) * 62 + 9, 148 + (index / 7) * 48);
        lv_obj_remove_flag(cell, LV_OBJ_FLAG_HIDDEN);
        const bool today = time_valid && calendar_view_ == current && i + 1 == tm_now.tm_mday;
        lv_obj_set_style_bg_opa(cell, today ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
        UiTheme::Get().Text(calendar_numbers_[i], today ? kOnPrimary : kText);
        if (show_events && (calendar_event_days_ & (uint32_t{1} << i)) != 0) {
            lv_obj_remove_flag(calendar_event_dots_[i], LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(calendar_event_dots_[i], LV_OBJ_FLAG_HIDDEN);
        }
    }
    ESP_LOGI(TAG, "calendar view: %04d-%02d today=%d event_data=%04d-%02d", calendar_view_.year,
             calendar_view_.month, today_key, calendar_data_month_.year,
             calendar_data_month_.month);
}

// ---------------- 待办（v2.2：全量列表，按时间排序，已完成排最后） ----------------
void DafeiyuUi::InitTodoData()
{
    // Only a backend snapshot may populate business data. Cold offline boot is unknown.
    if (!got_server_todo_) {
        todo_total_ = 0;
        todo_server_total_ = -1;
        todo_server_open_ = -1;
    }
    ReorderTodos();
}

void DafeiyuUi::ReorderTodos()
{
    // v2.4：只按时间（order）排序；已完成不特殊对待、不挪位。
    // 已完成的离场交给每天固定时间清理（后端 todos.cleanup_daily）。
    for (int i = 0; i < todo_total_; ++i) {
        todo_order_[i] = i;
    }
    for (int i = 0; i < todo_total_; ++i) {
        for (int j = i + 1; j < todo_total_; ++j) {
            if (todos_[todo_order_[j]].order < todos_[todo_order_[i]].order) {
                const int tmp = todo_order_[i];
                todo_order_[i] = todo_order_[j];
                todo_order_[j] = tmp;
            }
        }
    }
}

// 往 container 里渲染一屏条目；返回实际渲染条数

void DafeiyuUi::AttachTodoRowClick(lv_obj_t* obj, int index)
{
    if (obj == nullptr) {
        return;
    }
    lv_obj_set_user_data(obj, reinterpret_cast<void*>(static_cast<intptr_t>(index)));
    lv_obj_add_event_cb(obj, OnTodoCheckbox, LV_EVENT_CLICKED, this);
    const uint32_t count = lv_obj_get_child_count(obj);
    for (uint32_t i = 0; i < count; ++i) {
        AttachTodoRowClick(lv_obj_get_child(obj, static_cast<int32_t>(i)), index);
    }
}

void DafeiyuUi::SetSlotIndex(TodoSlot& slot, int index)
{    void* data = reinterpret_cast<void*>(static_cast<intptr_t>(index));
    lv_obj_set_user_data(slot.row, data);
    lv_obj_set_user_data(slot.box, data);
    lv_obj_set_user_data(slot.tick, data);
    lv_obj_set_user_data(slot.title, data);
    lv_obj_set_user_data(slot.due, data);
}

// 刷新：只改固定槽位的内容与 user_data，不删建对象（避免命中残留旧行）
void DafeiyuUi::RefreshTodoLists()
{
    int screens = (todo_total_ + kTodoRowsPerScreen - 1) / kTodoRowsPerScreen;
    if (screens < 1) {
        screens = 1;
    }
    if (screens > kTodoMaxScreens) {
        screens = kTodoMaxScreens;
    }
    todo_screen_count_ = screens;
    if (todo_screen_ >= screens) {
        todo_screen_ = screens - 1;
    }
    if (todo_screen_ < 0) {
        todo_screen_ = 0;
    }

    int open = 0;
    for (int i = 0; i < todo_total_; ++i) {
        if (!todos_[i].done) {
            ++open;
        }
    }

    for (int i = 0; i < kTodoMaxScreens; ++i) {
        lv_obj_t* screen = todo_screens_[i];
        if (screen == nullptr) {
            continue;
        }
        if (i >= screens) {
            lv_obj_add_flag(screen, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        lv_obj_remove_flag(screen, LV_OBJ_FLAG_HIDDEN);
        if (todo_count_labels_[i] != nullptr) {
            const int all_open = todo_server_open_ >= 0 ? todo_server_open_ : open;
            if (todo_delivery_.waiting()) {
                lv_label_set_text(todo_count_labels_[i], "正在同步…");
            } else if (cached_topics_ & dafeiyu::OfflineCache::kTodo) {
                lv_label_set_text_fmt(todo_count_labels_[i], "离线缓存 %d/%d", todo_total_, todo_server_total_);
            } else if (!got_server_todo_) {
                lv_label_set_text(todo_count_labels_[i], "等待同步");
            } else if (todo_server_total_ > todo_total_) {
                lv_label_set_text_fmt(todo_count_labels_[i], "显示%d/%d · 未完%d", todo_total_,
                                      todo_server_total_, all_open);
            } else {
                lv_label_set_text_fmt(todo_count_labels_[i], "未完成 %d 件", all_open);
            }
        }

        for (int r = 0; r < kTodoRowsPerScreen; ++r) {
            TodoSlot& slot = todo_slots_[i][r];
            if (slot.row == nullptr) {
                continue;
            }
            const int item = i * kTodoRowsPerScreen + r;
            if (item >= todo_total_) {
                lv_obj_add_flag(slot.row, LV_OBJ_FLAG_HIDDEN);
                SetSlotIndex(slot, -1);
                continue;
            }
            const int idx = todo_order_[item];
            const bool pending = todo_delivery_.waiting() && todo_delivery_.id() == todos_[idx].id;
            const bool done = pending ? todo_delivery_.confirmed(idx) : todos_[idx].done;
            lv_obj_remove_flag(slot.row, LV_OBJ_FLAG_HIDDEN);
            lv_label_set_text(slot.title, todos_[idx].title);
            UiTheme::Get().Text(slot.title, pending ? kAccent : done ? kText3 : kText);
            lv_obj_set_style_text_decor(slot.title,
                                        done ? LV_TEXT_DECOR_STRIKETHROUGH : LV_TEXT_DECOR_NONE, 0);
            lv_label_set_text(slot.due, todos_[idx].due);
            UiTheme::Get().Background(slot.box, done ? kPrimary : kCard);
            UiTheme::Get().Border(slot.box, done ? kPrimary : kText3);
            if (done) {
                lv_obj_remove_flag(slot.tick, LV_OBJ_FLAG_HIDDEN);
            } else {
                lv_obj_add_flag(slot.tick, LV_OBJ_FLAG_HIDDEN);
            }
            SetSlotIndex(slot, idx);
            ESP_LOGI(TAG, "todo slot p%d r%d -> item %d '%s'%s", i, r, idx, todos_[idx].title,
                     done ? " (done)" : "");
        }
    }

    if (vwrap_[2] != nullptr) {
        lv_obj_set_size(vwrap_[2], kScreenW, screens * kScreenH);
        lv_anim_delete(vwrap_[2], nullptr);
        lv_obj_set_y(vwrap_[2], -todo_screen_ * kScreenH);
    }
}

void DafeiyuUi::BuildTodoPage(lv_obj_t* parent)
{
    (void)parent;   // vwrap_[2] 已由 MakePageWithSub 建好
    for (int i = 0; i < kTodoMaxScreens; ++i) {
        BuildTodoScreen(i);
    }
}

void DafeiyuUi::BuildTodoScreen(int index)
{
    if (vwrap_[2] == nullptr || index < 0 || index >= kTodoMaxScreens) {
        return;
    }
    lv_obj_t* screen = lv_obj_create(vwrap_[2]);
    lv_obj_remove_style_all(screen);
    lv_obj_set_size(screen, kScreenW, kScreenH);
    lv_obj_set_pos(screen, 0, index * kScreenH);
    UiTheme::Get().Background(screen, kBg);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(screen, LV_OBJ_FLAG_HIDDEN);
    todo_screens_[index] = screen;

    // 每屏都有同样的页头（"待办"）
    lv_label_set_text(MakeLabel(screen, font_c1_, kText, 26, 36), "待办");
    todo_count_labels_[index] = MakeLabel(screen, font_c3_, kText2, 154, 52);
    lv_obj_set_width(todo_count_labels_[index], 300);
    lv_obj_set_style_text_align(todo_count_labels_[index], LV_TEXT_ALIGN_RIGHT, 0);
    lv_label_set_long_mode(todo_count_labels_[index], LV_LABEL_LONG_MODE_DOTS);
    lv_label_set_text(todo_count_labels_[index], "0 件");

    for (int r = 0; r < kTodoRowsPerScreen; ++r) {
        TodoSlot& slot = todo_slots_[index][r];
        const int y = 100 + r * 112;
        slot.row = MakeCard(screen, 22, y, kScreenW - 44, 96, 15, kCard, kLine);
        slot.box = MakeCard(slot.row, 16, 33, 30, 30, 8, kCard, kText3);
        lv_obj_set_style_border_width(slot.box, 2, 0);
        slot.tick = MakeLabel(slot.box, font_c3_, kOnPrimary, 4, 2);
        lv_label_set_text(slot.tick, LV_SYMBOL_OK);
        lv_obj_add_flag(slot.tick, LV_OBJ_FLAG_HIDDEN);
        slot.title = MakeLabel(slot.row, font_c2_, kText, 62, 14);
        slot.due = MakeLabel(slot.row, font_c3_, kText2, 62, 56);
        AttachTodoRowClick(slot.row, -1);
        lv_obj_add_flag(slot.row, LV_OBJ_FLAG_HIDDEN);
    }
}
void DafeiyuUi::SetTodoScreen(int index, bool animated)
{
    if (vwrap_[2] == nullptr) {
        return;
    }
    if (index < 0) {
        index = 0;
    }
    if (index >= todo_screen_count_) {
        index = todo_screen_count_ - 1;
    }
    if (index < 0) {
        index = 0;
    }
    todo_screen_ = index;
    const int target_y = -index * kScreenH;

    if (!animated) {
        lv_obj_set_y(vwrap_[2], target_y);
        return;
    }
    lv_anim_t anim;
    lv_anim_init(&anim);
    lv_anim_set_var(&anim, vwrap_[2]);
    lv_anim_set_exec_cb(&anim, reinterpret_cast<lv_anim_exec_xcb_t>(lv_obj_set_y));
    lv_anim_set_values(&anim, lv_obj_get_y(vwrap_[2]), target_y);
    lv_anim_set_duration(&anim, 220);
    lv_anim_set_path_cb(&anim, lv_anim_path_ease_out);
    lv_anim_start(&anim);
}

// 页 3：天气（v2.2：去掉时间，整页给天气；详细指标在下滑第二屏）
void DafeiyuUi::BuildWeatherPage(lv_obj_t* parent)
{
    lv_label_set_text(MakeLabel(parent, font_c3_, kText2, 26, 36), "武汉 · 华中科技大学");
    weather_offline_ = MakeLabel(parent, font_c3_, kText2, 358, 36);
    lv_label_set_text(weather_offline_, "离线");

    lv_obj_t* card = MakeCard(parent, 22, 78, kScreenW - 44, 290, 20, kCard, kLine);
    weather_temp_ = MakeLabel(card, &font_d2_96, kText, 24, 20);
    lv_label_set_text(weather_temp_, "--");
    lv_label_set_text(MakeLabel(card, font_c2_, kText, 112, 50), "°");
    weather_text_ = MakeLabel(card, font_c2_, kText2, 24, 120);
    lv_obj_set_width(weather_text_, 388);
    lv_label_set_long_mode(weather_text_, LV_LABEL_LONG_DOT);
    lv_label_set_text(weather_text_, "等待数据");
    weather_highlow_ = MakeLabel(card, font_c3_, kText2, 24, 160);
    lv_label_set_text(weather_highlow_, "");

    const int w = (kScreenW - 44 - 48 - 16) / 3;
    for (int i = 0; i < 3; ++i) {
        lv_obj_t* cell = MakeCard(card, 24 + i * (w + 8), 200, w, 66, 12, kCard2, kLine);
        weather_day_names_[i] = MakeLabel(cell, font_c3_, kText2, 12, 6);
        lv_label_set_text(weather_day_names_[i], "--");
        weather_days_[i] = MakeLabel(cell, font_c2_, kText, 12, 30);
        lv_label_set_text(weather_days_[i], "--");
    }

    weather_updated_ = MakeLabel(parent, font_c3_, kText3, 0, 392);
    lv_obj_set_width(weather_updated_, kScreenW);
    lv_obj_set_style_text_align(weather_updated_, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_text(weather_updated_, "等待后端数据 · 数据源 open-meteo");
}

void DafeiyuUi::BuildWeatherSubPage(lv_obj_t* sub)
{
    if (sub == nullptr) {
        return;
    }
    lv_label_set_text(MakeLabel(sub, font_c1_, kText, 26, 36), "天气详情");

    static const char* kRows[] = {"最高 / 最低", "降水概率", "风", "湿度", "日出 / 日落"};
    int y = 108;
    for (int i = 0; i < 5; ++i) {
        lv_obj_t* line = MakeCard(sub, 22, y, kScreenW - 44, 54, 12, kCard, kLine);
        lv_label_set_text(MakeLabel(line, font_c3_, kText2, 16, 16), kRows[i]);
        lv_obj_t* val = MakeLabel(line, font_c2_, kText, 240, 10);
        lv_obj_set_width(val, 200);
        lv_obj_set_style_text_align(val, LV_TEXT_ALIGN_RIGHT, 0);
        lv_label_set_text(val, "--");
        weather_details_[i] = val;
        y += 54 + 10;
    }
    lv_label_set_text(MakeLabel(sub, font_c3_, kText3, 26, 430), "数据源 open-meteo");
}

// ---------------- 页点 / 红点 ----------------
void DafeiyuUi::BuildDots()
{
    const int gap = 7;
    const int total = 4 * 6 + 3 * gap + 12;
    int x = (kScreenW - total) / 2;
    for (int i = 0; i < 4; ++i) {
        dots_[i] = lv_obj_create(root_);
        lv_obj_remove_style_all(dots_[i]);
        lv_obj_set_style_bg_opa(dots_[i], LV_OPA_COVER, 0);
        lv_obj_set_style_radius(dots_[i], LV_RADIUS_CIRCLE, 0);
        UiTheme::Get().Background(dots_[i], kText3);
        lv_obj_set_size(dots_[i], 6, 6);
        lv_obj_set_pos(dots_[i], x, 459);
        x += 6 + gap;
    }
}

void DafeiyuUi::BuildListeningDot()
{
    // 全页通用红点（§3.6 v2.2）：右上角 9px 红点 + "LISTENING"，不显示计时
    listen_dot_ = lv_obj_create(root_);
    lv_obj_remove_style_all(listen_dot_);
    lv_obj_set_size(listen_dot_, 9, 9);
    lv_obj_set_style_radius(listen_dot_, LV_RADIUS_CIRCLE, 0);
    UiTheme::Get().Background(listen_dot_, kDanger);
    lv_obj_set_style_bg_opa(listen_dot_, LV_OPA_COVER, 0);
    lv_obj_set_pos(listen_dot_, kScreenW - 154, 26);
    lv_obj_add_flag(listen_dot_, LV_OBJ_FLAG_HIDDEN);

    listen_label_ = lv_label_create(root_);
    lv_obj_set_style_text_font(listen_label_, font_c3_, 0);
    UiTheme::Get().Text(listen_label_, kDanger);
    lv_obj_set_width(listen_label_, 130);
    lv_obj_set_style_text_align(listen_label_, LV_TEXT_ALIGN_RIGHT, 0);
    lv_obj_set_pos(listen_label_, kScreenW - 140, 16);
    lv_label_set_text(listen_label_, "LISTENING");
    lv_obj_add_flag(listen_label_, LV_OBJ_FLAG_HIDDEN);
}

void DafeiyuUi::UpdateDots()
{
    const int gap = 7;
    const int total = 4 * 6 + 3 * gap + 12;
    int x = (kScreenW - total) / 2;
    for (int i = 0; i < 4; ++i) {
        const bool active = (i == page_);
        lv_obj_set_size(dots_[i], active ? 18 : 6, 6);
        UiTheme::Get().Background(dots_[i], active ? kPrimary : kText3);
        lv_obj_set_pos(dots_[i], x, 459);
        x += (active ? 18 : 6) + gap;
    }
}

void DafeiyuUi::UpdateListeningDot()
{
    const DeviceState state = Application::GetInstance().GetDeviceState();
    const bool listening = (state == kDeviceStateListening);
    if (listening == listening_) {
        return;
    }
    listening_ = listening;
    if (listening) {
        lv_obj_remove_flag(listen_dot_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_flag(listen_label_, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(listen_dot_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(listen_label_, LV_OBJ_FLAG_HIDDEN);
    }
    ESP_LOGI(TAG, "listening %s", listening ? "start" : "stop");
}

// 设备状态 → 鲸鱼娘表情（T7）
void DafeiyuUi::UpdateFishState()
{
    const DeviceState state = Application::GetInstance().GetDeviceState();
    FishState fish = FishState::kIdle;
    switch (state) {
        case kDeviceStateListening:
            fish = FishState::kListen;
            break;
        case kDeviceStateSpeaking:
            fish = FishState::kSpeak;
            break;
        case kDeviceStateConnecting:
        case kDeviceStateWifiConfiguring:
        case kDeviceStateActivating:
        case kDeviceStateUpgrading:
            fish = FishState::kThink;
            break;
        case kDeviceStateFatalError:
            fish = FishState::kError;
            break;
        default:
            fish = FishState::kIdle;
            break;
    }
    FishView::GetInstance().SetState(fish);
}

// ---------------- 时钟刷新（v2.2：只剩主界面时间与日期） ----------------
void DafeiyuUi::UpdateClock()
{
    time_t now = time(nullptr);
    struct tm tm_now {};
    localtime_r(&now, &tm_now);

    if (tm_now.tm_year < 120) {
        lv_label_set_text(time_label_, "--:--");
        lv_label_set_text(date_label_, "");
        return;
    }

    if (tm_now.tm_min != last_minute_) {
        last_minute_ = tm_now.tm_min;
        char buf[8];
        snprintf(buf, sizeof(buf), "%02d:%02d", tm_now.tm_hour, tm_now.tm_min);
        lv_label_set_text(time_label_, buf);
        static const char* kWeek[] = {"日", "一", "二", "三", "四", "五", "六"};
        lv_label_set_text_fmt(date_label_, "%d月%d日 周%s", tm_now.tm_mon + 1, tm_now.tm_mday,
                              kWeek[tm_now.tm_wday]);
    }
}

// ---------------- 定时器 ----------------
void DafeiyuUi::UpdateDeviceStatus()
{
    const bool online = CtrlClient::GetInstance().connected();
    if (!status_initialized_ || online != backend_online_) {
        backend_online_ = online;
        lv_label_set_text(wifi_label_, online ? LV_SYMBOL_WIFI : LV_SYMBOL_WARNING);
        UiTheme::Get().Text(wifi_label_, online ? kPrimary : kAccent);
    }
    const bool offline = !online || weather_stale_;
    if (!status_initialized_ || offline != weather_offline_state_) {
        weather_offline_state_ = offline;
        lv_obj_set_style_opa(pages_[3], offline ? LV_OPA_40 : LV_OPA_COVER, 0);
        if (offline) lv_obj_remove_flag(weather_offline_, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(weather_offline_, LV_OBJ_FLAG_HIDDEN);
    }
    if (!status_initialized_ || now_ms() - battery_read_at_ >= 10000) {
        battery_read_at_ = now_ms();
        int level = 0;
        bool charging = false, discharging = false;
        if (Board::GetInstance().GetBatteryLevel(level, charging, discharging))
            SetBattery(level, charging);
        else lv_label_set_text(battery_label_, "?");
    }
    status_initialized_ = true;
}

void DafeiyuUi::OnTick(lv_timer_t* t)
{
    auto* self = static_cast<DafeiyuUi*>(lv_timer_get_user_data(t));
    if (self == nullptr || !self->built_) {
        return;
    }
    self->RestoreOfflineCache();
    self->UpdateClock();
    self->UpdateDeviceStatus();
    self->RefreshCalendar();
    self->UpdateListeningDot();
    self->UpdateFishState();

    if (self->settings_panel_.Tick()) self->ShowPage(0, true);
    if (self->settings_panel_.visible()) {
        // Keep the recording indicator visible above this fullscreen overlay.
        lv_obj_move_foreground(self->listen_dot_);
        lv_obj_move_foreground(self->listen_label_);
        return;
    }

    if (self->page_ != 0 && now_ms() - self->last_interaction_ms_ > kIdleReturnMs) {
        ESP_LOGI(TAG, "idle 30s -> back to main page");
        self->ShowPage(0, true);
    }
}

void DafeiyuUi::RaiseAboveUpstream()
{
    if (root_ == nullptr) {
        return;
    }
    lv_obj_t* parent = lv_obj_get_parent(root_);
    if (parent == nullptr) {
        return;
    }
    const uint32_t count = lv_obj_get_child_count(parent);
    if (count == 0) {
        return;
    }
    if (lv_obj_get_child(parent, static_cast<int32_t>(count) - 1) != root_) {
        lv_obj_move_foreground(root_);
    }
}

void DafeiyuUi::OnRaiseTimer(lv_timer_t* t) {
    auto* self = static_cast<DafeiyuUi*>(lv_timer_get_user_data(t));
    if (self != nullptr && self->built_) {
        self->UpdateTodoPending();
        self->UpdateAlarmBanner();
        self->UpdateNightDisplay();
        if (dafeiyu::NightDisplay::GetInstance().blanked()) {
            return;
        }
        self->RaiseAboveUpstream();
    }
}

void DafeiyuUi::UpdateNightDisplay() {
    auto& night = dafeiyu::NightDisplay::GetInstance();
    if (!night.configured()) {
        return;
    }
    const int minute = dafeiyu::device_clock::LocalMinute(time(nullptr));
    auto& app = Application::GetInstance();
    const bool busy = app.GetDeviceState() != kDeviceStateIdle || app.IsPttRequested() || app.AwaitingVoiceReply() ||
                      !app.GetAudioService().IsIdle();
    const auto changed =
        night.Tick(minute, busy, static_cast<uint64_t>(esp_timer_get_time() / 1000));
    if (changed == dafeiyu::NightDisplay::Change::kFailed) {
        ESP_LOGW(TAG, "night display transition failed; retrying at most once/s");
        return;
    }
    if (changed == dafeiyu::NightDisplay::Change::kNone) {
        return;
    }
    const bool blanked = night.blanked();
    if (blanked) settings_panel_.Close();
    touching_ = false;
    last_todo_tap_idx_ = -1;
    last_todo_tap_ms_ = 0;
    FishView::GetInstance().SetSuspended(blanked);
    if (blanked) {
        lv_timer_pause(tick_timer_);
    } else {
        last_minute_ = -1;
        last_interaction_ms_ = now_ms();
        UpdateClock();
        UpdateListeningDot();
        UpdateFishState();
        lv_timer_resume(tick_timer_);
        lv_obj_invalidate(screen_);
    }
    ESP_LOGI(TAG, "night display: %s local=%02d:%02d busy=%d", blanked ? "off" : "on",
             minute < 0 ? 0 : minute / 60, minute < 0 ? 0 : minute % 60, busy);
}

void DafeiyuUi::UpdateAlarmBanner() {
    char label[73]{};
    int64_t scheduled = 0;
    if (!dafeiyu::AlarmController::GetInstance().Banner(label, sizeof(label), scheduled)) {
        if (alarm_banner_)
            lv_obj_add_flag(alarm_banner_, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    if (!alarm_banner_) {
        alarm_banner_ = MakeCard(root_, 0, 0, kScreenW, 110, 0, kCard2, kAccent);
        alarm_time_ = MakeLabel(alarm_banner_, font_c3_, kAccent, 22, 12);
        alarm_label_ = MakeLabel(alarm_banner_, font_c2_, kText, 22, 48);
        lv_obj_set_width(alarm_label_, 436);
        lv_label_set_long_mode(alarm_label_, LV_LABEL_LONG_DOT);
        lv_obj_set_height(alarm_label_, 40);
    }
    const time_t local = static_cast<time_t>(scheduled + 28800);
    struct tm clock{};
    gmtime_r(&local, &clock);
    lv_label_set_text_fmt(alarm_time_, "闹钟  %02d:%02d", clock.tm_hour, clock.tm_min);
    lv_label_set_text(alarm_label_, label);
    lv_obj_remove_flag(alarm_banner_, LV_OBJ_FLAG_HIDDEN);
    lv_obj_move_foreground(alarm_banner_);
}

// ---------------- 触摸 / 手势 ----------------
void DafeiyuUi::AttachGestures(lv_obj_t* obj) {
    if (obj != nullptr) {
        lv_obj_add_flag(obj, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_event_cb(obj, OnObjectEvent, LV_EVENT_ALL, this);
    }
}

// 递归挂到手势：LVGL 默认给所有 obj 加 CLICKABLE，触摸命中的是最内层那个，
// 事件不会冒泡到父级。所以每个子控件都必须有回调，否则"点在卡片/文字上"就没反应
// （真机实测 2026-11-19：上下滑时灵时不灵，就是因为按在卡片上收不到事件）。
void DafeiyuUi::AttachGesturesRecursive(lv_obj_t* obj)
{
    if (obj == nullptr) {
        return;
    }
    AttachGestures(obj);
    const uint32_t count = lv_obj_get_child_count(obj);
    for (uint32_t i = 0; i < count; ++i) {
        AttachGesturesRecursive(lv_obj_get_child(obj, static_cast<int32_t>(i)));
    }
}

void DafeiyuUi::OnObjectEvent(lv_event_t* e)
{
    auto* self = static_cast<DafeiyuUi*>(lv_event_get_user_data(e));
    if (self == nullptr || !self->built_) {
        return;
    }
    const lv_event_code_t code = lv_event_get_code(e);
    lv_indev_t* indev = lv_indev_active();

    if (code == LV_EVENT_PRESSED) {
        if (indev != nullptr) {
            lv_indev_get_point(indev, &self->press_pt_);
        }
        self->last_pt_ = self->press_pt_;
        self->press_ms_ = now_ms();
        self->max_dx_ = 0;
        self->max_dy_ = 0;
        self->touching_ = true;
        self->last_interaction_ms_ = self->press_ms_;
    } else if (code == LV_EVENT_PRESSING) {
        if (indev != nullptr) {
            lv_point_t p;
            lv_indev_get_point(indev, &p);
            self->last_pt_ = p;
            const int dx = p.x - self->press_pt_.x;
            const int dy = p.y - self->press_pt_.y;
            if (abs(dx) > abs(self->max_dx_)) self->max_dx_ = dx;
            if (abs(dy) > abs(self->max_dy_)) self->max_dy_ = dy;
        }
    } else if (code == LV_EVENT_RELEASED || code == LV_EVENT_PRESS_LOST) {
        if (!self->touching_) {
            return;
        }
        self->touching_ = false;
        // 松手时直接问 indev 当前位置：轻点没有 PRESSING 事件，靠 last_pt_ 会得到 0
        lv_point_t release_pt = self->last_pt_;
        if (indev != nullptr) {
            lv_indev_get_point(indev, &release_pt);
        }
        int dx = release_pt.x - self->press_pt_.x;
        int dy = release_pt.y - self->press_pt_.y;
        if (abs(self->max_dx_) > abs(dx)) dx = self->max_dx_;
        if (abs(self->max_dy_) > abs(dy)) dy = self->max_dy_;
        const uint32_t dt = now_ms() - self->press_ms_;
        const bool is_tap = (abs(dx) <= 22 && abs(dy) <= 22 && dt < 500);
        if (is_tap) {
            ESP_LOGI(TAG, "tap (%d,%d) page=%d dt=%ums", release_pt.x, release_pt.y,
                     self->page_, static_cast<unsigned>(dt));
        } else {
            ESP_LOGI(TAG, "gesture dx=%d dy=%d dt=%ums", dx, dy, static_cast<unsigned>(dt));
        }
        self->HandleGesture(dx, dy, dt);
        // 轻点（没有划动）→ 鲸鱼娘惊讶一下
        if (is_tap) {
            FishView::GetInstance().PlayOnce(FishState::kTouch, 700);
        }
        self->last_interaction_ms_ = now_ms();
    }
}

void DafeiyuUi::HandleGesture(int dx, int dy, uint32_t dt_ms)
{
    (void)dt_ms;
    // 取位移更大的方向，一次手势只触发一个动作（§4 v2 仲裁）
    if (abs(dx) >= abs(dy)) {
        if (abs(dx) > kSwipeMin && abs(dx) > 1.5 * abs(dy)) {
            // 方向按真机实测映射：dx > 0 = 下一页
            const int step = (dx > 0) ? +1 : -1;
            const int target = page_ + step;
            ESP_LOGI(TAG, "switch page %d", target);
            ShowPage(target, true);
        }
    } else {
        if (abs(dy) > kSwipeMin && abs(dy) > 1.5 * abs(dx)) {
            // 真机实测：Y 轴与逻辑相反（手指向上滑 → dy > 0）
            if (page_ == 1) {
                // 月历只做整页滑动切月，不依赖日期或小箭头点击。
                if (calendar_view_.Shift(dy < 0 ? 1 : -1)) {
                    RefreshCalendar(true);
                }
            } else if (page_ == 2) {
                // 待办：上下翻页（屏数随条目数变化，没有"更多待办"这种区别）
                if (dy < 0 && todo_screen_ + 1 < todo_screen_count_) {
                    ESP_LOGI(TAG, "todo page %d -> %d", todo_screen_, todo_screen_ + 1);
                    SetTodoScreen(todo_screen_ + 1, true);
                } else if (dy > 0 && todo_screen_ > 0) {
                    ESP_LOGI(TAG, "todo page %d -> %d", todo_screen_, todo_screen_ - 1);
                    SetTodoScreen(todo_screen_ - 1, true);
                }
            } else if (page_ == 3) {
                // 天气：主屏 ⇄ 详情屏
                const bool want_second = (dy < 0);
                if (want_second != showing_sub_[page_]) {
                    ESP_LOGI(TAG, "page %d -> %s screen", page_, want_second ? "second" : "main");
                    SetSubScreen(page_, want_second, true);
                }
            }
        }
    }
}

void DafeiyuUi::SetSubScreen(int page_index, bool show_second, bool animated)
{
    if (!PageHasSub(page_index) || vwrap_[page_index] == nullptr) {
        return;
    }
    showing_sub_[page_index] = show_second;
    const int target_y = show_second ? -kScreenH : 0;
    lv_obj_t* wrap = vwrap_[page_index];

    if (!animated) {
        lv_obj_set_y(wrap, target_y);
        return;
    }
    lv_anim_t anim;
    lv_anim_init(&anim);
    lv_anim_set_var(&anim, wrap);
    lv_anim_set_exec_cb(&anim, reinterpret_cast<lv_anim_exec_xcb_t>(lv_obj_set_y));
    lv_anim_set_values(&anim, lv_obj_get_y(wrap), target_y);
    lv_anim_set_duration(&anim, 250);
    lv_anim_set_path_cb(&anim, lv_anim_path_ease_out);
    lv_anim_start(&anim);
}

void DafeiyuUi::ShowPage(int index, bool animated)
{
    if (!built_) {
        return;
    }
    settings_panel_.Close();
    if (index < 0) index = 0;
    if (index > 3) index = 3;

    // 切页时把离开页的第二屏收回去，回来时总是第一屏
    for (int i = 0; i < 4; ++i) {
        if (i != index && showing_sub_[i]) {
            SetSubScreen(i, false, false);
        }
    }

    const int target_x = -index * kScreenW;
    if (animated && index == page_ && lv_obj_get_x(strip_) == target_x) {
        return;
    }
    page_ = index;
    UpdateDots();

    if (!animated) {
        lv_obj_set_x(strip_, target_x);
        return;
    }
    lv_anim_t anim;
    lv_anim_init(&anim);
    lv_anim_set_var(&anim, strip_);
    lv_anim_set_exec_cb(&anim, reinterpret_cast<lv_anim_exec_xcb_t>(lv_obj_set_x));
    lv_anim_set_values(&anim, lv_obj_get_x(strip_), target_x);
    lv_anim_set_duration(&anim, 250);
    lv_anim_set_path_cb(&anim, lv_anim_path_ease_out);
    lv_anim_start(&anim);
}

// ---------------- 待办勾选（双击整行，可再双击取消） ----------------
void DafeiyuUi::OnTodoCheckbox(lv_event_t* e)
{
    auto* self = static_cast<DafeiyuUi*>(lv_event_get_user_data(e));
    if (self == nullptr) {
        return;
    }
    lv_obj_t* target = static_cast<lv_obj_t*>(lv_event_get_current_target(e));
    const intptr_t index = reinterpret_cast<intptr_t>(lv_obj_get_user_data(target));
    if (index < 0 || index >= self->todo_total_) {
        return;
    }
    lv_area_t target_area;
    lv_obj_get_coords(target, &target_area);
    ESP_LOGI(TAG, "todo tap target: idx=%d abs y=%d..%d x=%d..%d", static_cast<int>(index),
             target_area.y1, target_area.y2, target_area.x1, target_area.x2);

    // 手动双击检测：600ms 内同一行再点一次才算数（单击只让鲸鱼娘惊讶一下）
    const uint32_t now = now_ms();
    if (self->last_todo_tap_idx_ != index || now - self->last_todo_tap_ms_ > 600) {
        self->last_todo_tap_idx_ = static_cast<int>(index);
        self->last_todo_tap_ms_ = now;
        ESP_LOGI(TAG, "todo[%d] first tap (double tap to toggle)", static_cast<int>(index));
        return;
    }
    self->last_todo_tap_idx_ = -1;
    self->last_todo_tap_ms_ = 0;

    auto& ctrl = CtrlClient::GetInstance();
    const auto epoch = ctrl.connection_epoch();
    if (!self->todo_delivery_.Ready(ctrl.connected(), epoch)) {
        lv_label_set_text(self->todo_count_labels_[self->todo_screen_],
                          self->todo_delivery_.waiting() ? "正在同步…" : "未同步，请先重连");
        return;
    }

    const bool done = !self->todos_[index].done;
    const int todo_id = self->todos_[index].id;
    char payload[96];
    snprintf(payload, sizeof(payload), "{\"type\":\"todo.set\",\"id\":%d,\"done\":%s}", todo_id,
             done ? "true" : "false");
    if (todo_id <= 0 || !ctrl.SendText(payload, epoch)) {
        ESP_LOGW(TAG, "todo.set rejected: id=%d done=%d; local state unchanged", todo_id, done);
        if (self->todo_count_labels_[self->todo_screen_])
            lv_label_set_text(self->todo_count_labels_[self->todo_screen_], "未保存，请重试");
        self->SetPrompt("待办未发送，连接恢复后重试");
        return;
    }
    // Enqueue acceptance is not persistence confirmation; the next snapshot is authoritative.
    ESP_LOGI(TAG, "todo.set queued: id=%d done=%d", todo_id, done);
    self->todo_delivery_.Begin(todo_id, done, self->todo_server_open_, epoch, now);
    self->todos_[index].done = done;
    if (self->todo_server_open_ >= 0) {
        if (done && self->todo_server_open_ > 0) {
            --self->todo_server_open_;
        } else if (!done && self->todo_server_open_ < self->todo_server_total_) {
            ++self->todo_server_open_;
        }
    }
    // 排序 + 列表刷新（保持"只按时间排序、勾选不挪位"）
    self->ReorderTodos();
    // 不能在事件回调里重建（会把正在处理事件的控件删掉）→ 推迟到下一轮 LVGL 任务
    lv_async_call(OnRefreshAsync, self);
}

void DafeiyuUi::UpdateTodoPending()
{
    auto& ctrl = CtrlClient::GetInstance();
    if (!todo_delivery_.Expire(ctrl.connected(), ctrl.connection_epoch(), now_ms())) return;
    for (int i = 0; i < todo_total_; ++i) todos_[i].done = todo_delivery_.confirmed(i);
    todo_server_open_ = todo_delivery_.before_open();
    RefreshTodoLists();
    lv_label_set_text(todo_count_labels_[todo_screen_], "未确认，请核对");
    SetPrompt("待办状态未确认，请重连后核对");
    ESP_LOGW(TAG, "todo.set timeout/disconnect: id=%d; restored server state", todo_delivery_.id());
}

void DafeiyuUi::OnRefreshAsync(void* arg)
{
    auto* self = static_cast<DafeiyuUi*>(arg);
    if (self != nullptr) {
        self->RefreshTodoLists();
    }
}

void DafeiyuUi::SetPrompt(const char* text)
{
    if (prompt_label_ != nullptr && text != nullptr) {
        lv_label_set_text(prompt_label_, text);
    }
}

void DafeiyuUi::SetBattery(int percent, bool charging)
{
    if (battery_label_ == nullptr) {
        return;
    }
    const char* sym = LV_SYMBOL_BATTERY_3;
    if (charging) {
        sym = LV_SYMBOL_CHARGE;
    } else if (percent < 20) {
        sym = LV_SYMBOL_BATTERY_1;
    } else if (percent < 60) {
        sym = LV_SYMBOL_BATTERY_2;
    }
    lv_label_set_text(battery_label_, sym);
}
