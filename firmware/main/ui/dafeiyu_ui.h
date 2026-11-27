// 大肥鱼桌宠 · 自定义 UI（v2：大字号 / 少信息 / 下滑第二屏 / 全页红点）
//
// 设计依据：docs/02-ui-spec.md v1.6（2026-11-19 真机评审后修订）
//   - 字号 5 档：D1 120 / D2 96 / C1 44 / C2 30 / C3 22
//   - 四页：主界面 / 日历 / 待办 / 时钟&天气，横向滑动切换
//   - 日历仅月历（上下滑切月）；待办分页、天气详情通过纵向滑动切换
//   - 聆听指示 = 全页通用红点（不再有遮罩/波形/提示文案）
//   - 待办：标题 30 + 截止 22，一屏 3 条，点勾选框手动完成，无 PTT 条
//
// 与上游的关系：只新增本模块；不改 display/、audio/、protocols/。
// 我们用一个铺满全屏的容器覆盖在上游 UI 之上，并每 250ms 保持最上层（z-order），
// 避免上游把透明全屏控件提到我们上面把触摸吃掉（真机实测 2026-11-19）。
#ifndef DAFEIYU_UI_H
#define DAFEIYU_UI_H

#include <lvgl.h>

#include <cstdint>

#include "calendar_month.h"
#include "ctrl_ui_order.h"
#include "settings_panel.h"
#include "todo_delivery.h"
#include "weather_view_data.h"

class DafeiyuUi {
public:
    static DafeiyuUi& GetInstance();

    void Start();
    void ShowPage(int index, bool animated = true);
    int current_page() const { return page_; }

    // 后续任务（T7/T9）用：提示行、电量、聆听态
    void SetPrompt(const char* text);
    void SetBattery(int percent, bool charging);

    // 控制通道消息入口（CtrlClient 回调）
    static void OnCtrlJson(const char* json, int len);

private:
    DafeiyuUi() = default;
    DafeiyuUi(const DafeiyuUi&) = delete;
    DafeiyuUi& operator=(const DafeiyuUi&) = delete;

    // 页面
    void Build();
    void BuildMainPage(lv_obj_t* parent);
    void BuildCalendarPage(lv_obj_t* parent);
    void RefreshCalendar(bool force = false);
    void BuildTodoPage(lv_obj_t* parent);
    void BuildWeatherPage(lv_obj_t* parent);
    void BuildWeatherSubPage(lv_obj_t* sub);
    void BuildTodoScreen(int index);
    void SetTodoScreen(int index, bool animated);
    void BuildDots();
    void BuildListeningDot();

    // 多屏（第二屏）
    lv_obj_t* MakePageWithSub(lv_obj_t* strip_parent, int page_index, bool has_sub,
                              lv_obj_t** sub_out);
    void SetSubScreen(int page_index, bool show_second, bool animated);
    bool PageHasSub(int page_index) const;

    lv_obj_t* MakeCard(lv_obj_t* parent, int x, int y, int w, int h, int radius,
                       dafeiyu::UiColor bg, dafeiyu::UiColor border);
    lv_obj_t* MakeLabel(lv_obj_t* parent, const lv_font_t* font, dafeiyu::UiColor color, int x, int y);

    void UpdateClock();
    void UpdateDeviceStatus();
    void UpdateDots();
    void UpdateListeningDot();
    void UpdateFishState();
    void UpdateNightDisplay();
    void UpdateAlarmBanner();
    lv_obj_t* alarm_banner_ = nullptr;
    lv_obj_t* alarm_time_ = nullptr;
    lv_obj_t* alarm_label_ = nullptr;

    // 控制通道数据（JSON 由 CtrlClient 投递，经 lv_async_call 切到 LVGL 线程）
    static void ApplyCtrlJsonAsync(void* arg);
    void ApplyCtrlJson(const char* json, int len, uint32_t epoch, uint32_t sequence);
    void RestoreOfflineCache();
    void ApplyWeatherView(const dafeiyu::WeatherViewData& data);
    uint8_t live_topics_ = 0;
    uint8_t cached_topics_ = 0;
    bool cache_checked_ = false;
    void AnimateTo(int index);
    void HandleGesture(int dx, int dy, uint32_t dt_ms);
    void RaiseAboveUpstream();
    void AttachGestures(lv_obj_t* obj);
    void AttachGesturesRecursive(lv_obj_t* obj);

    static void AsyncBuild(void* arg);
    static void OnObjectEvent(lv_event_t* e);
    static void OnTick(lv_timer_t* t);
    static void OnRaiseTimer(lv_timer_t* t);
    static void OnTodoCheckbox(lv_event_t* e);
    void AttachTodoRowClick(lv_obj_t* obj, int index);
    static void OnRefreshAsync(void* arg);

    lv_obj_t* screen_ = nullptr;
    lv_obj_t* root_ = nullptr;
    lv_obj_t* strip_ = nullptr;
    lv_obj_t* pages_[4] = {nullptr, nullptr, nullptr, nullptr};   // 页面容器（可视区 480×480）
    lv_obj_t* vwrap_[4] = {nullptr, nullptr, nullptr, nullptr};   // 纵向容器（480×960，含第二屏）
    bool has_sub_[4] = {false, false, true, true};
    bool showing_sub_[4] = {false, false, false, false};
    lv_obj_t* dots_[4] = {nullptr, nullptr, nullptr, nullptr};

    // 主界面
    lv_obj_t* time_label_ = nullptr;
    lv_obj_t* date_label_ = nullptr;
    lv_obj_t* prompt_label_ = nullptr;
    lv_obj_t* battery_label_ = nullptr;
    lv_obj_t* wifi_label_ = nullptr;
    dafeiyu::SettingsPanel settings_panel_;

    // 天气页（由 ui.weather 驱动）
    lv_obj_t* weather_temp_ = nullptr;
    lv_obj_t* weather_text_ = nullptr;
    lv_obj_t* weather_highlow_ = nullptr;
    lv_obj_t* weather_days_[3] = {nullptr, nullptr, nullptr};
    lv_obj_t* weather_day_names_[3]{};
    lv_obj_t* weather_details_[5]{};
    lv_obj_t* weather_offline_ = nullptr;
    lv_obj_t* weather_updated_ = nullptr;
    bool weather_stale_ = true;
    bool weather_offline_state_ = false;
    uint32_t battery_read_at_ = 0;
    bool status_initialized_ = false;
    bool backend_online_ = false;
    bool got_server_todo_ = false;

    // 月历：固定日期控件，月份切换/快照/跨天只更新位置、文字和样式。
    lv_obj_t* calendar_month_label_ = nullptr;
    lv_obj_t* calendar_cached_label_ = nullptr;
    lv_obj_t* calendar_cells_[31] = {};
    lv_obj_t* calendar_numbers_[31] = {};
    lv_obj_t* calendar_event_dots_[31] = {};
    dafeiyu::CalendarMonth calendar_view_;
    dafeiyu::CalendarMonth calendar_data_month_;
    uint32_t calendar_event_days_ = 0;
    int calendar_today_key_ = -1;

    // 聆听红点（§3.6 v2：红点 + LISTENING 文案，不显示计时）
    lv_obj_t* listen_dot_ = nullptr;
    lv_obj_t* listen_label_ = nullptr;
    bool listening_ = false;

    // 待办数据模型（只使用后端快照；冷启动未知状态不再塞演示数据）
    //   order: 服务端时间顺序；勾选不挪位。容量复用现有 8 屏 × 3 行。
    static constexpr int kTodoRowsPerScreen = 3;
    static constexpr int kTodoMaxScreens = 8;
    struct TodoItem {
        int id;          // 服务端 id；无效值不得发起修改
        char title[48];
        char due[24];
        int order;
        bool done;
        bool today;
    };
    static constexpr int kTodoMax = kTodoRowsPerScreen * kTodoMaxScreens;
    static_assert(kTodoMax == dafeiyu::TodoDelivery::kItems);
    TodoItem todos_[kTodoMax] = {};
    int todo_order_[kTodoMax] = {0};
    int todo_total_ = 0;
    int todo_server_total_ = -1;
    int todo_server_open_ = -1;
    dafeiyu::TodoDelivery todo_delivery_;
    dafeiyu::CtrlUiOrder ctrl_ui_order_;
    static_assert(sizeof(dafeiyu::TodoDelivery) + sizeof(dafeiyu::CtrlUiOrder) <= 64);

    // 待办分页：每屏 3 条，屏数随条目数动态增减（不再区分"待办/更多待办"）
    // 固定槽位：屏/行对象只创建一次，刷新只改内容与 user_data。
    // （频繁删建对象会让点击命中残留旧行，旧 user_data → 勾选错位）
    struct TodoSlot {
        lv_obj_t* row = nullptr;
        lv_obj_t* box = nullptr;
        lv_obj_t* tick = nullptr;
        lv_obj_t* title = nullptr;
        lv_obj_t* due = nullptr;
    };
    lv_obj_t* todo_screens_[kTodoMaxScreens] = {};
    lv_obj_t* todo_count_labels_[kTodoMaxScreens] = {};
    TodoSlot todo_slots_[kTodoMaxScreens][kTodoRowsPerScreen];
    int todo_screen_count_ = 1;
    int todo_screen_ = 0;

    // 中文字库来自 assets 分区（bin），运行时 mmap 加载；加载失败回落到内置小字体
    const lv_font_t* font_c1_ = nullptr;
    const lv_font_t* font_c2_ = nullptr;
    const lv_font_t* font_c3_ = nullptr;
    void LoadAssetFonts();

    void InitTodoData();
    void ReorderTodos();
    void RefreshTodoLists();
    void UpdateTodoPending();
    void SetSlotIndex(TodoSlot& slot, int index);
    void UpdateTodoCount();

    // 双击检测（行内双击 = 切换完成，手动实现，不依赖 LVGL 的 double click 事件）
    uint32_t last_todo_tap_ms_ = 0;
    int last_todo_tap_idx_ = -1;

    lv_timer_t* tick_timer_ = nullptr;
    lv_timer_t* raise_timer_ = nullptr;

    int page_ = 0;
    int last_minute_ = -1;
    uint32_t last_interaction_ms_ = 0;
    bool built_ = false;

    // 手势
    lv_point_t press_pt_ = {0, 0};
    lv_point_t last_pt_ = {0, 0};
    uint32_t press_ms_ = 0;
    int max_dx_ = 0;
    int max_dy_ = 0;
    bool touching_ = false;
};

#endif  // DAFEIYU_UI_H
