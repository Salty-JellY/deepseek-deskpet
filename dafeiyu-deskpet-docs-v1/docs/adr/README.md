# ADR 索引 · 大肥鱼桌宠 P0 决策包

> 版本：v0.6（2026-11-26）
> 状态：23条已确认决策；主文档当前 **01 v1.11、02 v2.19、03 v1.17**。ADR-007主题/设置与新ADR-022待办状态确认本批软件实现；KEY保持现状。具体缺口见[计划核对](../../../docs-impl/plan-audit-2026-11-26.md)，T13采样进行中不代表长稳已通过。
> 依据：`78/xiaozhi-esp32@v2.5.2` 源码逐文件核对（2026-11-18）+ DeepSeek 官方 API 文档 + 干活端构建实测。

---

## 0. 为什么要有这一层

原文档（01/02/03）里多处写的是"待实测/以源码为准/动手前先确认"。这些不是可延后的细节，而是**会决定固件和后端同时返工的岔路口**。ADR 把每个岔路口的事实、选项、结论固定下来；主文档只留结论并回链到这里，避免以后再出现同一件事两种写法。

约定：

- **状态**：`提议` → `已确认` → （`被取代` / `作废`）。改状态必须写日期与原因。
- **冲突时以 ADR 为准**；主文档与 ADR 不一致，视为主文档的 bug。
- 一条 ADR 只回答一个问题，结论必须能落地成代码或协议字段。
- **待实测项不写成事实**。没有板子/没有 key 的，一律标 `待实测`。

## 1. P0 决策摘要

| ADR | 决策（一句话） | 最大收益 | 落地前提 |
|---|---|---|---|
| [001 音频参数与重采样](ADR-001-audio-rate-and-resample.md) | 板级 24k 不动；上行 Opus **16k/60ms**、下行 Opus **24k/20ms**；重采样责任在服务端 | 省掉改板级 config.h 与 AEC 返工；下行用 PyAV 能出的 20ms 包 | 后端编码参数与 hello 一致 |
| [002 控制通道与协议真源](ADR-002-control-channel-and-protocol-truth.md) | 音频通道沿用上游协议；**另开一条常连控制通道**承载 `ui.*`/提醒/OTA | 不改上游音频状态机，推送不受会话限制 | 双 TLS 内存实测通过 |
| [003 PTT 按键](ADR-003-ptt-key.md) | **Key3/GPIO18** 长按 300ms = PTT（厂商文档确认该键存在），**BOOT 兜底**；逻辑抽 `PttController` | 恢复产品原设计，语音不再挤占 BOOT | H1 实测按键电气特性 |
| [004 闹钟与电源归属](ADR-004-alarm-and-power-ownership.md) | 闹钟**云端真源 + NVS 镜像**，设备本地定时器判定响铃；PCF85063 降级为可选 | 断网也能响，且不必等 RTC 驱动 | 禁用上游 5 分钟自动关机 |
| [005 设备侧 AEC](ADR-005-device-aec.md) | **补 Kconfig 白名单**启用设备 AEC（上游漏了本板），构建断言卡死 | 拿回 ES7210 参考通路，为 realtime 打断留基础 | 真机验 AEC 效果（H9） |
| [006 SD 素材存储](ADR-006-sd-asset-storage.md) | 字库/表情/提示音放 **SD 主存储**，PSRAM 只缓存热状态；无卡降级到 assets 兜底 | 解开 8M assets 与 1.1MB app 余量的双重压力，素材更新免烧写 | 卡顺序读 ≥2MB/s（H12） |
| [007 UI 主题](ADR-007-ui-themes.md) | 只换配色 token，3 内置 + SD 自定义；**不做宠物皮肤、不改字号** | 换肤不动布局，SD 主题拷文件即用 | 切换 <300ms、无残留旧色 |
| [008 音乐播放器](ADR-008-music-player-page.md) | **第 5 页**，只放 SD 上的 Ogg Opus；语音/闹钟抢占自动暂停 | 复用 OggDemuxer + Opus 解码，零新依赖 | 焦点管理正确、拔卡不崩 |
| [009 待办显示容量](ADR-009-bounded-todo-display.md) | 设备最多显示 **24 条**，超限显示条数/总数；后端保留全部并下发完整计数 | 复用现有 8 屏 × 3 行，不再静默截断 | 后端重启与新固件配套验证 |
| [010 控制通道所有者](ADR-010-control-channel-owner.md) | 固定 **4 KiB 栈任务 + 4×256 B 发送队列**，统一回收、pong 超时与封顶退避 | 网络等待不再占用 PTT 定时器任务；重连不累积资源 | 真机确认栈和内部 RAM 余量、断线恢复 |
| [011 手动 PTT 策略](ADR-011-manual-ptt-policy.md) | 日常只用 KEY 手动录音、BOOT 只停止/取消，禁用唤醒词但保留 AEC；代次取消 + 60 秒上限 | 松键后迟到的连接不再开麦；不加任务或音频缓存 | 真机验证慢连接松键、播报打断、超时重按 |
| [012 音频轮次归属](ADR-012-audio-round-ownership.md) | stop 单次消费、音频/取消位独立，start/abort/断线取消并等待旧任务 | 避免重复写入、跨轮串音和断线孤立任务 | 后端回归及连续 PTT 验机 |
| [013 语音业务结果](ADR-013-truthful-voice-actions.md) | 完成待办只接受唯一匹配，语音播报真实总数，未接通闹钟明确拒绝 | 避免误勾、漏数及虚假成功 | 数据隔离回归与真机语音核对 |
| [014 Flash 对话](ADR-014-flash-conversation.md) | 分类和对话统一 Flash；普通问题完整思考回答，后端保存 6 轮/6000 字/10 分钟历史，移除 Hermes 分流 | 能承接追问、分析和代码问题，设备无增量 | 真实 API 冒烟与语音验机；执行能力仍依赖真实工具 |
| [015 局域网管理页](ADR-015-local-assistant-management.md) | 原生单页配置每设备人设/声音/思考/长度/待办权限，独立口令、版本控制、下一轮生效 | 用户自行调整，不改代码或烧录，旧任务不回填清空的记忆 | API/流水线与真实浏览器回归；试听有界、设备资源无增量 |
| [016 真实数据与变更推送](ADR-016-real-data-and-change-push.md) | 查询日期独立、读取真实天气/单日日程、变更推相关 UI；未接通控制明确拒绝 | 不编数字、不查错日、不假报成功，不增设备资源或模型调用 | 日期/隔离/推送回归、真实分类/天气源冒烟与语音验机 |
| [017 助手真实工具](ADR-017-agent-tools.md) | 完整待办增查改删/恢复、批量确认/最近操作撤销、有界编排；复用板级 MCP 状态/音量/亮度 | 模型能选择真实能力，结果来自数据库/回执，不靠成功话术；设备资源不增加 | 隔离库与语音流水线/MCP回归、真实Flash选工具；实际声音/亮度与删除恢复由负责人验机 |
| [018 夜间显示第一阶段](ADR-018-night-display-stage-one.md) | 复用现有LVGL计时器，首触只唤醒/30秒回黑，保留亮度、禁用旧闲置关机；CPU睡眠/低电/闹钟后续 | 不加任务/大缓存，先交付夜间显示行为 | 标准构建、虚拟时钟/PTT回归；暗室、唤醒速度与持续运行待真机 |
| [019 本地闹钟闭环](ADR-019-local-alarm-loop.md) | 最多20项语音CRUD/确认/撤销，alarm.v1原子NVS/真实ACK，本地到点、3秒小铃声和首触停止 | 已校时持续供电时断网可响；固定4KiB栈，不加音频任务 | 隔离库/虚拟硬件/真实Flash选择与标准构建；出声、断网与heap/stack待真机 |
| [020 单一后端地址配置](ADR-020-backend-address-configuration.md) | 复用原配网页，控制与引导同源、保存后重启；不新增HTTP任务 | 改后端IP不再要求重编译，避免两条通道连接不同后端 | 配置/解析/控制回归与标准构建；手机配网/TLS/实际资源待验 |
| [021 BOOT长按配网](ADR-021-boot-provisioning-entry.md) | 亮屏空闲长按3秒直接配网，首按/忙碌保护，原请求防重与分配失败重试 | 无须抢启动窗口，不新增常驻任务或页面 | 实际按键/请求回归与标准构建；热点/手机和保护行为待真机 |
| [022 待办触摸保存反馈](ADR-022-todo-delivery-feedback.md) | 单项在途/快照状态确认，3秒或断线回退；固定≤64 B状态，无新任务/协议字段 | 不把入队当保存、不在失败时假勾选 | 软件状态/代次/超时回归与标准构建，待负责人刷机 |
| [023 SD离线显示缓存](ADR-023-offline-display-cache.md) | 两槽固定格式、绑定设备/完整URL；已有实时值优先，缓存不解锁待办修改 | 冷启动显示旧内容并明确来源；未授时仍--:-- | 软件回归/构建见HANDOFF §7.23，待刷机 |

## 2. 源码核对事实（替代文档转述）

每一条都可在 `78/xiaozhi-esp32@v2.5.2` 对应文件里直接看到。**主线代码凡与下表冲突，以下表为准。**

| ID | 事实 | 来源 |
|---|---|---|
| F1 | 板级 `AUDIO_INPUT_SAMPLE_RATE` / `AUDIO_OUTPUT_SAMPLE_RATE` 均为 **24000** | `main/boards/waveshare/esp32-s3-touch-amoled-2.16/config.h` |
| F2 | Opus 编码固定 **16k / mono / 60ms / VBR(auto) / DTX 开 / FEC 关 / complexity 0** | `main/audio/audio_service.h`（`OPUS_FRAME_DURATION_MS 60`、`AS_OPUS_ENC_CONFIG`） |
| F3 | 24k↔16k 重采样**已内置**：输入侧 24k→16k 送编码器；输出侧按服务端 hello 的采样率解码，再重采样回 24k | `main/audio/audio_service.cc`（`Initialize`、`SetDecodeSampleRate`） |
| F4 | 设备 hello 里的 `audio_params.sample_rate` **硬编码 16000**，与 F1 不矛盾（见 ADR-001） | `main/protocols/websocket_protocol.cc`（`GetHelloMessage`） |
| F5 | 二进制帧：version 2 = 8 字节头（`version/type/reserved/timestamp/payload_size`，大端）；version 3 = 4 字节头（`type/reserved/payload_size`）；`version` 来自 NVS `websocket/version` | `main/protocols/protocol.h`、`websocket_protocol.cc` |
| F6 | WS **按需连接**：`Start()` 不建连，`OpenAudioChannel()` 才建；无客户端心跳；**120 秒无任何入帧即判超时**；断线后由 `OnAudioChannelClosed` 回落 idle | `websocket_protocol.cc`（`OpenAudioChannel`、`Protocol::IsTimeout`）、`application.cc` |
| F7 | 通道打开 → `PowerSaveLevel::PERFORMANCE`；通道关闭 → `LOW_POWER` + 回 idle。PERFORMANCE 没有其它出口 | `application.cc`（`OnAudioChannelOpened/Closed`） |
| F8 | 设备上行 JSON 只有三种：`listen`（start/detect/stop + mode）、`abort`、`mcp` | `main/protocols/protocol.cc` |
| F9 | 服务端下行已支持的 type：`tts`（start/stop/sentence_start）、`stt`、`llm`、`iot`、`mcp`、`notify`（audio_url + subtitles）、`alert`、`custom` | `application.cc`（`OnIncomingJson`） |
| F10 | 板级**只初始化了 BOOT(GPIO0)** 一个按键：单击 = `ToggleChatState()`，双击 = 切 AEC；**没有任何 GPIO18/Key3 代码** | `main/boards/waveshare/esp32-s3-touch-amoled-2.16/esp32-s3-touch-amoled-2.16.cc`（`InitializeButtons`） |
| F10b | 但**厂商官方板载资源写明"GPIO 18 按键，支持自定义功能"**，第三方实机笔记也确认三颗键 | [docs.waveshare.net](https://docs.waveshare.net/ESP32-S3-Touch-AMOLED-2.16/) |
| F11 | PWR 键由 AXP2101 处理：`0x22=0b110`、`0x27=0x10` → **长按约 4 秒硬件关机** | 同上（`class Pmic`） |
| F12 | 上游自带 `PowerSaveTimer(-1, 60, 300)`：**放电时 60 秒熄屏降亮度、300 秒直接 PMU 关机**，且只在放电时启用 | 同上（`InitializePowerSaveTimer`、`GetBatteryLevel`）、`main/boards/common/power_save_timer.cc` |
| F13 | 屏幕**没有独立电源轨**：PMIC 只开 DC1(3.3V) 与 ALDO1(MIC)，其余 DC/LDO 全关；"背光"其实是向 CO5300 写亮度寄存器 `0x51` | 同上（`Pmic` 构造、`class CustomBacklight`） |
| F14 | TCA9554 IO 扩展器**只在 1.75 英寸变体初始化**，2.16 板未初始化 | 同上（`#if CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_1_75`） |
| F15 | 触摸 = CST9217，I2C 400kHz，`mirror_x=1, mirror_y=1`，INT=11、RST=40，已实现 | 同上（`InitializeTouch`） |
| F16 | 所有 flush 区域被强制对齐到偶数坐标（`rounder_event_cb`），1px 线条/奇数列布局会多刷一行/列 | 同上（`class CustomLcdDisplay`） |
| F17 | 板级**没有任何 RTC / IMU / SD 初始化代码** | 同 F10 文件全文 |
| F18 | DeepSeek ASR = `POST https://api.deepseek.com/v1/tools/asr`（multipart `file`，16bit PCM WAV 或 Ogg Opus，采样率支持 8k/16k/22.05k/24k/32k/44.1k/48k，≤8MiB，≤120s，非流式）；TTS = `POST https://api.deepseek.com/v1/tools/tts`（`text`/`voice_id`/`format=wav\|pcm`，pcm 为 **24kHz 16bit mono**，也可 `wss://` 流式） | DeepSeek 官方 API 文档（2026-11 版） |
| F19 | `USE_DEVICE_AEC` 的 Kconfig depends 白名单**不含本板**（1_75/1_75C/2_06 都在），故 `config.json` 里的 `CONFIG_USE_DEVICE_AEC=y` 被静默丢弃，`sdkconfig` 只剩 `USE_AUDIO_PROCESSOR=y` | `main/Kconfig.projbuild`、`main/boards/.../config.json` |
| F20 | 实际使用的 `partitions/v2/16m.csv`：nvs 16K@0x9000、otadata 8K@0xD000、phy_init 4K@0xF000、ota_0/1 各 **4032K**（0x20000 / 0x410000）、assets **8M**@0x800000；`xiaozhi.bin` 现状 **2.82MB** | `partitions/v2/16m.csv`、干活端构建实测 |
| F21 | PyAV 的 libopus 编码器**只稳定出 20ms 包**：60ms 输入被拆成 3 个 20ms 包 | `backend/checks/opus_packet_duration.py` 实测（ADR-001 §6.1） |

## 3. 待硬件实测清单

板子到手后**按顺序**过一遍，结果回填本表；未测项不得写进验收结论。

| ID | 要确认的事 | 为什么重要 | 不成立时的退路 |
|---|---|---|---|
| H1 | GPIO18 按键的电气特性（静态/按下电平、去抖、是否被外设复用） | 决定 PTT 主键是否可用 | 厂商文档已确认该键存在；若不可用，ADR-003 兜底切 BOOT |
| H2 | PCF85063 的 INT 是否接 GPIO13、是否有备电 | 决定闹钟深睡唤醒与断电走时 | ADR-004：内部 RTC timer，PCF85063 降级可选 |
| H3 | QMI8658 / MicroSD 是否实际焊接可用 | F-24 敲击、P1 白噪音/录音依赖 | 砍 P1，不影响 P0 |
| H4 | 双 TLS 连接（控制 + 音频）时内部 RAM 余量 | 决定 ADR-002 双通道能否成立 | 退回单通道常连，改上游两处代码 |
| H5 | `esp_lcd_panel_disp_on_off(false)` + 亮度 0 后是否真的无可见光 | F-12 夜间验收 | 加 PMIC 策略或加深睡 |
| H6 | 熄屏 + WiFi 保持 + light sleep 的实际电流 | 产品 §7 的 5–12mA 只是估算 | 校准掉电模型，必要时改推送策略 |
| H7 | 熄屏状态下喇叭/功放能否在 300ms 内上电响铃 | 闹钟响不响 | 保留 ES8311 + PA 常供电，或唤醒后延迟响铃 |
| H8 | QSPI 40MHz 下 480×480 全屏刷新与局部刷新实测帧率 | 02 的 25fps 目标与切页 250ms | 降到局部刷新/减少重绘面积 |
| H9 | 补 Kconfig 白名单后设备 AEC 的真实抑制效果、大音量是否自激 | 决定"硬件 AEC"能否写进验收 | ADR-005：关掉即回退为 PTT 半双工，删 AEC 指标 |
| H10 | 设备播放 **20ms 下行包**（24k）是否正常、30s 连续播放是否欠载 | 决定下行帧长是否维持 20ms | 回退 60ms 包（后端绕 PyAV，用 ffmpeg/ctypes 出 60ms），设备抖动缓冲回到 1200ms |
| H11 | 分区余量：加 UI 后 `xiaozhi.bin` 是否 < 3.7MB | 4032K 上限，超了 OTA 就装不下 | 字库/表情挪到 assets 或 SD；必要时改分区表（需整片重刷） |
| H12 | SD 实际模式与吞吐（SDMMC 1-bit 还是 SPI、顺序读 MB/s）、QOI 解码耗时 | 决定表情能否按 ADR-006 从 SD 热加载 | <1MB/s 则冷状态改静态图，热状态仍留 PSRAM |

## 4. 与主文档的冲突清单（v1.1–v1.3 已按此回改）

| 位置 | 原写法 | 已改为 | 依据 |
|---|---|---|---|
| `03 §3.4` | 录音/播放 16kHz | 上行 16k，**下行 24k** | ADR-001 |
| `03 §3.4` | Opus 20ms 帧、上行 24kbps | **60ms 帧、VBR** | F2 |
| `03 §3.4` | 下行 24kbps、服务端降到 16k 再编 | 下行 24k 直编，**不降采样** | ADR-001 |
| `03 §3.4` 注 | "需改板级 config.h 到 16k" | **不改** config.h | ADR-001、F3 |
| `03 §3.6` | Key3/GPIO18 长按 PTT | **Key3 主键（BOOT 兜底）** | F10b、ADR-003 |
| `03 §3.7` | 断屏电源轨 `ALDO3`、light sleep 伪代码 | 屏 = CO5300 off + 亮度 0；禁用 300s 自动关机 | F12、F13、ADR-004 |
| `03 §4.1`（旧） | 客户端 15s ping、30s 无 pong 重连 | 音频通道**无心跳**；控制通道 20s 心跳 | F6、ADR-002 |
| `03 §4.2`（旧） | `hello{fw,board,caps}`、`audio.start/end`、`state` | 设备只有 `listen/abort/mcp` | F4、F8 |
| `03 §4.2`（旧） | `tts.start/end`、`ui.*` 直接塞进音频通道 | `tts{state:...}` + 业务消息走控制通道 | F9、ADR-002 |
| `03 §4.2`（旧） | 音频帧 `[1B type][2B seq][opus]` | BinaryProtocol3 4 字节头 | F5 |
| `03 §5.3` | `alarms` 表只在云端 | 云端真源 + NVS 镜像 | ADR-004 |
| `01 F-21` | F-21"本地存储，RTC 唤醒" | 云端真源 + 本地镜像，内部定时器即可 | ADR-004 |
| `01 §7` | 夜间熄屏"保持连接 + light sleep" | 成立，但必须先禁用上游 300s 关机 | F12 |
| `01 §6.3` | PWR 长按 ≥6s 关机 | **4–6s（待实测）** | F11 |
| `02 §3.8` | 屏幕电源轨断电、界面不渲染 | 同一目标，实现是 CO5300 off + 亮度 0 | F13 |
| `02 §2.2` vs `03 §7.3` | 中文 14/17/19/22/28 五档 vs 只做 18/28/58 | 需在字号稿里二选一（**本包未定，列 P1**） | — |
| `03 §3.8` | BOOT 长按 8s 直接进配网 | 改为 BOOT 长按 3s 进维护菜单，再选配网 | T14、ADR-003 |
| `03 §3.4` | 下行 Opus 24k/60ms；AEC"上游已配好" | 下行 **24k/20ms**；AEC 需补 Kconfig 白名单 | ADR-001 §6.2、ADR-005、F19/F21 |
| `03 §7.1` | ota 各 4M、storage 7.9M@0x820000 | **ota 各 4032K、assets 8M@0x800000**，并列出 app 余量风险 | F20、H11 |
| `01 §4` | 麦克风"硬件回声消除" | "AEC 参考电路 + 需补丁启用" | ADR-005、F19 |

> 表中「字库档位」一行不属于 P0，但同样是"两种写法"，建议并入下一批 ADR。

## 5. 复核方式

```powershell
# 只读核对（不需要克隆整个仓库）
$tag = 'v2.5.2'
$base = "https://cdn.jsdelivr.net/gh/78/xiaozhi-esp32@$tag/main"
Invoke-WebRequest "$base/audio/audio_service.h" -OutFile audio_service.h
Invoke-WebRequest "$base/protocols/websocket_protocol.cc" -OutFile websocket_protocol.cc
Invoke-WebRequest "$base/boards/waveshare/esp32-s3-touch-amoled-2.16/esp32-s3-touch-amoled-2.16.cc" -OutFile board.cc
```

仓库克隆后（T1 会做），用 `git show v2.5.2:main/...` 复核，避免 CDN 缓存。

## 6. 原始后续清单（实施状态以最新ADR/HANDOFF为准）

1. 字库档位与 `lv_font_conv` 工具链（02/03 冲突）。
2. 离线缓存包定义已由ADR-023明确：允许跨日旧显示并明确标识，不冒充实时数据、不在离线设备执行04:00清理。
3. 确认流程措辞统一（写前确认 vs 写后 5s 撤销）。
4. TLS 时间鸡生蛋（冷启动无有效时间如何校验证书）。
5. 后端章节：会话、鉴权、调度器、错误码表、成本预算、可执行测试集。
