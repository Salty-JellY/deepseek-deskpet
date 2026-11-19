# ADR-001 · 音频采样率、帧长与重采样责任

> 状态：**已确认**（2026-11-18，经项目负责人确认）
> 取代：`03-tech-plan.md` §3.4 中"改板级到 16k"与"上行 20ms/24kbps 固定"两处
> 影响：`backend/app/audio_ops.py`、`backend/app/tts.py`、`backend/app/asr.py`、固件 `audio_service.h` 一行补丁、T2/T4 验收

## 1. 问题

文档把"录音 16k / 播放 16k"写成需要改板级 `config.h` 的硬指标，同时又承认上游是 24k、说"动手前先确认"。这三件事混在一起：

1. 板级 I2S/Codec 跑多少？
2. 送进 Opus 编码器的是多少？
3. 服务端该收到什么、该发什么？

不拆开，T2（音频闭环）一定会在这里卡住，而且改错方向会连带 AEC 参考通道一起返工。

## 2. 事实（源码，非文档转述）

| 事实 | 位置 |
|---|---|
| 板级输入/输出采样率都是 **24000** | `boards/waveshare/esp32-s3-touch-amoled-2.16/config.h` |
| Opus 编码器固定 **16k / mono / 60ms / VBR(auto) / DTX 开 / FEC 关** | `audio/audio_service.h`：`OPUS_FRAME_DURATION_MS 60`、`AS_OPUS_ENC_CONFIG` |
| 输入侧：codec 24k ≠ 16k 时，`AudioService` 自动建 24k→16k 重采样器，喂给编码器 | `audio/audio_service.cc` `Initialize()` |
| 输出侧：解码器按服务端 hello 的 `sample_rate` 重建；与 codec 输出率不同时自动建重采样器回 24k | `audio/audio_service.cc` `SetDecodeSampleRate()` |
| 设备 hello 通告 `sample_rate: 16000`（硬编码），`frame_duration` 取 60 | `protocols/websocket_protocol.cc` `GetHelloMessage()` |
| 通道打开时会比对服务端采样率与 codec 输出率，不等就打 warning | `application.cc` `OnAudioChannelOpened` |
| DeepSeek ASR 接受 16bit PCM WAV 或 Ogg Opus，采样率支持 16k/24k 等，≤8MiB、≤120s、非流式 | DeepSeek API 文档 |

结论：**上游已经替我们做完了重采样**。"改 config.h 到 16k"是多余且有害的动作——它会同时影响 ES7210 的 4 通道/AEC 参考采集、ES8311 播放时钟、AFE 的模型输入假设，而这些都没在真实硬件上验证过。

## 3. 选项

| 方案 | 做法 | 代价 |
|---|---|---|
| A. 全链路 16k | 改板级 config.h 到 16k，删掉重采样 | 动 AEC 参考链路；无实测依据；与上游后续合并易冲突 |
| B. 全链路 24k | 改 `AS_OPUS_ENC_CONFIG` 到 24k、hello 通告 24k | 要改上游音频服务；ASR 侧仍需服务端处理；帧长/码率连带 |
| **C. 上行 16k / 下行 24k（采用）** | 板级不动；上行沿用 16k 编码；下行让服务端按 24k 编码，hello 回 24000 | 上下行不对称，需在协议里写清楚 |

## 4. 决定

1. **板级 `config.h` 不动**，I2S/Codec 保持 24k。上游重采样链路视为既定能力。
2. **上行**：Opus **16k / mono / 60ms / VBR**。服务端必须按 60ms 帧、16k 解码。
3. **下行**：服务端 hello 返回
   ```json
   {"type":"hello","transport":"websocket","session_id":"...",
    "audio_params":{"format":"opus","sample_rate":24000,"frame_duration":20}}
   ```
   并按 **24k / mono / 20ms** 编码 Opus（每包 20ms，决策 a 已确认，见 §6.2）。理由：TTS 原生输出就是 24k PCM，直编省一次降采样；PyAV 的 libopus 只稳定产出 20ms 包；设备解码器按服务端 `frame_duration` 重开（`AS_OPUS_GET_FRAME_DRU_ENUM` 支持 20ms）。
4. **重采样责任在服务端**：TTS 若返回 wav 或 pcm，统一转成 24k/16bit/mono 再进 Opus 编码器。设备侧不做格式协商。
5. **ASR 输入**：服务端把设备上行的裸 Opus 包逐个解码成 PCM，再封 16bit WAV（16k/mono）上传 `/v1/tools/asr`。**不必封 Ogg**——WAV 更简单，且 16k 在支持列表内。
6. **`server_frame_duration` 下行必须回 20**，且实际按 20ms/包发送；回 60 而发 20ms 包、或反过来，都会让解码帧长与缓冲计算错位。**上行**解码不要求固定包长：设备发的是 60ms 包，PyAV 逐包 `decode()` 即可（§6.1 已验证）。
7. **fork 内一处刻意偏离上游**：把 `AS_OPUS_ENC_CONFIG` 的 `.enable_dtx` 改为 `false`。

   - 原因：DTX 在静音段**不发包**，服务端解码出的 PCM 会缺帧，时长统计与 ASR 尾音都会被影响。
   - 代价：静音段多传少量包，PTT 单次几秒语音可忽略。
   - 记为 fork patch 第 1 条，单独提交，便于跟上游合并。

## 5. 后果

- **下行解码变速风险**：如果服务端写 `sample_rate:16000` 却发 24k Opus，设备按 16k 解码 → 播放变慢/变调。这条必须写进后端单测（断言 hello 的 rate 与编码器 rate 一致）。
- **日志噪音**：设备 hello 通告 16000，而 codec 输出 24000，`OnAudioChannelOpened` 每次都打 "resampling may cause distortion" 的 warning。这是**预期噪音**，不是故障，别去追。若想消除，只能改上游 hello 通告值，本包不做。
- **PTT 尾音**：编码器只处理完整的 60ms 帧，松开按键时最多有 <60ms 未编码音频被丢弃。v0.3 接受；若 ASR 实测丢尾字，再加 `FlushEncoder()`（补静音凑整帧）。
- **上行延迟**：首包最早在按下后 60ms 产生，叠加通道建立（见 ADR-003），不影响 2.5s 目标。
- **下行抖动缓冲变小**：设备侧 `MAX_DECODE_PACKETS_IN_QUEUE = 1200 / OPUS_FRAME_DURATION_MS = 20 包`。下行用 20ms 包时缓冲只有 **400ms**（原先 60ms 包对应 1200ms）；WiFi 抖动超过 400ms 就会丢包、出现断续。T2 真机必须专门测这一项。
- **文档**：`03-tech-plan.md` §3.4/§4.2/§7.1 需按冲突清单改写。

## 6. 待实测（不得当成事实）

| 项 | 怎么测 | 影响 |
|---|---|---|
| PyAV 裸 Opus 包解码参数（16k/60ms/单声道，无容器） | 单测：读 3 秒上行包序列，解出 PCM 样本数 ≈ 48000 | 不对就退回 Ogg 封装 |
| ASR 对 16k WAV 的中文准确率 | 20 条测试集（见 T4） | <90% 时试 24k 上采样 |
| 服务端 Opus 24k 编码在 PyAV 下的实际码率 | 打印包大小分布，目标 24–40kbps | 过高则降到 32kbps 上限 |

### 6.1 实测结果（2026-11-18，PyAV 19.0.2 / Python 3.12.9 / Windows）

脚本：`backend/checks/opus_roundtrip.py`、`backend/checks/opus_packet_duration.py`。

| 结论 | 数据 |
|---|---|
| 裸包解码**可行**，无需 Ogg 封装 | 3 s 序列解出 3009 ms（1.003×），最佳对齐 rms 259（正弦幅度 9000） |
| 下行 24k 编码（喂 60ms，被拆成 3×20ms 包） | 3007 ms（1.002×），rms 301，实测 42.6 kbps（50 帧/151 包） |
| 上行 16k 编码 | 36.3 kbps，落在 §6 待实测目标的 24–40 kbps 区间 |

**三个必须知道的 PyAV 坑（否则会得到 18 倍长度或静音）**

1. 解码器必须设 `extradata = OpusHead`（`b"OpusHead"+[1,ch]+preskip+rate+gain+0`）。不设时 libopus 按 **48kHz/6 声道** 解 → 长度变成 3×6=18 倍。
2. 解码输出恒为 **48kHz**（与 hello 里的采样率无关），要用 `av.AudioResampler` 显式降到 16k/24k。
3. `bytes(frame.planes[0])` 返回的是**超额分配的缓冲区**（6 声道大小）。必须用 `frame.to_ndarray().tobytes()`，否则又是 6 倍。

### 6.2 下行帧长：已确认 (a) = 20ms

PyAV 的 libopus 编码器**只出 20ms 包**：喂 60ms（960 样本 @16k / 1440 @24k）会被拆成 3 个 20ms 包（`duration=320`/`480`，`opus_packet_duration.py` 实测）。因此 hello 不能回 60。

**决定（a）已确认（2026-11-18）**：

- hello 回 `audio_params: {format:"opus", sample_rate:24000, frame_duration:20}`，服务端按 **20ms/包** 编码下行。
- 放弃 (b)（ctypes 调 libopus `OPUS_FRAMESIZE_60` 或 ffmpeg `-frame_duration 60`）：多一条平台相关依赖，只为省每包几十字节的头开销，不划算。
- 设备侧可行：`SetDecodeSampleRate()` 会按 hello 的 `sample_rate/frame_duration` 重开解码器，`AS_OPUS_GET_FRAME_DRU_ENUM(20)` 存在，`decoder_frame_size_ = 24000/1000*20 = 480` 样本。
- 上行不受影响：设备仍发 60ms 包，服务端逐包解即可（§6.1 已验证；`decode()` 不要求包长固定）。
- 代价：抖动缓冲从 1200ms 降到 400ms（§5），T2 必须实测。

**本决策新增的待实测**：设备播放 20ms 下行包是否正常（T2 真机）；真实设备录制的 60ms 上行包解码（T2）。

## 7. 验收

- `idf.py build` 通过，且 `config.h` 无 diff。
- 后端单测：`hello` 的 `sample_rate == 24000`、`frame_duration == 20`，且与下行编码器参数一致。
- 设备串口日志：上行帧长 60ms、编码采样率 16000；下行解码 24000/20ms、无重采样日志。
- 3 秒回环：设备录 → 后端 ASR 出文本 → TTS → 设备播，全程无变速/爆音；20ms 包连续播放 30s 无欠载。
