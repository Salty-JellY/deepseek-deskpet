# ADR-005 · 设备侧 AEC 的启用方式（Kconfig 白名单补丁）

> 状态：**已确认**（2026-11-18）
> 来源：干活端发现「config.json 要求 `CONFIG_USE_DEVICE_AEC=y`，但 Kconfig 依赖白名单里没有本板，符号被静默丢弃」
> 影响：`main/Kconfig.projbuild`（fork 一行）、构建脚本断言、T1/T2 验收、`01` §4 的"硬件 AEC"表述

## 1. 问题

板级 `config.json` 明确要求设备侧 AEC：

```json
"sdkconfig_append": [
  "CONFIG_USE_WECHAT_MESSAGE_STYLE=n",
  "CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16=y",
  "CONFIG_USE_DEVICE_AEC=y"
]
```

但 `main/Kconfig.projbuild` 里该符号是：

```
config USE_DEVICE_AEC
    bool "Enable Device-Side AEC"
    default n
    depends on USE_AUDIO_PROCESSOR && (BOARD_TYPE_ESP32_S3_BOX_3 || ... \
        || BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_1_75 || ..._1_75C \
        || BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_06 || ...)
```

**白名单里有 1_75、1_75C、2_06，唯独没有 2_16。** 依赖不满足的符号对 Kconfig 不可见，`sdkconfig_append` 里的赋值不会生效，也不会报错——`sdkconfig` 里既没有 `=y` 也没有 `is not set`，只剩 `CONFIG_USE_AUDIO_PROCESSOR=y`。

## 2. 事实

| 事实 | 来源 |
|---|---|
| `USE_DEVICE_AEC` 依赖白名单不含 `BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16`，同族 1_75/1_75C/2_06 都在 | `main/Kconfig.projbuild` |
| `USE_AUDIO_PROCESSOR` 在 S3+PSRAM 上默认 `y`，所以 AFE 仍在跑（VAD、噪声抑制），只是没有 AEC | 同上 |
| 板级 `AUDIO_INPUT_REFERENCE true`，`BoxAudioCodec` 按"带参考通道"初始化 ES7210 | `boards/.../config.h`、`...cc` `GetAudioCodec()` |
| 设备 AEC 与服务器 AEC 互斥（`#error`）；两者都不开时 `aec_mode_=kAecOff`，默认聆听模式退化为 `auto`（VAD 断句） | `application.cc` 构造函数、`GetDefaultListeningMode()` |
| 设备 AEC 关闭时 `audio_service_.EnableDeviceAec(false)`，AFE 不消费参考通道 | `application.cc`、`audio_service.cc` |

结论：硬件有回声参考通路，固件把开关丢了。TTS 播报时麦克风会收进喇叭声；PTT 半双工能忍，但"3 秒回环无爆音"与产品文档的"ES7210 硬件 AEC"名不副实。

## 3. 选项

| 方案 | 做法 | 代价 |
|---|---|---|
| **A. 补白名单（采用）** | 在 `USE_DEVICE_AEC` 的 depends 里加 `BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16`，与 2_06 并列 | 一行 fork 补丁；AEC 实际效果需真机验证 |
| B. 明确不做 AEC | 文档改为"PTT 半双工 + 不做回声消除"，删掉验收里的 AEC 指标 | 丢掉板子已有的硬件能力；后续做"播报中打断"（realtime）就没了基础 |
| C. 在板级代码里绕开 Kconfig 强开 | 直接改 sdkconfig 或写死宏 | `sdkconfig` 不可见、`idf.py menuconfig` 显示与实际不符，维护性差，排除 |

选 A。理由：这是上游遗漏（同族全在列表里），一行改动、风险可控；且 AEC 是后续 realtime 打断与"TTS 播放中也能听"的前提。真机效果不达标再回退到 B，回退成本同样是改一个配置。

## 4. 决定

1. **fork patch #2**：在 `main/Kconfig.projbuild` 的 `USE_DEVICE_AEC` depends 列表加入
   `BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16`（紧挨 `..._2_06`）。单独提交，便于跟上游合并时识别。
2. **构建门禁**：`firmware/scripts/check_aec.sh`（或 `idf.py` 后置步骤）断言
   `sdkconfig` 同时满足 `CONFIG_USE_DEVICE_AEC=y` 与 `CONFIG_USE_AUDIO_PROCESSOR=y`，否则构建失败。
   目的：同类"符号被依赖静默丢弃"的问题以后必须在 CI 里暴露，而不是靠人眼看 sdkconfig。
3. **保持 `CONFIG_USE_SERVER_AEC=n`**（与设备 AEC 互斥，同时开会 `#error`）。
4. **PTT 不受影响**：PTT 走 `manual` 模式；只有 `ToggleChatState()` 走默认模式（AEC 开启后默认变 `realtime`）。两者并存时以 PTT 状态机为准。
   2026-11-21：本板按 [ADR-011](ADR-011-manual-ptt-policy.md) 关闭 BOOT 自动对话入口和唤醒词；PTT 使用独立可取消接口，AEC 保留。其他板型的上游默认模式不改。
5. **回退开关**：NVS/维护菜单保留 `aec/enabled`，关掉即等价方案 B；产品文案随之降级，不改代码。

## 5. 后果

- 固件体积：AEC 是算法不是模型文件，AFE 路径本就编入，增量预计很小；但 T1 要记录补丁前后 `xiaozhi.bin` 大小（与 ADR-006 的分区余量联动）。
- 行为变化：默认聆听模式由 `auto` 变 `realtime`；`CONFIG_WAKE_WORD_DETECTION_IN_LISTENING` 仍为 `n`，不会边听边唤醒。
- 合并成本：与上游 v2.5.3+ 合并时多一处冲突点（一行），可预期、可自动解决。
- 文档：`01` §4 的"硬件回声消除"从"事实"改为"能力（需 ADR-005 的补丁才生效）"。

## 6. 待实测（H9）

| 项 | 怎么测 | 判定 |
|---|---|---|
| AEC 实际抑制效果 | 维护页音频项：播 TTS 同时录音，对比开/关 AEC 的回采电平 | 开启后回声至少低 12dB（主观"明显变小"） |
| 大音量自激 | 音量 80，持续播 30s，麦克风贴近喇叭 | 无啸叫/无持续自激；有则限幅或改半双工 |
| 构建断言 | 清理构建后 `sdkconfig` 检查 | `CONFIG_USE_DEVICE_AEC=y` 存在 |
| 与 PTT 共存 | PTT 录音时后台播 TTS | 不崩、不卡死；`listen start/stop` 正常 |

## 7. 验收

- `idf.py build` 通过，`sdkconfig` 断言通过，`CONFIG_USE_DEVICE_AEC=y` 可见。
- 维护页能开/关 AEC，串口打印当前 AEC 模式。
- T2 真机：TTS 播报中录音，回声明显降低、无爆音（与 ADR-001 的"3 秒回环"同批验）。
- fork patch 清单里记录为第 2 条，附 diff 摘要。
