// 鲸鱼娘视图（T7）：把 FishAssets 的帧按 fps 播出来，并维护 8 状态机。
//
// 兜底（ADR-006 §4.3）：素材缺失/加载失败时显示占位块，UI 其它功能不受影响。
// 状态映射由 UI 调用 SetState()/PlayOnce() 驱动，本类不读 Application，避免耦合。
#ifndef DAFEIYU_FISH_VIEW_H
#define DAFEIYU_FISH_VIEW_H

#include <lvgl.h>

#include "fish_pack.h"

enum class FishState {
    kIdle,
    kListen,
    kThink,
    kSpeak,
    kHappy,
    kTouch,
    kSleep,
    kError,
};

const char* FishStateName(FishState state);

class FishView {
public:
    static FishView& GetInstance();

    // 创建图像控件；size 为显示边长（方图缩放）。
    void Create(lv_obj_t* parent, int x, int y, int size);

    // 常驻状态切换
    void SetState(FishState state);

    // 一次性动作（happy/touch），hold_ms 后回到原状态
    void PlayOnce(FishState state, uint32_t hold_ms);
    void SetSuspended(bool suspended);

    FishState state() const { return state_; }
    bool assets_ready() const { return pack_ != nullptr; }

private:
    FishView() = default;
    FishView(const FishView&) = delete;
    FishView& operator=(const FishView&) = delete;

    void Apply(FishState state);
    void ShowFrame(int index);
    void ShowFallback(bool on);
    static void OnTick(lv_timer_t* timer);

    lv_obj_t* img_ = nullptr;
    lv_obj_t* fallback_ = nullptr;
    lv_timer_t* timer_ = nullptr;

    const FishPack* pack_ = nullptr;
    FishState state_ = FishState::kIdle;
    FishState base_state_ = FishState::kIdle;
    uint32_t one_shot_until_ms_ = 0;
    int frame_ = 0;
    uint32_t frame_elapsed_ms_ = 0;
    int size_ = 200;
    bool created_ = false;
    bool suspended_ = false;
};

#endif  // DAFEIYU_FISH_VIEW_H
