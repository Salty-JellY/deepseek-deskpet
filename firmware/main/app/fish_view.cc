// 鲸鱼娘视图实现（T7）：帧循环 + 一次性动作 + 兜底占位。

#include "fish_view.h"
#include "theme_palette.h"

#include <esp_log.h>
#include <esp_timer.h>

namespace {

constexpr const char* TAG = "FishView";
constexpr int kTickMs = 33;   // 30Hz 检查，实际换帧按素材 fps

uint32_t now_ms()
{
    return static_cast<uint32_t>(esp_timer_get_time() / 1000);
}

void SetImageScale(void* var, int32_t value)
{
    lv_image_set_scale(static_cast<lv_obj_t*>(var), static_cast<uint32_t>(value));
}

void AnimLoop(lv_obj_t* img, int from, int to, uint32_t half_period_ms)
{
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, img);
    lv_anim_set_exec_cb(&a, SetImageScale);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_duration(&a, half_period_ms);
    lv_anim_set_playback_duration(&a, half_period_ms);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);
    lv_anim_start(&a);
}

void AnimOnce(lv_obj_t* img, int from, int peak, uint32_t forward_ms, uint32_t back_ms)
{
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, img);
    lv_anim_set_exec_cb(&a, SetImageScale);
    lv_anim_set_values(&a, from, peak);
    lv_anim_set_duration(&a, forward_ms);
    lv_anim_set_playback_duration(&a, back_ms);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_start(&a);
}

}  // namespace

const char* FishStateName(FishState state)
{
    switch (state) {
        case FishState::kIdle: return "idle";
        case FishState::kListen: return "listen";
        case FishState::kThink: return "think";
        case FishState::kSpeak: return "speak";
        case FishState::kHappy: return "happy";
        case FishState::kTouch: return "touch";
        case FishState::kSleep: return "sleep";
        case FishState::kError: return "error";
    }
    return "idle";
}

FishView& FishView::GetInstance()
{
    static FishView instance;
    return instance;
}

void FishView::Create(lv_obj_t* parent, int x, int y, int size)
{
    if (created_) {
        return;
    }
    size_ = size;
    img_ = lv_image_create(parent);
    lv_obj_set_pos(img_, x, y);
    lv_obj_add_flag(img_, LV_OBJ_FLAG_HIDDEN);

    // 兜底占位：一个浅色圆角块（素材没准备好时不至于空着，也不崩）
    fallback_ = lv_obj_create(parent);
    lv_obj_remove_style_all(fallback_);
    lv_obj_set_size(fallback_, size - 40, size - 40);
    lv_obj_set_pos(fallback_, x + 20, y + 20);
    lv_obj_set_style_radius(fallback_, 24, 0);
    dafeiyu::UiTheme::Get().Background(fallback_, dafeiyu::UiColor::Card2);
    lv_obj_set_style_bg_opa(fallback_, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(fallback_, 1, 0);
    dafeiyu::UiTheme::Get().Border(fallback_, dafeiyu::UiColor::Line);
    lv_obj_remove_flag(fallback_, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t* label = lv_label_create(fallback_);
    dafeiyu::UiTheme::Get().Text(label, dafeiyu::UiColor::Text3);
    lv_obj_set_width(label, size - 56);
    lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_text(label, "鲸鱼娘\n素材未就绪");
    lv_obj_center(label);

    timer_ = lv_timer_create(OnTick, kTickMs, this);
    created_ = true;

    Apply(FishState::kIdle);
}

void FishView::SetState(FishState state)
{
    if (!created_) {
        return;
    }
    if (suspended_) {
        base_state_ = state;
        return;
    }
    // 一次性动作期间不打断（避免 happy 被 idle 立刻覆盖）
    if (one_shot_until_ms_ != 0 && now_ms() < one_shot_until_ms_) {
        base_state_ = state;
        return;
    }
    base_state_ = state;
    if (state == state_ && pack_ != nullptr) {
        return;
    }
    Apply(state);
}

void FishView::PlayOnce(FishState state, uint32_t hold_ms)
{
    if (!created_ || suspended_) {
        return;
    }
    base_state_ = state_;
    one_shot_until_ms_ = now_ms() + hold_ms;
    Apply(state);
}

void FishView::SetSuspended(bool suspended) {
    if (!created_) {
        return;
    }
    suspended_ = suspended;
    if (suspended) {
        lv_timer_pause(timer_);
        lv_anim_delete(img_, nullptr);
        one_shot_until_ms_ = 0;
    } else {
        Apply(base_state_);
        lv_timer_resume(timer_);
    }
}

void FishView::Apply(FishState state)
{
    state_ = state;
    pack_ = FishAssets::GetInstance().Load(FishStateName(state));
    frame_ = 0;
    frame_elapsed_ms_ = 0;

    // 单帧素材靠缩放动画表现"活着"：呼吸 / 说话脉冲 / 一次性弹跳
    lv_anim_delete(img_, nullptr);
    lv_image_set_scale(img_, 256);

    if (pack_ == nullptr) {
        ESP_LOGW(TAG, "no assets for '%s' -> fallback", FishStateName(state));
        ShowFallback(true);
        return;
    }
    ShowFallback(false);
    ShowFrame(0);

    switch (state) {
        case FishState::kIdle:
            AnimLoop(img_, 256, 266, 1300);     // 呼吸：约 2.6s 一个来回
            break;
        case FishState::kSpeak:
            AnimLoop(img_, 256, 262, 140);      // 说话：快速轻微起伏
            break;
        case FishState::kThink:
            AnimLoop(img_, 256, 258, 2000);     // 思考：极缓慢
            break;
        case FishState::kHappy:
        case FishState::kTouch:
            AnimOnce(img_, 256, 272, 160, 260); // 弹一下再回落
            break;
        default:
            break;
    }
}

void FishView::ShowFrame(int index)
{
    if (pack_ == nullptr || pack_->frames.empty()) {
        return;
    }
    const int count = static_cast<int>(pack_->frames.size());
    if (index < 0 || index >= count) {
        index = 0;
    }
    frame_ = index;
    lv_image_set_src(img_, &pack_->frames[index]);
    lv_obj_remove_flag(img_, LV_OBJ_FLAG_HIDDEN);
}

void FishView::ShowFallback(bool on)
{
    if (on) {
        lv_obj_remove_flag(fallback_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(img_, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(fallback_, LV_OBJ_FLAG_HIDDEN);
    }
}

void FishView::OnTick(lv_timer_t* timer)
{
    auto* self = static_cast<FishView*>(lv_timer_get_user_data(timer));
    if (self == nullptr || !self->created_) {
        return;
    }

    // 一次性动作到期回原状态
    if (self->one_shot_until_ms_ != 0 && now_ms() >= self->one_shot_until_ms_) {
        self->one_shot_until_ms_ = 0;
        self->Apply(self->base_state_);
    }

    if (self->pack_ == nullptr || self->pack_->frames.size() <= 1) {
        return;   // 单帧状态不用换
    }
    // 优先用素材里的逐帧时长（眨眼/嘴动这种不均匀节奏），否则按 fps 平均
    const uint32_t interval = (self->frame_ >= 0 &&
                               self->frame_ < static_cast<int>(self->pack_->frame_ms.size()))
                                  ? static_cast<uint32_t>(self->pack_->frame_ms[self->frame_])
                                  : static_cast<uint32_t>(1000 / (self->pack_->fps > 0 ? self->pack_->fps : 15));
    self->frame_elapsed_ms_ += kTickMs;
    if (self->frame_elapsed_ms_ < interval) {
        return;
    }
    self->frame_elapsed_ms_ = 0;

    int next = self->frame_ + 1;
    const int count = static_cast<int>(self->pack_->frames.size());
    if (next >= count) {
        if (!self->pack_->loop) {
            return;   // 非循环状态停在末帧
        }
        next = 0;
    }
    self->ShowFrame(next);
}
