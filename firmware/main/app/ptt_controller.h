// PTT（Push-To-Talk）按键控制器（T8）
//
// 设计依据：
//   - ADR-011：KEY（GPIO18）为日常语音入口；BOOT 只停止/取消，启动配网保留
//   - 产品 §6.3：按住 ≥300ms 开始说话，松开结束
//   - 保留 AEC，使用 Application 的可取消 PTT 接口，不启用自动对话或唤醒词
//
// 实现方式：20ms 轮询 + 40ms 去抖（不用 ISR，避免与上游 button 组件抢中断）。
// 只读 GPIO18、只调用 Application 公开接口；实际录音上限 60 秒，一次按压只触发一次。
//
// 同时承担 ADR-003 的 H1 实测：把按下/松开/时长打到串口，用于确认
// "KEY 键是否真的接在 GPIO18、极性是否正确、抖动如何"。
#ifndef DAFEIYU_PTT_CONTROLLER_H
#define DAFEIYU_PTT_CONTROLLER_H

#include <esp_timer.h>
#include <atomic>

class PttController {
public:
    static PttController& GetInstance();

    void Start();
    void Stop();
    // BOOT: immediately invalidate pending connection work; latch until KEY release.
    void Cancel();

    // 供诊断查询：是否正在 PTT 录音
    bool active() const { return active_.load(); }

private:
    PttController() = default;
    PttController(const PttController&) = delete;
    PttController& operator=(const PttController&) = delete;

    static void OnPoll(void* arg);
    void Poll();
    void PollCheckHold();

    esp_timer_handle_t timer_ = nullptr;
    bool started_ = false;

    bool pressed_ = false;        // 去抖后的稳定状态
    bool raw_last_ = false;       // 上一次原始采样
    int raw_same_count_ = 0;      // 连续相同采样次数（去抖）
    int64_t press_start_us_ = 0;  // 按下时刻
    int64_t ready_at_us_ = 0;
    bool armed_ = false;
    bool triggered_ = false;           // 同一次长按只消费一次（含拒绝/超时/取消）。
    std::atomic<bool> active_{false};  // 已请求 PTT；不代表音频已就绪。
    std::atomic<bool> cancel_requested_{false};
};

#endif  // DAFEIYU_PTT_CONTROLLER_H
