# 大肥鱼桌宠 · 技术方案 v1.6

> 目标板：Waveshare ESP32-S3-Touch-AMOLED-2.16
> 配套：`01-product-design.md`（需求）、`02-ui-spec.md`（界面）、[`docs/adr/`](adr/README.md)（P0 决策与源码核对事实）
> 状态：方案定稿，可直接拆任务实现
> 最后更新：2026-11-18
> v1.1：§3.4 音频参数、§3.6 按键、§3.7 电源、§4 通信协议（整节重写）、§5.2/5.3/5.4/5.6、§6 上行预算、§8 风险、§9 T8。
> v1.2（同日）：§3.6 按键改 Key3 主键 / BOOT 兜底、§3.8 维护菜单入口、§9 新增 **T0 备份出厂固件** 与 **T14 维护菜单自检页**。
> v1.3（同日）：§3.4 下行帧长 20ms + 设备 AEC 补丁、§7.1 分区表改实测值、§8 新增 OTA 余量与 AEC 风险、§9 T1/T2 验收补断言。
> v1.4（同日）：§5.3 新增 `devices.alarm_version`、§4.2 补 `alarm.sync` 版本语义、§9 T5 验收补版本断言。
> v1.5（2026-11-19）：素材改为 **SD 主存储 + PSRAM 热缓存**（ADR-006）：§3.2 加 `storage/`、§7.1/§7.2/§7.3 调整、§8 OTA 余量降级、§9 T1/T7/T14 补 SD 验收。
> v1.6（2026-11-19）：新增 UI 主题与音乐播放器（ADR-007/008）：§3.2 加 `ui/theme`、`music/`，§9 新增 T15/T16（P1，不阻塞 P0）。
> **协议与音频参数的唯一真源是 ADR-001/ADR-002/ADR-005**；本文件与 ADR 冲突时以 ADR 为准。

---

## 1. 技术路线选择（含否决理由）

| 路线 | 说明 | 结论 |
|---|---|---|
| **A. fork `78/xiaozhi-esp32`，换 UI + 换后端** | 该固件 v2.5.2 已官方适配本板；音频链路（ES7210 AEC、Opus、VAD、WakeNet）、配网、OTA、协议全现成 | ✅ **采用** |
| B. 从 ESP-IDF 从零写 | 音频/AEC/唤醒/协议全要自己搞，预计多花 3–4 周 | ❌ 否决 |
| C. 刷 ESP-Claw（乐鑫官方，已适配本板） | Agent 能力强、MCP 双向，但**语音对话尚未实现**（issue #83），只能 IM 聊天 | ❌ 本阶段否决，留作备选 |
| D. 设备跑 Hermes / 本地大模型 | 8MB PSRAM + 16MB Flash，跑不了 Python 与可用中文模型 | ❌ 物理不可行 |

**关键判断**：真正贵的不是 UI，是**音频前端**（AEC、降噪、VAD、唤醒、Opus）。小智固件已经把这部分调好了，UI 反而是最容易替换的一层。所以策略是「**保音频、换界面、换大脑**」。

## 2. 系统架构

```
┌──────────────── ESP32-S3 (固件) ────────────────┐        ┌────────── 云端 (首尔 CVM) ──────────┐
│                                                 │        │                                    │
│  [UI Task]  LVGL 5 页 + 浮层 + 表情动画          │        │  [FastAPI + WebSocket]              │
│      ↕ 事件队列                                  │        │    ├─ ASR  → DeepSeek /asr         │
│  [App Task] 状态机：IDLE/LISTEN/THINK/SPEAK      │◀──WSS──▶    ├─ 意图 → DeepSeek chat(JSON)   │
│      ↕                                           │        │    ├─ 数据 → SQLite(待办/日程/缓存)  │
│  [Audio In] ES7210 → AEC → VAD → Opus            │        │    ├─ TTS  → DeepSeek /tts         │
│  [Audio Out] Opus → ES8311 → PA                  │        │    ├─ 天气 → open-meteo(缓存)        │
│  [Net] WebSocket 客户端 + 心跳 + 重连             │        │    └─ 复杂任务 → Hermes(子进程/异步)  │
│  [Power] AXP2101 电量/充电 + light sleep          │        │                                    │
│  [Input] 触摸手势 + 3 按键                       │        │  [systemd] 常驻 + 日志 + 健康检查     │
└─────────────────────────────────────────────────┘        └────────────────────────────────────┘
```

设备与云端职责边界：**设备不持久化业务数据**（只缓存当天 UI 数据），**云端不参与音频渲染**。

## 3. 固件设计

### 3.1 技术栈

| 项 | 选型 | 说明 |
|---|---|---|
| 框架 | ESP-IDF **≥ v6.0.1**（实测 v6.1.1） | xiaozhi v2.5.2 的 `main/idf_component.yml` 声明 `idf: '>=6.0.1'`，**已不支持 5.x**；上游推荐 `release/v6.1` 分支 |
| UI | **LVGL 9.x**（xiaozhi 依赖 `lvgl ~9.5.0`） | 不用 Brookesia 的应用框架，只取其显示驱动 |
| 唤醒 | esp-sr（WakeNet） | 自定义词"大肥鱼"（训练见 §3.9） |
| 音频 | esp_codec_dev（ES8311/ES7210）+ esp-sr AFE | 复用小智 `main/audio/` |
| 协议 | WebSocket + JSON + 二进制音频帧 | 兼容小智协议并扩展业务消息 |
| 存储 | NVS + LittleFS(storage 分区) + SD | 配置 / 字库 / 表情 |
| 配网 | SoftAP + Captive Portal | 复用小智 `wifi_configuration_ap` |
| OTA | esp_https_ota + 双分区 | 失败回滚 |

### 3.2 工程结构（在小智 fork 上的改造点）

```
firmware/
├── main/
│   ├── boards/waveshare/esp32-s3-touch-amoled-2.16/   # 保留：板级初始化（注意有 waveshare/ 这一层）
│   ├── audio/                                        # 保留：codec/AFE/Opus/wakeword
│   ├── protocols/                                    # 保留：WebSocket 客户端
│   ├── display/                                      # 保留：CO5300 + CST9220 驱动（驱动名 cst9217）
│   ├── assets/                                       # 新增：字库、表情、提示音
│   ├── ui/                                           # 新增：LVGL 5 页 + 浮层（替换 Brookesia 界面）
│   │   ├── theme.c                                   # 新增：主题 token → lv_style（ADR-007）
│   │   └── music/                                    # 新增：音乐页与播放列表（ADR-008）
│   ├── app/                                          # 新增：状态机、业务事件路由
│   ├── storage/                                      # 新增：SD 挂载、素材包校验/加载（ADR-006）
│   ├── power/                                        # 新增：AXP2101 电源策略
│   └── main.cc                                       # 改造：启动顺序改为自建 app 循环
└── partitions.csv
```

**改造边界**（重要）：
- 只动 `ui/`、`app/`、`power/`、`main.cc`
- `audio/` 与 `protocols/` 只允许"加分支"，不允许重写
- 保留原 board 目录结构，方便后续跟上游同步

### 3.3 任务划分（FreeRTOS）

| 任务 | 优先级 | 栈 | 职责 |
|---|---|---|---|
| `ui_task` | 3 | 8KB | LVGL 渲染循环（30fps），只由事件驱动刷帧 |
| `app_task` | 4 | 8KB | 状态机、按键/触摸事件、业务消息路由 |
| `audio_in_task` | 6 | 8KB | I2S 录音 → AFE(AEC/NS/VAD) → Opus 编码 → 队列 |
| `audio_out_task` | 6 | 8KB | Opus 解码 → I2S 播放（与 TTS 流对齐） |
| `net_task` | 5 | 8KB | WebSocket 收发、心跳、重连、JSON 分发 |
| `power_task` | 2 | 4KB | 电量采样、熄屏/亮屏、light sleep 进入 |
| `led/按键` | 3 | 2KB | GPIO 中断 → 事件队列（20ms 去抖） |

队列/同步：所有跨任务通信走 `QueueHandle_t`，禁止在 UI 任务里做网络或解码。

### 3.4 音频链路参数（定死）

| 项 | 值 | 理由 |
|---|---|---|
| 板级 I2S/Codec | 24000 / 16bit / mono（**config.h 不动**） | 上游已验证的配置；改它会连带 AEC 参考链路与 I2S 时钟 |
| 上行编码 | Opus **16kHz / mono / 60ms / VBR**（约 20–26kbps） | 设备编码器固定 16k；8 秒语音 ≈ 24KB，上传 <0.5s |
| 下行编码 | Opus **24kHz** / mono / **20ms** | TTS 原生 24k PCM 直编；PyAV 的 libopus 只稳定出 20ms 包（ADR-001 §6.2） |
| 重采样 | 上行 24k→16k、下行 24k 直解，均由固件 `AudioService` 内置 | 服务端不做 16k 降采样 |
| AEC | 开启（设备侧 AFE，`CONFIG_USE_DEVICE_AEC=y`）；**需 fork 补 Kconfig 白名单一行**（上游漏了本板）；参考信号由 ES7210 回采；`CONFIG_USE_SERVER_AEC` 必须为 `n` | 硬件有参考通路；补丁见 [ADR-005](adr/ADR-005-device-aec.md) |
| VAD | 开启，尾静音 600ms 判定结束 | PTT 模式下仅作兜底 |
| 最大录音 | 60 秒 | 防误触 |
| 唤醒词 | WakeNet，"大肥鱼"（P1） | 需训练，先做 PTT |
| 音量 | 0–100，默认 60，最大 80（防 AEC 自激） | |
| DTX | **关闭**（fork 一行补丁，记入 patch 清单） | 静音段不发包会让 ASR 时长与尾音失真 |

> **已核对，不要再改板级 config.h**：该板源码里 `AUDIO_INPUT_SAMPLE_RATE` / `AUDIO_OUTPUT_SAMPLE_RATE` 都是 24000，但 `AudioService` 已内置 24k→16k 的编码前重采样、以及按服务端 hello 采样率解码后再回 24k 的重采样。"改 config.h 到 16k"既没必要也有害。详见 [ADR-001](adr/ADR-001-audio-rate-and-resample.md)。

> **上下行帧长不对称（已确认）**：上行 `OPUS_FRAME_DURATION_MS = 60`，设备固定发 60ms 包；下行 hello 回 `frame_duration: 20`，服务端按 20ms/包编码（PyAV 的 libopus 只稳定出 20ms）。设备按 hello 帧长重开解码器，所以可行；代价是设备解码队列按"包"计数（`1200/60 = 20` 包），抖动缓冲从 1200ms 降到 **400ms**。详见 [ADR-001](adr/ADR-001-audio-rate-and-resample.md) §6.2。

> **半双工兜底**：播放时若检测到自激，暂停录音；PTT 本身是"按住说"，天然规避。

### 3.5 显示与 UI

- 双缓冲：`480×480×2B × 2 = 900KB`（PSRAM）
- 局部刷新：时间字段/进度条用 `lv_obj_invalidate_area`
- 页面切换：4 个全屏容器水平位移，250ms 动画
- **不用 `lv_tileview`**（与列表纵向滚动抢手势），自写手势判定
- 表情：`lv_image` 指向内存映射 bin，`lv_anim` 每 66ms 换源
- 中文字库：见 §7.3

### 3.6 按键与触摸

| 输入 | 处理 |
|---|---|
| Key3 (GPIO18) | 板级新增 `Button key3_(GPIO_NUM_18)`；`OnPressDown` 记 t0 并**预热音频通道**；按住 ≥300ms → `StartListening()`（manual）；`OnPressUp`：<300ms = 单击（覆盖层操作/下一页）、≥300ms = PTT 发送；双击 = 回主界面 |
| BOOT (GPIO0) | 单击 = 开/关对话（上游语义；覆盖层可见时优先关闭/撤销）；长按 **≥3s = 维护菜单**（`ptt/source=boot` 兜底模式下改为 ≥8s）；双击 = 切 AEC（仅调试版） |
| PTT 兜底 | NVS `ptt/source`：默认 `key3`；改 `boot` 后 BOOT 按住 300ms = PTT，Key3 若可用也同时注册到同一个 `PttController` |
| PWR | 读 AXP2101 PWRON 中断（短按 = 熄屏/亮屏）；长按**4–6s**（源码注释 4s、实机笔记 6s，**待实测**）由 PMU 硬件关机，固件不介入 |
| 触摸 | **CST9220**（上游驱动名为 `esp_lcd_touch_cst9217`，芯片 ID 报 `0x9220`），I2C 400kHz 采样 → 手势仲裁（阈值见 UI 文档），配置为 `mirror_x=1, mirror_y=1` |

> **按键结论（v1.2 修订）**：上游 xiaozhi 只初始化了 BOOT，没有任何 GPIO18 代码；但**厂商官方板载资源写明"GPIO 18 按键，支持自定义功能"**，实机笔记也确认三颗键。因此 PTT 绑 Key3 长按，按下瞬间预热通道；`ptt/source=boot` 可一键切到 BOOT 兜底（维护菜单可改）。详见 [ADR-003](adr/ADR-003-ptt-key.md)。

### 3.7 电源管理

```c
// 示意代码：函数名/命令编码以实际驱动为准
// 熄屏 ≠ 断电源轨：板上屏幕与主控共用 DC1 3.3V，没有独立屏供电轨
esp_lcd_panel_disp_on_off(panel, false);                // CO5300 停显
// 亮度走 CO5300 寄存器 0x51（"背光"其实是亮度寄存器），写 0
// cmd 编码见板级 CustomBacklight：低字节是寄存器，高字节是 opcode 0x02
uint8_t zero = 0;
esp_lcd_panel_io_tx_param(panel_io, (0x02u << 24) | (0x51u << 8), &zero, 1);

// 必须禁用/替换上游 PowerSaveTimer(-1,60,300)：它在放电 300s 后直接 pmic PowerOff()
// 熄屏 + 音频空闲 + 音频通道已关 时才允许 light sleep
esp_pm_config_t pm = {.max_freq_mhz=80, .min_freq_mhz=40, .light_sleep_enable=true};
esp_pm_configure(&pm);
esp_wifi_set_ps(WIFI_PS_MIN_MODEM);
```

| 电量 | 策略 |
|---|---|
| ≥25% | 全功能 |
| 10–25% | 熄屏 + 断 WiFi + 深睡到下一个闹钟或 30min 巡检；仅闹钟可用 |
| <10% | 仅 RTC 定时 + 闹钟，屏幕与音频关 |

- 22:30 定时熄屏（NVS 可配）；允许唤醒源：按键、触摸、闹钟/日程到点
- 亮屏 30 秒无操作回黑（夜间）
- AXP2101 电量计每 60s 采样，低于阈值发本地通知页
- **闹钟**：云端真源 + NVS 镜像，本地判定响铃；深睡用 `esp_sleep_enable_timer_wakeup(next_alarm - now)`，PCF85063 降级为 P2 可选（[ADR-004](adr/ADR-004-alarm-and-power-ownership.md)）
- ⚠️ 上游 `PowerSaveTimer(-1, 60, 300)`：`cpu_max_freq=-1` 时**跳过 `esp_pm_configure`**（等于没开 light sleep），却在 300s 时调用 `pmic_->PowerOff()`。不替换它，夜间"保持 WiFi 一整夜"不可能成立

### 3.8 配网与 OTA

- 配网：首次启动，或 **BOOT 长按 ≥3s 进维护菜单**选"配网" → SoftAP `Dafeiyu-XXXX` → 手机打开 192.168.4.1 → 选 2.4G WiFi → 输入密码 → 保存进 NVS → 重启
- 配网页同时填：设备 Token、后端地址（默认预置）
- OTA：启动时 GET `/api/v1/firmware/latest?board=ws216&fw=0.3.0` → 有新版则 `esp_https_ota` 下载到 ota_1 → 校验 sha256 → 切换 → 失败自动回滚
- 升级期间屏幕显示进度，禁止断电提示

**出厂固件备份（T0，刷写前置门禁）**

- 首次刷写前**必须**整片 dump 16MB：`esptool --chip esp32s3 read_flash 0x0 0x1000000 backups\factory-<MAC>.bin`，并记录 SHA-256 与 `esptool read_mac`
- 备份文件不进 git（`backups/` 写入 `.gitignore`），本机 + 加密备份各一份
- 官方恢复镜像（合并镜像，写 `0x0`，需先 `erase-flash`）：[waveshareteam/ESP32-S3-Touch-AMOLED-2.16/firmware](https://github.com/waveshareteam/ESP32-S3-Touch-AMOLED-2.16/tree/main/firmware)，当前 2026-10-30 版
- 恢复后 NVS（WiFi/token）清空，需重新配网
- **不能双固件并存**：factory 镜像是 `0x0` 处的合并镜像、源码不公开、分区表与本项目不兼容；要保留厂测功能就用 T14 的维护菜单，不要指望双启动

### 3.9 唤醒词（P1，非阻塞）

- 工具：乐鑫 `esp-sr` 的 WakeNet 自定义训练流程（需要正样本 ≥ 500 条"大肥鱼"、负样本若干小时）
- 产出：`wn9_dafeiyu_tts` 模型文件，替换 `model` 分区
- 验收：安静环境 1m 唤醒率 ≥ 95%，电视/聊天背景 1 小时误唤醒 ≤ 2 次
- **若达不到，保留 PTT 作为唯一入口**（产品不依赖唤醒词）

## 4. 通信协议

> 本节是结论摘要；字段级定义、错误码、重连规则以 [ADR-002](adr/ADR-002-control-channel-and-protocol-truth.md) 为准。v1.0 里那套 `hello{fw,board,caps}` / `audio.start/end` / `[1B type][2B seq]` 帧头**与上游源码不符，已作废**。

### 4.1 两条连接

| 通道 | 端点 | 生命周期 | 载荷 |
|---|---|---|---|
| 音频 | `wss://<host>/ws?device_id=<id>` | PTT 按下开启、对话结束关闭（上游语义不变） | 上游 JSON + 二进制 Opus |
| 控制 | `wss://<host>/api/v1/device/ctrl?device_id=<id>` | 开机常连，指数退避重连 | 仅 JSON（业务与推送） |

- 认证：两条都带 `Authorization: Bearer <device_token>`；控制通道另带 `Device-Id: <mac>`、`Protocol-Version: 1`
- 控制通道：设备 20s 发 `ping`，30s 无 `pong` 重连；重连成功后服务端重发**全量快照**
- 音频通道：**没有心跳**；上游 120s 收不到任何帧即判超时。不要在这里加心跳，也不要指望它常连
- 二进制帧统一 **version 3**（4 字节头：`type/reserved/payload_size`，`type=0` 为 Opus），配网页写 `websocket/version=3`
- 重连退避：1→2→4→8→15→30s（上限 30s）

### 4.2 消息

**音频通道（照抄上游，不增字段）**

| 方向 | 消息 |
|---|---|
| 设备→服务端 | `hello`（`version`/`features`/`transport`/`audio_params`）、`listen{state:start\|stop\|detect,mode:manual\|auto\|realtime}`、`abort{reason}`、`mcp{payload}` |
| 服务端→设备 | `hello{transport,session_id,audio_params}`、`tts{state:start\|stop\|sentence_start,text}`、`stt`、`llm`、`iot`、`notify{audio_url,subtitles}`、`alert`、`custom` |

**控制通道（本项目自定义）**

| 方向 | 消息 |
|---|---|
| 设备→服务端 | `hello{fw,board,caps[],tz}`、`ping{ts}`、`state{battery,charging,rssi,screen}`、`ack{id,ok}`、`event{name,value}` |
| 服务端→设备 | `pong`、`ui.todo`、`ui.calendar`、`ui.weather`、`ui.prompt`、`ui.mode`、`ui.confirm`、`reminder`、`alarm.sync`、`toast`、`ota.offer`、`error{code,msg}` |

`alarm.sync` 的 `version` **按设备单调递增**，与 alarms 变更在同一事务内 +1；设备以「收到的 version ≠ 本地 ver」为写入条件（[ADR-004](adr/ADR-004-alarm-and-power-ownership.md) §4.1）。其余业务消息**只走控制通道**；音频通道里出现的 `ui.*` 一律视为错误。

### 4.3 与小智协议的关系

- 音频链路完全沿用上游：`main/protocols/websocket_protocol.cc` 的握手、帧格式、`listen`/`tts` 状态机都不改。
- 业务层全部在**新增**的 `app/ctrl_channel.cc` 与后端 `ctrl.py`，与上游 JSON 分发零耦合。
- 上游同时支持 MQTT 协议（由 OTA 配置决定），本项目不用，也不依赖 `xinnan-tech/xiaozhi-esp32-server`。
- 改造边界：`protocols/`、`audio/` 只允许"加分支/改配置"，不允许重写（见 §3.2 与 PROMPT 第 3 条）。

## 5. 后端设计

### 5.1 技术栈与部署

| 项 | 选型 |
|---|---|
| 语言 | Python 3.11（本地实测 3.12.9 亦可用） |
| 框架 | FastAPI + uvicorn（1 worker） |
| 存储 | SQLite（WAL）+ 每日备份 |
| 音频 | `av`（PyAV，wheel 内置 FFmpeg/libopus/swresample，纯 pip 安装）；命令行 `ffmpeg` 仅作调试工具，不进运行时依赖 |
| 部署 | systemd 服务，Caddy 反代 TLS |
| 机器 | 现有首尔 CVM（2 vCPU / 3.6G，无 GPU，足够） |
| 延迟 | 武汉→首尔 RTT 50–80ms |

> 音频库选型实测（2026-11-18，Python 3.12.9 / Windows）：`pyogg` 最新 win 轮子是 0.6.14a1（alpha），只暴露 `OpusFile`/`OpusFileStream`，**没有 `OpusEncoder`**，无法做下行编码 → 排除。`av`（PyAV 19.0.2）`libopus` 编解码可跑通；16k/mono 下 20ms 帧实测出包 ≈56B/包（≈22.6kbps）。
> 注意：**帧长上下行不同**（[ADR-001](adr/ADR-001-audio-rate-and-resample.md)）：上行按上游固定 **60ms**，下行按 PyAV 能力固定 **20ms**；不要用同一个常数套两边。T4 用单测把"上行 16k/60ms、下行 24k/20ms"两组参数固定住，并断言与 hello 的 `audio_params` 一致。

> 无需 GPU：ASR/LLM/TTS 全部走 DeepSeek API，本地只做编解码和业务。

### 5.2 模块

```
backend/
├── app/
│   ├── main.py            # FastAPI 入口 + /health
│   ├── ws.py              # 音频通道（WS 会话、Opus 帧收发）
│   ├── ctrl.py            # 控制通道（心跳/推送/UI 快照/alarm.sync）
│   ├── pipeline.py        # 一次语音请求的编排（ASR→意图→数据→TTS）
│   ├── asr.py             # DeepSeek ASR 客户端
│   ├── tts.py             # DeepSeek TTS 客户端（流式）+ 重采样
│   ├── llm.py             # DeepSeek Chat（意图解析、快答）
│   ├── hermes.py          # 调 Hermes（子进程/HTTP），异步任务
│   ├── todos.py           # 待办 CRUD + 提醒调度
│   ├── calendar.py        # 日程（SQLite + ICS 导入）
│   ├── weather.py         # open-meteo 拉取 + 缓存（15min）
│   ├── audio_ops.py       # opus 编解码、wav 封装、重采样
│   └── db.py              # SQLite schema / migration
└── tests/
```

### 5.3 数据模型（SQLite）

```sql
CREATE TABLE todos(
  id INTEGER PRIMARY KEY, device_id TEXT, title TEXT NOT NULL,
  due_at TEXT, done INTEGER DEFAULT 0, source TEXT, created_at TEXT, done_at TEXT
);
CREATE TABLE events(          -- 日程
  id INTEGER PRIMARY KEY, device_id TEXT, title TEXT,
  start_at TEXT, end_at TEXT, all_day INTEGER DEFAULT 0, rrule TEXT
);
CREATE TABLE alarms(
  id INTEGER PRIMARY KEY, device_id TEXT, at TEXT, label TEXT, repeat TEXT, enabled INTEGER
);
-- alarms 以云端为真源；设备 NVS 存全量镜像，用于断网/深睡时本地响铃（ADR-004）
CREATE TABLE devices(          -- 设备状态 + alarm.sync 版本
  id TEXT PRIMARY KEY, alarm_version INTEGER NOT NULL DEFAULT 2, last_seen_at TEXT
);
-- alarm_version 按设备单调递增：每次 alarms 变更在同一事务里 UPDATE devices SET alarm_version=alarm_version+1
-- 设备以「收到 version ≠ 本地 ver」为写入条件；迁移初值 2（T3 期常量 1 的兼容，见 ADR-004 §4.1）
CREATE TABLE weather_cache(key TEXT PRIMARY KEY, payload TEXT, fetched_at TEXT);
CREATE TABLE tasks(           -- 异步 Hermes 任务
  id TEXT PRIMARY KEY, device_id TEXT, prompt TEXT, status TEXT,
  result TEXT, created_at TEXT, finished_at TEXT
);
```

### 5.4 DeepSeek 接入（已核实，2026-11）

| 能力 | 接口 | 关键参数 | 计费 |
|---|---|---|---|
| ASR | `POST https://api.deepseek.com/v1/tools/asr`（multipart，`file`） | 音频必须是 **16-bit PCM WAV 或 Ogg Opus**（采样率支持 8k/16k/22.05k/24k/32k/44.1k/48k）；≤8MiB；≤120s；**整段非流式** | ¥0.78/小时音频（限时 5 折 0.39） |
| TTS | `POST https://api.deepseek.com/v1/tools/tts`（流式）或 `wss://api.deepseek.com/v1/tools/tts` | `voice_id`: `stella`(女)/`tide`(男)；`format`: `wav`/`pcm`（**24kHz/16bit/mono**） | ¥3/万字（限时 5 折 1.5） |
| LLM | `POST /chat/completions` | 用 function calling 输出结构化意图 | 按 token |

要点：
- ASR 非流式 → 必须等录音结束再上传；PTT 模式天然契合
- 上行裸 Opus 包在服务端解码成 PCM 后封 16bit WAV（16k/mono）再上传，**不必封 Ogg**
- TTS 的 `pcm` 就是 24kHz → **直接按 24k 编 Opus**（下行 24k），不做降采样；设备解码后无需重采样（[ADR-001](adr/ADR-001-audio-rate-and-resample.md)）
- 固定台词（"早上好""记下了"）预生成音频缓存，省 60% 调用

### 5.5 意图解析（function calling schema）

```json
{
  "name": "parse_intent",
  "parameters": {
    "type": "object",
    "properties": {
      "intent": {"enum": ["todo_add","todo_done","todo_list","alarm_set",
                           "query_weather","query_schedule","chitchat","hermes_task","control"]},
      "title": {"type": "string"},
      "when": {"type": "string", "description": "ISO8601 本地时间，无法确定则 null"},
      "repeat": {"enum": ["none","daily","weekly","weekday"]},
      "target": {"type": "string", "description": "control 时的目标：brightness/volume/page"},
      "value": {"type": "string"},
      "reply": {"type": "string", "description": "给用户的口头确认语，20 字内"}
    },
    "required": ["intent"]
  }
}
```

- `when` 解析交给 LLM，但**必须二次校验**：解析出的时间早于当前时间 → 视为明天的同一时间；超过 1 年 → 报错让用户重说
- 所有写入操作先返回 `ui.confirm`，等设备 5 秒无撤销才真正落库（或先落库 + 可撤销删除，二选一，推荐后者更简单）

### 5.6 Hermes 桥接

```python
# 复杂任务：不阻塞 WS 循环
async def run_hermes(prompt, device_id):
    proc = await asyncio.create_subprocess_exec(
        "hermes", "chat", "-q", prompt,
        stdout=PIPE, stderr=PIPE,
        cwd="/home/saltyjelly"   # 部署机（Linux）上的 Hermes 工作目录，与本地 Windows 工程无关
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
    return out.decode()
```

- 触发条件：`intent == hermes_task`（如"帮我查明天课程表并总结""看看今天有什么新闻"）
- 执行时先 TTS 播报"我去查一下"（控制通道同时 `toast`）；完成后 TTS 播报 ≤3 句摘要，并回 `ack` 标记任务完成
- 每个任务单独会话（`hermes chat -q` 默认新会话），不改动 QQ 主会话
- 失败/超时：`toast` + "这个我搞不定，回头让主人在 QQ 里问我"

### 5.7 天气与日程

- 天气：`open-meteo`（免 key），坐标默认华科 30.5186,114.4110，缓存 15 分钟；失败回退上次缓存并标记 stale
- 日程：第一版手动录入 + ICS 订阅（学校课表导出）解析，每小时同步
- 时区固定 `Asia/Shanghai`

## 6. 延迟预算（目标 P95）

| 环节 | 目标 | 说明 |
|---|---|---|
| 松手 → 上传完成 | 0.3s | Opus ≈20–26kbps（VBR），8s 语音 ≈20–26KB |
| ASR | 1.2s | DeepSeek 整段识别 |
| 意图 LLM 首 token | 0.7s | JSON 输出，短 |
| TTS 首包 | 0.4s | 流式 |
| 网络（武汉↔首尔） | 0.15s | RTT 50–80ms × 2 |
| **合计（首字出声）** | **≤ 2.5s** | |
| Hermes 复杂任务 | 5–60s | 异步，屏上进度 |

## 7. 资源预算

### 7.1 Flash 分区（16MB）

按实际构建使用的 `partitions/v2/16m.csv`（2026-11-18 核实）：

| 分区 | 偏移 | 大小 | 说明 |
|---|---|---|---|
| nvs | 0x9000 | 0x4000（16K） | WiFi / token / `ptt/source` |
| otadata | 0xD000 | 0x2000（8K） | OTA 状态 |
| phy_init | 0xF000 | 0x1000（4K） | RF 校准 |
| ota_0 | 0x20000 | 0x3F0000（4032K） | 当前固件 |
| ota_1 | 0x410000 | 0x3F0000（4032K） | OTA 备份 |
| assets | 0x800000 | 0x800000（8M） | SPIFFS：xiaozhi assets + 我们的字库/表情/提示音 |

- **app 余量是硬约束**：`xiaozhi.bin` 现状 **2.82MB**，上限 4032K ≈ 3.94MB，余量约 **1.1MB**。五页 UI + 维护页 + 音乐/主题功能必须落在 3.9MB 以内。
- **素材已外置到 SD（ADR-006）**：字库/表情/提示音放 `/pet`、`/font`、`/sfx`；`assets` 8M 只留 xiaozhi 自带素材 + `idle` 兜底。FAT32 + 32KB 簇，启动挂载、熄屏卸载。
- **字库与表情不要链进 app**：除 `idle` 兜底外全部走 SD；app 里只留代码和兜底资源。
- **本表与 `partitions/v1/16m.csv`（ota 各 6M + model 960K）不同**，以 v2 为准，不要混用、不要按旧文档的 4M/storage 7.9M 算。
- 改分区表会移动 app 偏移，OTA 与已刷设备必须整片重刷；没有强需求不改表。
- 版本升级若让 bin 逼近 3.9MB，优先把素材挪到 SD，而不是扩 ota 分区。

### 7.2 PSRAM（8MB）

| 用途 | 预算 |
|---|---|
| LVGL 双缓冲 | 0.9MB |
| 表情热缓存（idle/listen/speak + 1 个冷状态缓冲） | 2.0MB |
| 音频环形缓冲（录+放） | 0.4MB |
| 协议/JSON/图片解码 | 0.6MB |
| 余量（WiFi、堆碎片） | 4.1MB |

### 7.3 字库方案（最容易被低估的部分）

> **v1.6 变更（2026-11-19）**：字号收敛为 5 档（见 `02-ui-spec.md` §2.2），字库按新档位生成。
> 中文 3 档（44 / 30 / 22），数字 2 档（120 / 96）。
>
> **v1.7 变更（2026-11-19，实测后）**：中文字库**移出 app**，作为 LVGL bin 打进 `assets` 分区
> （`main/assets/extra/*.bin`，运行时 mmap + `lv_binfont_create_from_buffer` 加载）。
> 原因：GB2312 一级 3755 字编进固件时 app 占 ota **91.2%**，移出后降到 **73.1%**。
> 数字两档仍在固件里（体积小）。实现细节见 `docs-impl/fork-patches.md` 补丁 3/4。

- 中文 3 档：44px（2bpp，仅界面固定词）/ 30px（1bpp，GB2312 一级）/ 22px（1bpp，GB2312 一级）
- 数字 2 档：120px / 96px（4bpp，编进固件）
- 字符集：GB2312 一级字（3871，含标点）+ ASCII
- **实测体积**（2026-11-19）：assets 里三档中文 bin 共 **655KB**（44→60KB、30→377KB、22→219KB）；
  数字两档编进固件约 85KB
- **落盘策略**：中文进 `assets` 分区（mmap + `lv_binfont_create_from_buffer`），数字进 app；
  这样 app 占 ota 从 91.2% 降到 **73.1%**
- 生成：`lv_font_conv --bpp 4 --size 28 --range ... --format bin`
- **存放**：字体/表情 bin 放 SD 的 `/font`、`/pet`（[ADR-006](adr/ADR-006-sd-asset-storage.md)）；`assets` 只留 `idle` 与最小兜底字库；**不要用 C 数组 link 进 app**（§7.1 的 app 只剩约 1.1MB 余量）

## 8. 可行性判断与风险（不要跳过）

| 项 | 判断 | 依据 / 应对 |
|---|---|---|
| 板上跑 Hermes | ❌ 不可行 | 无 Python 运行时，8MB PSRAM |
| 语音链路 2–3s 出声 | ✅ 可行 | ASR/TTS 均云端，链路已算 |
| 480×480 + LVGL 30fps | ✅ 可行 | QSPI 带宽足够；双缓冲在 PSRAM |
| 中文 UI | ✅ 可行但要时间 | 字库裁剪 1–2 天，别低估 |
| 8 状态表情 | ✅ 可行 | 需离线转 LVGL bin，运行时零解码 |
| 自定义唤醒词 | ⚠️ 不确定 | 取决于训练数据质量，故列为 P1，产品不依赖 |
| AEC 大音量自激 | ⚠️ 可能 | 限幅 80%，必要时半双工 |
| WiFi 待机一晚 | ✅ 可行 | 5–12mA，一晚 5–11%，实测校准 |
| 云端单点 | ⚠️ 存在 | 设备本地时钟/待办缓存兜底 |
| 小智固件 UI 改造 | ⚠️ 中等风险 | 若 Brookesia 耦合过深，保留 audio/protocol 自建 app 循环 |
| 公网 TLS | ⚠️ 需配置 | 有域名 → Let's Encrypt；无域名 → 自签 + 证书指纹固定 |
| **OTA 分区余量** | ⚠️ 可控 | app 上限 4032K（≈3.94MB），现状 2.82MB，余 ~1.1MB；素材已外置 SD，不再吃 app。仍要求每版记录 bin 大小，>3.7MB 预警 |
| **设备 AEC 依赖 Kconfig 补丁** | ⚠️ 上游遗漏 | `USE_DEVICE_AEC` 白名单没有本板，符号被静默丢弃。fork patch #2 + 构建断言（[ADR-005](adr/ADR-005-device-aec.md)） |
| 双 TLS 内存不足 | 控制通道建不起来 | H4 实测（对话中内部 RAM ≥60KB）；不足则退回单通道常连，改动限于上游三处（ADR-002 备选） |
| 屏无独立电源轨 | "熄屏"不是物理断电，夜间可能有微光 | CO5300 停显 + 亮度寄存器 0；暗室实测（H5） |
| 上游 PowerSaveTimer 自动关机 | 夜间设备自己关机，F-12 直接失败 | 禁用关机分支，由 `power/` 接管（ADR-004） |

## 9. 任务拆解（可直接分配给多个 agent）

| ID | 任务 | 依赖 | 交付物 | 验收 |
|---|---|---|---|---|
| **T0** | **备份出厂固件（刷机前置门禁）** | — | `backups/factory-<MAC>.bin`（16MB 整片 dump）+ SHA-256；另存官方 FactoryOnly 镜像 | `read_flash 0x0 0x1000000` 得 16MB、校验一致；记录写入 `firmware/README.md` |
| T1 | 固件工程初始化 + 分区表 + board bring-up | T0 | 能点屏、读触摸、串口打印 | 屏亮、触摸坐标正确；`sdkconfig` 断言 `USE_DEVICE_AEC=y`；记录 `xiaozhi.bin` 大小；SD（FAT32）挂载成功 |
| T2 | 音频闭环（录→Opus→上传→下行→播放） | T1 | `audio_loop` demo | 无爆音；20ms 下行连续 30s 无欠载；AEC 开/关回声可辨（ADR-005） |
| T3 | 后端 WS 服务 + 会话/心跳 | — | `/ws` 可连 | 设备掉线 30s 内重连 |
| T4 | DeepSeek ASR/TTS 客户端 | T3 | `asr.py` / `tts.py` + 单测 | 3 秒中文识别正确；TTS 可播 |
| T5 | 意图解析 + 待办/闹钟 CRUD | T4 | `llm.py` / `todos.py` | 20 条语句解析 ≥17 正确；闹钟增删后 `alarm.sync.version` 单调 +1，设备 NVS 与云端一致 |
| T6 | UI 五页 + 手势 | T1 | `ui/` | 与设计稿误差 ≤2px，滑动 ≥95% |
| T7 | 表情动画接入（SD 素材 + PSRAM 热缓存） | T6 | `ui/pet.c`、`storage/assets.c` | 热状态 <100ms、冷状态首次 <400ms；SD 顺序读 ≥2MB/s；无白屏 |
| T8 | 按键状态机 + PTT（Key3 主键，按下预热通道） | T2,T6 | `app/keys.c`（`PttController`） | Key3 长按 300ms 判定 ≥98%；短按不闪聆听界面 |
| T9 | 天气/日程数据下发 | T3 | `weather.py` / `calendar.py` | 断网显示缓存 + 角标 |
| T10 | 电源策略（熄屏/light sleep/低电） | T1 | `power/` | 熄屏一晚掉电 ≤12% |
| T11 | 配网 + OTA | T1,T3 | 配网页 / OTA 流程 | 配网 ≤3min；升级可回滚 |
| T12 | Hermes 桥接 | T5 | `hermes.py` | 复杂问题 60s 内有摘要 |
| T13 | 稳定性测试 | 全部 | 测试报告 | 72h 无泄漏，重启自恢复 |
| T14 | 维护菜单自检页（触摸/显示/按键/传感器/SD/音频） | T1 | `ui/maintenance/` | 7 项全部可用、不依赖网络；兼作 H1–H8 验收工具 |
| T15 | UI 主题（3 内置 + SD 自定义 + 设置浮层） | T6 | `ui/theme.c`、`ui/settings.c` | 切换 <300ms、5 页无残留旧色、重启保持（ADR-007） |
| T16 | 音乐播放器（第 5 页，Ogg Opus/SD） | T2,T6,T14 | `ui/music/`、`app/music.c` | 播放/暂停/切歌；PTT 与闹钟抢占正确；拔卡不崩（ADR-008） |

**并行建议**：T0 是唯一硬门禁，必须先做；T3/T4/T5/T9 可在没有硬件时先做（用 Python 模拟客户端）；T1/T6/T7/T14 需要板子；T14 与 T1 同批做，因为 H1–H8 的验收就靠它；T10/T11 放后期。

## 10. 测试方法（必须能复现）

1. **音频回路**：设备录音 → 原样回放，听是否有爆音/断续；用 440Hz 正弦测试 I2S 链路；AEC 开/关各测一次（播 TTS 同时录音，回声应明显降低、无自激）
2. **ASR 准确率**：20 条固定中文语句（含人名、时间表达），安静环境 1m，人工核对
3. **延迟**：串口打时间戳（松手 t0、首包 t1、首字出声 t2），取 20 次 P95
4. **功耗**：AXP2101 电量计记录，熄屏 9 小时前后差值
5. **稳定性**：`esp_get_free_heap_size()` 每 10 分钟上报，72 小时曲线
6. **烧屏**：连续 8 小时静态界面，检查残影（人工）

## 11. 里程碑

| 周 | 目标 |
|---|---|
| W1 | T1 + T2（硬件与音频闭环） |
| W2 | T3 + T4 + T5（后端最小闭环） |
| W3 | T6 + T7（UI 与表情） |
| W4 | T8 + T9（交互与数据） |
| W5 | T10 + T11（电源与 OTA） |
| W6 | T12 + T13（Hermes 与稳定性） |
