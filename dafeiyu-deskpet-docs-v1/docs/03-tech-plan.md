# 大肥鱼桌宠 · 技术方案 v1.17

> 目标板：Waveshare ESP32-S3-Touch-AMOLED-2.16
> 配套：`01-product-design.md`（需求）、`02-ui-spec.md`（界面）、[`docs/adr/`](adr/README.md)（P0 决策与源码核对事实）
> 状态：方案定稿，可直接拆任务实现
> 最后更新：2026-11-27
> v1.17（2026-11-27）：F-13/T9按ADR-023补SD双槽冷启动显示缓存。现有SD初始化读、控制所有者闲时写、LVGL秒计时器按类恢复；每槽2,986 B、两4KiB缓冲、无新任务/上游/分区。实时优先、空快照清除、缓存不确认触摸写入；未授时不恢复旧时钟。见HANDOFF §7.23。
> v1.16（2026-11-26）：T15按ADR-007实现有界主题与按需设置，T9补真实天气详情/连接/电量、移除待办样例；T5/T9按新ADR-022补单项触摸在途/快照确认/3秒及断线回退。无新任务/协议字段/上游/分区，KEY按负责人选择保持现状；计划仍有功能缺口，见[逐项核对](../../docs-impl/plan-audit-2026-11-26.md)和[运维手册](../../docs-impl/operations-manual.md)。
> v1.15（2026-11-26）：T13补Windows后端只读资源观测工具，默认每10分钟/72小时，PID+创建时间分段、失败/漏槽保留、5000样本/8MiB硬限；20项新回归、全后端361例通过。一分钟实际基线已采，72小时后台观测进行中；ESP heap/stack与整机长稳仍未验，见HANDOFF §7.21。
> v1.14（2026-11-26）：T13先修后端SQLite连接收尾：初始化与旧待办路径先提交/回滚再显式close，PRAGMA失败也回收；15项真实临时SQLite回归、全后端341例通过，无设备资源增量。72小时稳定性与线上资源曲线仍待测，见HANDOFF §7.20。
> v1.13（2026-11-26）：T11补BOOT亮屏空闲长按3秒配网，首按/忙碌保护，主循环复核；公共请求原子防重、任务申请失败不重置协议，原临时4KiB栈保持（ADR-021）。
> v1.12（2026-11-26）：T11第一阶段按ADR-020复用现有配网页，保存引导URL作为单一后端地址，控制按同源HTTP(S)派生WS(S)，保存后重启；严格校验/精确旧缺省迁移，无新增任务HTTP服务。完整OTA/Token/维护菜单仍后续；手机配网及TLS待验。
> 验收状态更新（2026-11-26）：F-21/T5的`925e68b`获负责人准点响铃/首按停止基础真机确认，断网和资源仍待专项；T11地址最小方案已获批准，实施与验证见HANDOFF §7.18。
> v1.11（2026-11-22）：修正T5/T10设备时间基准集成：上游OTA已将UTC+480分钟写入系统时钟，自建`device_clock.h`区分本地墙钟与真实UTC；夜间不重复偏移、闹钟统一UTC调度/回执。无新任务、缓存、上游改动或协议/NVS格式变化，见ADR-018/019与HANDOFF §7.16。
> v1.10（2026-11-22）：F-21/T5完成闹钟软件闭环，严格20项事务/版本、alarm.v1/NVS/ACK、本地固定小任务和音频焦点；真实出声/断网/heap专项待验机（ADR-019）。
> v1.9（2026-11-22）：§3.7/T10分阶段交付夜间显示策略，复用现有LVGL计时器/输入，不新增任务或缓存，禁用旧闲置关机；light sleep/低电/闹钟未实施（ADR-018）。
> v1.1：§3.4 音频参数、§3.6 按键、§3.7 电源、§4 通信协议（整节重写）、§5.2/5.3/5.4/5.6、§6 上行预算、§8 风险、§9 T8。
> v1.2（同日）：§3.6 按键改 Key3 主键 / BOOT 兜底、§3.8 维护菜单入口、§9 新增 **T0 备份出厂固件** 与 **T14 维护菜单自检页**。
> v1.3（同日）：§3.4 下行帧长 20ms + 设备 AEC 补丁、§7.1 分区表改实测值、§8 新增 OTA 余量与 AEC 风险、§9 T1/T2 验收补断言。
> v1.4（同日）：§5.3 新增 `devices.alarm_version`、§4.2 补 `alarm.sync` 版本语义、§9 T5 验收补版本断言。
> v1.5（2026-11-19）：素材改为 **SD 主存储 + PSRAM 热缓存**（ADR-006）：§3.2 加 `storage/`、§7.1/§7.2/§7.3 调整、§8 OTA 余量降级、§9 T1/T7/T14 补 SD 验收。
> v1.6（2026-11-19）：新增 UI 主题与音乐播放器（ADR-007/008）：§3.2 加 `ui/theme`、`music/`，§9 新增 T15/T16（P1，不阻塞 P0）。
> v1.7（2026-11-21）：§4.2 补充待办 24 条显示窗口与完整计数（ADR-009），后端保留全部数据。
> v1.8（2026-11-22）：§4.2/§5.3/§5.5/§5.6/T5 补完整待办工具、删除确认/语音撤销、有界编排与现有板级 MCP 回执（ADR-017）；区分实际能力与未实现规划，流式 TTS 已由负责人暂缓。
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
│  [Net] WebSocket 客户端 + 心跳 + 重连             │        │    └─ 问答/复杂推理 → Flash + 上下文   │
│  [Power] AXP2101 电量/充电 + light sleep          │        │                                    │
│  [Input] 触摸手势 + 3 按键                       │        │  [systemd] 常驻 + 日志 + 健康检查     │
└─────────────────────────────────────────────────┘        └────────────────────────────────────┘
```

设备与云端职责边界：**后端为业务真源**；设备按ADR-023在SD保存有限显示副本（允许跨日并明确标旧），按ADR-019在NVS保存闹钟镜像。设备不在离线时修改待办或清理业务数据，音频播放仍由设备完成。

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
| `alarm_owner`（ADR-019实际新增） | 2 | 固定4KiB | ≤20项NVS镜像/到点调度，20ms非阻塞逐包响铃，单项播放/有界回执 |

队列/同步：所有跨任务通信走 `QueueHandle_t`，禁止在 UI 任务里做网络或解码。

表中其他行含早期设计目标，不能据此认定`power_task`已创建；当前夜间显示复用LVGL计时器。闹钟所有者ESP ELF状态7024 B，已含静态栈/任务控制块/2264 B镜像；暂存JSON、NVS/音频库动态峰值与真实栈水位另测，不把8KiB目标当实测heap增量。具体所有权见`alarm_controller.cc`/ADR-019。

闹钟状态必须明确从内部字节可访问RAM分配（`MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT`），不能用普通new保证TCB位置。首次闹钟版已真机复现TCB落PSRAM导致的创建任务断言；修复保持7024 B/4KiB栈，内存不足安全停用闹钟。证据、回归与复刷边界见[启动排查](../../docs-impl/alarm-reboot-2026-11-22.md)。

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
- T15当前软件实现：`ui/theme_palette.h`固定11项（3内置/8SD）与共享颜色样式，`settings_panel.h`按需创建/复用设置，不重建四页；`ui/theme`显式NVS提交。≤4KiB单主题/最多64目录项/一次加载，损坏补默认。具体资源与边界见[主题设置](../../docs-impl/themes-settings.md)/HANDOFF §7.22。
- T9天气详情与首页读取同一既有快照、缺值清--、日期/更新时间真实；现有秒计时器检查控制连接、10秒读取Board电量。T5/T9 `todo_delivery.h`28 B＋`ctrl_ui_order.h`24 B合计52 B（断言≤64），复用250ms计时器；原异步拷贝增加12 B代次/序号/长度头，丢弃旧代次/同类旧快照。单项在途/服务端状态确认/3秒回退见ADR-022，不新增协议ACK或离线写队列。

F-13/T9持久显示缓存：`app/offline_cache.h`明确编码版本、长度、设备/完整引导URL、序号和CRC32，固定两个SD槽。恢复只在未有该类实时数据时生效；离线不执行每日04:00清理。10秒静置合并后等待现有控制任务可用，失败≥60秒重试，文件I/O不持UI锁；网络阻塞与FAT慢卡可能延后落盘。资源/边界详见ADR-023及HANDOFF §7.23。

### 3.6 按键与触摸

| 输入 | 处理 |
|---|---|
| Key3 (GPIO18) | 板级新增 `Button key3_(GPIO_NUM_18)`；`OnPressDown` 记 t0 并**预热音频通道**；按住 ≥300ms → `StartListening()`（manual）；`OnPressUp`：<300ms = 单击（覆盖层操作/下一页）、≥300ms = PTT 发送；双击 = 回主界面 |
| BOOT (GPIO0) | ADR-011/021：单击停止/取消，启动短按配网保留；亮屏空闲长按≥3秒直接配网，夜间/停铃首按整次消费、按下及主循环复核忙碌。双击AEC保留；完整维护菜单/兜底仍待实现 |
| PTT 兜底 | NVS `ptt/source`：默认 `key3`；改 `boot` 后 BOOT 按住 300ms = PTT，Key3 若可用也同时注册到同一个 `PttController` |
| PWR | 读 AXP2101 PWRON 中断（短按 = 熄屏/亮屏）；长按**4–6s**（源码注释 4s、实机笔记 6s，**待实测**）由 PMU 硬件关机，固件不介入 |
| 触摸 | **CST9220**（上游驱动名为 `esp_lcd_touch_cst9217`，芯片 ID 报 `0x9220`），I2C 400kHz 采样 → 手势仲裁（阈值见 UI 文档），配置为 `mirror_x=1, mirror_y=1` |

> **按键结论（v1.2 修订）**：上游 xiaozhi 只初始化了 BOOT，没有任何 GPIO18 代码；但**厂商官方板载资源写明"GPIO 18 按键，支持自定义功能"**，实机笔记也确认三颗键。因此 PTT 绑 Key3 长按，按下瞬间预热通道；`ptt/source=boot` 可一键切到 BOOT 兜底（维护菜单可改）。详见 [ADR-003](adr/ADR-003-ptt-key.md)。

> **当前交付范围（2026-11-21，ADR-011）**：KEY 300ms 手动录音，建连前后取消检查，实际录音 60 秒上限；关闭唤醒词、保留 AEC，不加任务或音频缓存。表中的预热/短按/维护/兜底仍是后续项，不能当成当前实现；以 [ADR-011](adr/ADR-011-manual-ptt-policy.md) 和 HANDOFF 的测试记录验收。

### 3.7 电源管理

**设备时间基准（T5/T10共同约束）**：当前后端OTA发送UTC Unix毫秒与`timezone_offset=480`，上游`ota.cc`加偏移后才调用`settimeofday`，设备`time(nullptr)`已经表示上海墙钟。自建`app/device_clock.h`在入口明确转换：夜间用系统值的日内分钟，闹钟用系统值减28800秒得到真实UTC，ISO解析/NVS计划epoch/结果回执始终保持UTC。未授时不得调度；主界面现有时钟行为保持。后续若变更上游授时，必须同时迁移该适配与真实OTA口径回归，不能只改其中一端。

**当前T10第一阶段（ADR-018）**：`app/night_display.h`持有纯时间策略/输入原子标记/亮度屏蔽；UI现有250ms回调读取上海时间、应用/PTT/音频忙碌状态，由LVGL线程调用板级适配器完成CO5300停显和亮度0。暂停显示refresh、自建UI秒刷新及FishView动画，保留输入与网络；无新增任务/定时器/全屏缓存。首个KEY/BOOT/整次触摸仅唤醒，持续输入或忙碌保持可见、空闲30秒回黑；07:00不自动亮屏，时间无效保持可见。逻辑/NVS亮度保持用户值，恢复最新值。移除本板PowerSaveTimer及其PMU关机回调；物理PWR保留。切换失败保留已确认状态、最多1次/秒重试。本地闹钟另按ADR-019接通；下方PM配置/低电表仍为后续目标，当前没有启用light sleep，不能据此宣称续航达标。验收见[夜间显示手册](../../docs-impl/night-display.md)。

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

**当前第一阶段（ADR-020）**：沿用上游SoftAP `Xiaozhi-XXXX`，首次无SSID、WiFi连接超时或starting状态BOOT短按可进入。手机按设备提示访问配置页，配置2.4G WiFi；高级设置保存完整`http(s)://host[:port]/xiaozhi/ota/`，保存后重启生效。页面与托管WiFi组件不改，不新增HTTP任务。

**当前入口补齐（ADR-021）**：亮屏空闲BOOT长按≥3秒直接请求原配网，黑屏/停铃首按整次只唤醒/停止。自建3布尔策略捕获按下时资格，回调只Schedule，在主循环再次检查idle、无PTT/AI等待/本地铃声且音频排空。公共WifiBoard增加原子在途位、bool受理结果；原4096 B栈延迟任务创建成功后才ResetProtocol，失败可重试，重复请求不建第二任务。bool不代表AP就绪。净增状态字段3 B，对齐/系统峰值另测，不增加常驻任务、定时器、NVS键。手机操作先“高级选项”保存引导地址，再“Wi-Fi配置”连接（会跳完成页）。验收见HANDOFF §7.19。

- 自建`backend_url.h`复用现有WiFi/HTTP解析器：ASCII≤255 B、固定末尾斜杠路径、合法主机与1–65535端口；拒绝userinfo/query/fragment/空白及其他路径。空配置使用编译缺省，仅已知旧官方完整URL迁移；有效自定义地址不覆盖。
- `backend_config::Ensure`仅在启动时加载；诊断返回真实选用值，控制从同一origin派生WS/WSS和固定控制路径，音频仍采用该引导服务返回的配置。保存后未重启仍采用旧启动缓存；无效保存值保留并明确报错，控制不分配socket或回退旧IP。
- 两份有界地址缓存，无新任务/队列/音频缓存；新增常驻地址目标≤1KiB/app增量≤16KiB，实际构建/ELF见HANDOFF §7.18。回归直接执行配置、现有URL解析库与控制所有者，测试需已导出ESP-IDF和本机GCC；手机首次配网、实际TLS、真实heap/stack另验。
- 当前未交付Token输入、正常运行维护菜单、定制配网页；后端鉴权行为保持，自建控制客户端未携Bearer，不宣称完整认证部署已支持。操作见[说明](../../docs-impl/network-config.md)。

**后续完整OTA目标（未实现）**：BOOT长按维护菜单、定制`Dafeiyu-XXXX`页面/Token，以及固件版本接口、下载到备用ota分区、校验/回滚和升级进度另行设计确认。旧稿中的`/api/v1/firmware/latest`是规划接口，不可当作当前服务；不改现有分区。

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

`ui.todo{date,items[],total?,open_count?}`：`items` 按截止时间取前 **24 条**，每次完整替换设备显示窗口；`total/open_count` 分别为该设备后端全部条数/全部未完成数，条目与计数来自同一 SQLite 读事务。设备复用已有 8 屏 × 3 行，超限时显示已显示条数/总数，后端不因超限删除数据。旧消息缺计数时回退到收到的数据；需更新并重启后端才能消除旧的 6 条截断，见 [ADR-009](adr/ADR-009-bounded-todo-display.md)。

`alarm.sync` 的 `version` **按设备单调递增**，与 alarms 变更在同一事务内 +1；设备以「收到的 version ≠ 本地 ver」为写入条件（[ADR-004](adr/ADR-004-alarm-and-power-ownership.md) §4.1）。其余业务消息**只走控制通道**；音频通道里出现的 `ui.*` 一律视为错误。

**F-21当前实现（ADR-019）**：固件就绪后公布`alarm.v1`，旧`alarm`不代表可响。每设备含停用最多20项，紧凑JSON≤4096 B；单次at为完整带秒/+08:00日期、重复为HH:MM，ID/version限定1..2147483647。快照一次读事务，实际变更与版本同事务，无变化不涨版本。设备严格验证后原子保存带校验NVS镜像/20项发生记录，再回`ack{id:"alarm.sync",version,ok,clock_valid,volume}`；同版本同内容不重复写，不同版本可覆盖（包括恢复数据库）。坏数据不清空旧镜像。后端每设备一项/全局16项等待，绑定当前连接与版本，总超时5秒；保存与设备确认分开描述。`alarm.result`携ID/计划epoch/真实状态，当前连接校验后幂等记最近结果。旧库坏快照拒发，不中断其他UI。完整契约见[ADR-019](adr/ADR-019-local-alarm-loop.md)。

**既有 MCP（ADR-017）**：音频连接沿用上游 `type:mcp,payload:{jsonrpc:"2.0",id,method,params}` 与同 ID 的 result/error；不新增设备协议。首次控制才 initialize→tools/list（最多 4 页），只允许 self.get_device_status / self.audio_speaker.set_volume / self.screen.set_brightness。每连接一个在途请求、5 秒超时，迟到 ID 忽略；一次设备操作总期限 25 秒。接收循环分发回包，取消/断线回收 Future，无新常驻任务。相对设置先查当前数值；固件明确成功回执才确认，超时说明未确认、不重试。`ui.*` 数据推送仍仅走控制通道。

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

**T13连接资源约束（2026-11-26）**：SQLite仍按次打开，调用方必须显式关闭；写操作用`with closing(connect()) as conn, conn`先提交/回滚后关闭，不能将`Connection.__exit__`当作close。连接PRAGMA初始化失败先回收再抛出。不新增连接池或运行期计数器；用真实临时SQLite保留连接引用/禁GC验证结束存留0、峰值1，并用提交失败回归保护原事务语义。详见[连接修复记录](../../docs-impl/sqlite-lifecycle.md)；此项不代表72小时稳定性已验。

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
│   ├── tts.py             # DeepSeek TTS PCM客户端；当前整段合成后播放
│   ├── llm.py             # Flash原生工具规划 + 正式对话
│   ├── tool_contracts.py  # 真实工具schema与严格参数模型
│   ├── agent_tools.py     # 权限/有界编排/逐项真实回执
│   ├── todo_tools.py      # 待办工具/版本/确认/撤销
│   ├── device_tools.py    # 既有MCP状态/音量/亮度桥接
│   ├── conversation.py    # 有限短期历史（ADR-014，不引入 Hermes）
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
  device_id TEXT PRIMARY KEY, alarm_version INTEGER NOT NULL DEFAULT 2, board TEXT, fw TEXT, last_seen TEXT
);
-- alarm_version 按设备单调递增：每次 alarms 变更在同一事务里 UPDATE devices SET alarm_version=alarm_version+1
-- 设备以「收到 version ≠ 本地 ver」为写入条件；迁移初值 2（T3 期常量 1 的兼容，见 ADR-004 §4.1）
CREATE TABLE weather_cache(key TEXT PRIMARY KEY, payload TEXT, fetched_at TEXT);
CREATE TABLE alarm_undo( -- ADR-019，每设备最近一次，最多16设备/每份≤20行
  device_id TEXT PRIMARY KEY, operation_id TEXT, expires_at REAL, version INTEGER, payload TEXT
);
CREATE TABLE alarm_results( -- 每个当前闹钟最近一次发生结果，非无限历史
  device_id TEXT, alarm_id INTEGER, scheduled_at INTEGER, status TEXT,
  PRIMARY KEY(device_id,alarm_id)
);
CREATE TABLE voice_action_domains(device_id TEXT PRIMARY KEY, domain TEXT, changed_at REAL);
CREATE TABLE tasks(           -- 历史预留表，ADR-014 当前不使用
  id TEXT PRIMARY KEY, device_id TEXT, prompt TEXT, status TEXT,
  result TEXT, created_at TEXT, finished_at TEXT
);
```

### 5.4 DeepSeek 接入（已核实，2026-11）

| 能力 | 接口 | 关键参数 | 计费 |
|---|---|---|---|
| ASR | `POST https://api.deepseek.com/v1/tools/asr`（multipart，`file`） | 音频必须是 **16-bit PCM WAV 或 Ogg Opus**（采样率支持 8k/16k/22.05k/24k/32k/44.1k/48k）；≤8MiB；≤120s；**整段非流式** | ¥0.78/小时音频（限时 5 折 0.39） |
| TTS | `POST https://api.deepseek.com/v1/tools/tts`（流式）或 `wss://api.deepseek.com/v1/tools/tts` | `voice_id`: `stella`(女)/`tide`(男)；`format`: `wav`/`pcm`（**24kHz/16bit/mono**） | ¥3/万字（限时 5 折 1.5） |
| LLM | `POST /chat/completions` | 统一 deepseek-flash；分类关闭思考、对话开启思考并携带有限历史（ADR-014） | 按 token |

要点：
- ASR 非流式 → 必须等录音结束再上传；PTT 模式天然契合
- 上行裸 Opus 包在服务端解码成 PCM 后封 16bit WAV（16k/mono）再上传，**不必封 Ogg**
- TTS 的 `pcm` 就是 24kHz → **直接按 24k 编 Opus**（下行 24k），不做降采样；设备解码后无需重采样（[ADR-001](adr/ADR-001-audio-rate-and-resample.md)）
- 固定台词（"早上好""记下了"）预生成音频缓存，省 60% 调用

### 5.5 真实工具目录与执行（ADR-017）

```json
{
  "tool_calls": [
    {"function": {"name": "todo_delete", "arguments": "{\"scope\":\"all\"}"}}
  ]
}
```

`tool_contracts.py` 是可执行参数的唯一真源：21 个工具 schema 同时用于提供给 Flash 与 Pydantic 严格验证；不再把所有任务塞进 parse_intent 枚举。禁止模型传 device_id/数据库 ID/任意 SQL/代码，身份由当前会话注入。

| 工具 | 参数/行为摘要 |
|---|---|
| alarm_add / alarm_query | 标题≤24字/72 B、最多20项；单次未来一年内ISO时刻/重复HH:MM；status/date筛选，每页3条/完整数 |
| alarm_update / alarm_delete | 唯一标题/最近播报序号/last，改名/改时/重复/启停；批量只启停或删除，批量删除先确认 |
| alarm_confirm / alarm_undo | 待办/闹钟共用当前确认/撤销业务域，60秒明确确认/5分钟单次撤销，版本变化拒绝覆盖 |
| todo_add | title≤120、due_at 可省略/null；未来一年内明确截止，不自动顺延过去时间 |
| todo_query | status=open/done/all，字面 title、due_date、overdue，page=first/next；完整计数，每页 3 条 |
| todo_update | scope=one/filtered/all，单条唯一标题/最近播报 position=1~3/last；new_title、done、due_at 不传保留/null清截止；批量只改完成态 |
| todo_delete | 相同范围/筛选；全部覆盖完整数据库；批量先报范围数量、60 秒内明确语音确认 |
| todo_confirm / todo_undo | 下一轮确认/取消，或 5 分钟内最近一次成功语音待办修改撤销；二者单独调用 |
| query_weather / query_schedule | 独立 query_date/query_scope/location，保留 ADR-016 真实查询边界 |
| device_status / device_volume / device_brightness | 既有 MCP 三工具；value 或 delta 二选一；音量0–80/亮度10–100，相对默认±10，回执确认 |
| capabilities / unsupported / clarify / chat | 真实能力说明、未接通操作拒绝、缺参数澄清、普通正式对话 |

每轮至多 4 项，先验证整组参数/读写权限，再按序调用；各次写入独立事务。业务结果用真实标题、条数、时间和回执生成，不采用模型预写成功话术。错误/待确认停止后续，已提交的前项不自动撤回。普通聊天最多第二次模型回答，没有执行/反思循环。混合计划的查询只播总数，单独查询后才建立可继续的列表页；序号不能来自未播出的结果。

SQL 事务内参数绑定、设备隔离、唯一完整标题优先/唯一字面子串兜底，重名/不存在不任选。查询页 ID/游标、最近单条指代、待删除状态仅放后端：最多 16 台设备、闲置 5 分钟清理，每台最多 3 个 ID/一份筛选/一项确认。批量删除绑定本设备版本与条数；确认已过期、数据变化、仅说“好”都不执行。撤销仅最近一次成功修改，5 分钟内有效，触摸/清理等其他写入后保守拒绝覆盖。

§5.3 数据模型增加 `todo_versions(device_id,version)`、`todo_undo_meta(device_id,operation_id,expires_at,version)`、`todo_undo_rows(device_id,id,title,due_at,done,source,created_at,done_at)`、`todo_undo_targets(device_id,id)`。三类 todos 写入触发器推进设备版本；同事务 SQL 复制受影响原行/目标 ID，新增只存新 ID，不复制整库或加载到内存。最多 16 台的最近日志，下一次成功修改覆盖，过期在新操作/撤销/每日维护清理。启动幂等增表/触发器，现有业务数据不删除，无新后台任务。

原屏幕 5 秒确认卡未闭环，不能把旧 ui.confirm/ack 分支当交付；本版为语音删除确认与撤销。变更后推现有 ui.todo/ui.prompt，离线重连快照；日志 sent=True 不等于屏幕已显示。用法与真机边界见 [工具手册](../../docs-impl/agent-tools.md)。

### 5.6 Flash 对话与短期历史（ADR-014，取代 Hermes 桥接）

- 统一 `deepseek-flash`：工具规划 `thinking=disabled`、真实函数目录、tool_choice=auto、1024 token/20 秒；普通对话 `thinking=enabled`、high、4096 token/30 秒（可在管理页关闭正式思考）。均有总时间上限，无自动重试；一轮最多两次模型请求。
- 普通知识、分析、写作、代码、复杂推理由 Flash 回答；移除 hermes_task 分流，不依赖外部代理。分类器的简短 reply 不再直接作为问答答案。
- 按设备保留最多 6 个完整轮次/合计 6000 字符，最后成功轮次后闲置 10 分钟过期；全后端最多 16 个设备，全部只用内存。每次请求使用独立快照，历史不重放为工具调用。
- 只播报最终 content，不播内部思考。通常 150–250 字，硬上限 400 字；只记录无错误且成功下发的实际回复，失败/取消不记忆，后端重启清空。
- 输入文字最多 2000 字符，过长拒绝而不是截短后执行；沿用 ADR-012 的取消/断线回收。不会改变设备 RAM、任务、分区或页面。
- 普通聊天不开放通用搜索/代码执行工具，不能谎称已联网或操作。业务查询按 ADR-016，待办与状态/音量/亮度按 ADR-017；闹钟按ADR-019受能力/权限/真实ACK约束；切页/音乐/主题/计时页面/语音改配置仍未接通。业务回执为保留逐项结果和确认说明可超过普通回答较短上限，总计仍≤400 字。

### 5.6.1 个性设置与管理页（ADR-015）

- `/manage` 原生 HTML/CSS/JS 由同一 FastAPI 服务，独立管理 Bearer 口令，无额外前端服务。首次自动口令写入数据库同目录 `manage-token.txt`，或通过 DESKPET_ADMIN_TOKEN 指定；不向浏览器返回密钥。
- 每设备 SQLite `assistant_profiles(device_id,revision,payload)`，最多 16 台；名称/人设/音色/正式回答思考/80–400 字上限/语音待办查询与修改开关。保存带 revision、事务比较，冲突 409；字段严格验证，额外字段拒绝。
- 轮次开始读取配置和历史快照，保存从下一轮生效；保存/恢复/清记忆递增版本并清历史，旧轮结束不回填。清记忆保留配置。使用现有单 worker 模式，不扩展多进程共享历史。
- 试听仅浏览器播放，≤80 字、一次一条、20 秒、流式接收最多 2 MiB WAV，无等待队列/落盘；不改变用户当前配置或设备状态。
- 路由/API/使用方法以 [管理页手册](../../docs-impl/manage-ui.md) 为准；底层 Opus/PCM 与设备协议不变。

### 5.7 天气与日程

- 天气：`open-meteo`（免 key），坐标默认华科 30.5186,114.4110，缓存 15 分钟；失败回退上次缓存并标记 stale
- 日程：当前为 ICS 文本导入并去重，未接持续订阅拉取；RRULE 不展开。语音单日查询计完整总数、最多 3 条，跨日重叠计入，结束零点排除；有重复规则时明确提示（ADR-016）。
- 时区固定 `Asia/Shanghai`
- 语音天气只支持现有武汉坐标的今天/明天，按日期匹配缓存；旧数据先说明状态/更新时间，其他城市/日期不代查。结果固定短句生成，查询只用分类模型，无第二次回答模型。
- 天气刷新入口串行并按内容/stale 去重推 `ui.weather`；04:00 清理有删除推该设备 `ui.todo/ui.prompt`，ICS 有新增推 `ui.calendar/ui.prompt`。沿用控制消息，无新任务/设备缓存；离线不排队，重连全量快照不变。

## 6. 延迟预算（目标 P95）

| 环节 | 目标 | 说明 |
|---|---|---|
| 松手 → 上传完成 | 0.3s | Opus ≈20–26kbps（VBR），8s 语音 ≈20–26KB |
| ASR | 1.2s | DeepSeek 整段识别 |
| 意图 LLM 首 token | 0.7s | JSON 输出，短 |
| TTS 首包 | 0.4s | 流式 |
| 网络（武汉↔首尔） | 0.15s | RTT 50–80ms × 2 |
| **合计（首字出声）** | **≤ 2.5s** | |
| Flash 普通/复杂问答 | 分类≤20s、回答≤30s（服务端硬上限） | 额外思考会增加首句等待；现有整段 TTS 未改流式，2.5s 不作为本版保证 |

2026-11-22 已落实本节的观测基础：后端从收到 listen stop 起记录每轮分阶段耗时、TTS 首个音频块、首个成功发送的 Opus 包和最终状态，使用 trace 关联，无额外请求或设备开销。两条公开合成样本首包分别 9.422/10.235 秒，TTS 首块后仍等完整音频 2.234/1.281 秒；不是 P95、设备出声或优化后结果。实现与复测见 [语音耗时手册](../../docs-impl/voice-latency.md)；负责人已选择保留观测、暂不改播放，[流式 TTS 方案](../../docs-impl/tts-streaming-proposal.md) 留作后续。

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

- **app余量是硬约束**：本批T15/ADR-022最终`xiaozhi.bin` **3,114,928/4,128,768 B（75.444%）**，余量 **1,013,840 B**；assets **4,004,068/8,388,608 B（47.732%）**。后续第五页/维护/音乐仍须落在现有分区，不扩分区。2084 B主题对象和52 B确认/次序状态不等于LVGL/JSON/文件库总RAM峰值，见HANDOFF §7.22。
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
| T5 | 真实工具/完整待办/板级控制/本地闹钟 | T4 | `tool_contracts/agent_tools/todo_tools/device_tools/alarm_*` | 待办与MCP见ADR-017；闹钟20/21、版本/原子NVS、ACK/取消/防重/忙碌/首触停止软件回归通过，真实出声/断网/heap栈仍待负责人验机，见ADR-019 |
| T6 | UI 五页 + 手势 | T1 | `ui/` | 与设计稿误差 ≤2px，滑动 ≥95% |
| T7 | 表情动画接入（SD 素材 + PSRAM 热缓存） | T6 | `ui/pet.c`、`storage/assets.c` | 热状态 <100ms、冷状态首次 <400ms；SD 顺序读 ≥2MB/s；无白屏 |
| T8 | 按键状态机 + PTT（Key3 主键，按下预热通道） | T2,T6 | `app/keys.c`（`PttController`） | Key3 长按 300ms 判定 ≥98%；短按不闪聆听界面 |
| T9 | 天气/日程数据下发 | T3 | `weather.py` / `calendar.py` | 断网显示缓存 + 角标 |
| T10 | 电源策略（第一阶段显示策略已软件验证，后续light sleep/低电待做） | T1 | `app/night_display.h` + 自建UI + 板级适配；后续`power/` | 本阶段暗室无光、首触只唤醒/30秒回黑、超过5分钟不自动关机；最终熄屏一晚掉电 ≤12%仍待实测 |
| T11 | 配网 + OTA（地址配置及长按入口已软件实施） | T1,T3 | 现有配网页 + `backend_config/backend_url/ctrl_client/boot_provisioning`；后续OTA | ADR-020/021回归；长按/首按/忙碌保护与手机配网≤3min、改地址/TLS待真机；Token/维护菜单/完整OTA与回滚后续 |
| T12 | Flash 对话与有限历史（ADR-014，取代 Hermes） | T5 | `llm.py` / `conversation.py` | 真实接口推理与追问通过，语音验机待负责人 |
| T13 | 稳定性测试（SQLite回收已修复，PC长稳观测已启动） | 全部 | 生命周期回归、`tools/observe_backend.py`与限量JSONL；后续真机长稳报告 | 全后端361例通过；真实一分钟PC基线和72h/600秒采样见HANDOFF §7.21，进程分段/错误不伪造0、5000点/8MiB上限。尚未跑满72h，不自动给无泄漏结论；ESP heap/stack和重启自恢复专项待验 |
| T14 | 维护菜单自检页（触摸/显示/按键/传感器/SD/音频） | T1 | `ui/maintenance/` | 7 项全部可用、不依赖网络；兼作 H1–H8 验收工具 |
| T15 | UI主题（本批软件完成、待真机） | T6 | `ui/theme_palette.h/settings_panel.h`、自建UI绑定 | 3内置＋最多8SD、NVS保留、控件复用；当前四页及浮层共享样式；KEY保留现状。切换<300ms和重启/SD兜底真机待验（ADR-007） |
| T16 | 音乐播放器（第 5 页，Ogg Opus/SD） | T2,T6,T14 | `ui/music/`、`app/music.c` | 播放/暂停/切歌；PTT 与闹钟抢占正确；拔卡不崩（ADR-008） |

**并行建议**：T0 是唯一硬门禁，必须先做；T3/T4/T5/T9 可在没有硬件时先做（用 Python 模拟客户端）；T1/T6/T7/T14 需要板子；T14 与 T1 同批做，因为 H1–H8 的验收就靠它；T10/T11 放后期。

## 10. 测试方法（必须能复现）

1. **音频回路**：设备录音 → 原样回放，听是否有爆音/断续；用 440Hz 正弦测试 I2S 链路；AEC 开/关各测一次（播 TTS 同时录音，回声应明显降低、无自激）
2. **ASR 准确率**：20 条固定中文语句（含人名、时间表达），安静环境 1m，人工核对
3. **延迟**：串口打时间戳（松手 t0、首包 t1、首字出声 t2），取 20 次 P95
4. **功耗**：AXP2101 电量计记录，熄屏 9 小时前后差值
5. **稳定性**：最终需`esp_get_free_heap_size()`每10分钟的72小时曲线，以及后端真实资源曲线。当前PC工具`tools/observe_backend.py`只读监听所属PID/创建时间、工作集/私有提交量/句柄和已有health，默认600秒/72h、有界输出、不占串口、不触发模型；PID复用分段，缺口/离线保留，summary不判无泄漏。一次一分钟基线及后台运行见[观测手册](../../docs-impl/backend-observation.md)。这不代替ESP heap/largest/stack与真实语音/断网验收；固件未增加周期上报。
6. **烧屏**：连续 8 小时静态界面，检查残影（人工）

## 11. 里程碑

| 周 | 目标 |
|---|---|
| W1 | T1 + T2（硬件与音频闭环） |
| W2 | T3 + T4 + T5（后端最小闭环） |
| W3 | T6 + T7（UI 与表情） |
| W4 | T8 + T9（交互与数据） |
| W5 | T10 + T11（电源与 OTA） |
| W6 | T12 + T13（Flash 对话与稳定性） |
