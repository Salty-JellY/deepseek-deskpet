# 大肥鱼桌宠（DaFeiYu Desk Pet）

一块 **Waveshare ESP32-S3-Touch-AMOLED-2.16**，做成桌面上的 AI 时钟：平时显示鲸鱼娘动画和时间，按住按键说一句话就能记待办、查天气日程。AI 全部在云端。

```
ESP32-S3 (LVGL UI + 音频 + 触摸 + 电源)  ⇄ WSS ⇄  FastAPI 后端 (DeepSeek ASR/Flash 对话/TTS + SQLite)
```

## 接手/上手（先看这几个）

| 文件 | 内容 |
|---|---|
| `../AGENTS.md` | agent 入口：目录分工、命令、硬规则、**踩坑记录（12 条）** |
| `../docs-impl/HANDOFF.md` | 交接文档：完成度总览、模块地图、接口契约、真机验证记录、验收清单、待办任务、排错手册 |
| `../docs-impl/backend-architecture.md` | 后端到底提供哪些功能（给非开发者看的解释） |
| `../docs-impl/fork-patches.md` | 对上游固件的全部改动（9 条，改前必看） |

> 一句话状态（2026-11-21）：**语音记账端到端已跑通**（KEY → 自建后端 → DeepSeek → 播报 → 界面刷新）；
> 勾选写回、纯月历、待办容量与控制通道新版已完成基础验机；手动 PTT 收敛与松键取消已获批实现、待真机（ADR-011 / UI v2.7）。未做：夜间电源、配网、固件 OTA、主题、音乐页；容量边界与反复断线内存专项仍待补测。

## 目录

```
C:\Users\LENOVO\Desktop\deepseek-deskpet\     # 项目根
├── dafeiyu-deskpet-docs-v1\                  # 设计文档包（PROMPT/README/docs/assets 都在这一层）
│   ├── PROMPT.md                             # 给编码 agent 的交接说明（先读这个）
│   ├── README.md                             # 本文件
│   ├── docs\
│   │   ├── adr\                              # P0 决策包（README.md 为索引 + 源码核对事实）
│   │   ├── 01-product-design.md              # 产品设计：功能清单、交互、电源、指标
│   │   ├── 02-ui-spec.md                     # UI 方案：像素级布局、色板、字号、手势、动效
│   │   └── 03-tech-plan.md                   # 技术方案：固件栈、协议、后端、预算、任务拆解
│   └── assets\
│       └── ui-mockup-v2.png                  # 七屏设计稿
├── firmware\                                 # ESP-IDF 工程（待初始化，与文档包平级）
└── backend\                                  # Python 服务（待初始化，与文档包平级）
```

> 文档路径约定：`docs/xx.md`、`assets/xx.png` 一律是**相对 `dafeiyu-deskpet-docs-v1\` 的路径**；`firmware/`、`backend/` 是**相对项目根**的路径。两套基准不要混用。

## 快速开始（给 agent）

1. 读 `PROMPT.md`（5 分钟）
2. 读 `docs/adr/README.md`（P0 决策 + `v2.5.2` 源码核对事实，10 分钟）
3. 按 `docs/03-tech-plan.md` 的 §9 任务表挑一个任务
4. 固件验收：`idf.py build` 通过；后端验收：`curl /health` 返回 200

## 开发环境

本地开发在 Windows，云端部署在 Linux（首尔 CVM）。两套环境依赖不同，不要混。

| 组件 | 要求 | 用途 | 本机状态（2026-11-18 晚复查） |
|---|---|---|---|
| 磁盘 | 剩余 ≥ 40GB | IDF 工具链 + 构建产物 | C 58.8GB / D 291.9GB ✅ |
| git | 任意较新版本 | 拉 xiaozhi-esp32 fork | 2.49.0 ✅ |
| Python | 3.11+ | 后端服务 | 3.12.9 ✅（`backend\.venv` 已建；IDF 另有自带 3.11.15） |
| **ESP-IDF** | **≥ v6.0.1**（xiaozhi v2.5.2 硬性要求，推荐 release/v6.1 分支） | 固件编译烧写 | ✅ **v6.1.1**，`idf.py` 已在 PATH |
| xiaozhi-esp32 源码 | v2.5.2 | 固件 fork 基座 | ✅ 已导入 `firmware/`（源码树 9.1MB，git 基线 + `upstream` remote） |
| 首次固件编译 | `scripts/build.py` | 验证工具链 | ✅ 2026-11-18 通过：`xiaozhi.bin` 2.82MB / `merged-binary.bin` 10.85MB |
| 板子连通 | USB 数据线 | 烧写 + 看日志 | ✅ **COM3**：ESP32-S3 rev v0.2 / 8MB PSRAM / MAC `44:bd:8d:79:b2:08`，走**原生 USB-Serial/JTAG**（不需要 CH343 驱动） |
| python-av (PyAV) | 19.0.2 | Opus 编解码 + 重采样 | ✅ 已装进 `backend\.venv`（av 19.0.2 + numpy 2.5.5），裸包编解码已实测通过 |
| ffmpeg / ffprobe | 6.1.1 | 仅调试用 | ✅ `tools\ffmpeg\bin`（各 79MB），已在 PATH |
| DeepSeek API Key | ASR/TTS/LLM 三接口 | 后端联调 | ⬜ 待提供 |

**ESP-IDF 环境细节（实测）**

| 项 | 值 |
|---|---|
| 安装方式 | EIM（ESP-IDF Installation Manager），多版本并存 |
| IDF 根 | `C:\esp\v6.1.1\esp-idf`（git tag `v6.1.1`） |
| 工具链根 | `C:\Espressif\tools` |
| 激活脚本 | `C:\Espressif\tools\Microsoft.v6.1.1.PowerShell_profile.ps1`（交互式 shell 里需要时再 dot-source） |
| idf.py | ✅ **已在 PATH**：`C:\Espressif\tools\idf-launcher\idf.py.cmd` 包装器自己设 IDF_PATH/工具链/UTF-8，**不劫持 `python`** |
| Python | IDF 自带 3.11.15 venv（`IDF_PYTHON_ENV_PATH`） |
| 交叉编译器 | xtensa-esp-elf-gcc 15.2.0 |
| CMake / Ninja | 4.0.3 / 1.12.1 |
| 串口工具 | esptool.py（自带）、openocd 0.12.0、esp-clang、qemu |

**固件编译（实测流程）**

```powershell
# 1. 环境（本会话执行策略禁止 dot-source，用 IEX；你自己的终端可直接 . .\tools\idf-env.ps1）
$setup = Get-Content -Raw .\tools\idf-env.ps1; Invoke-Expression $setup

# 2. 编译（scripts/build.py 是唯一入口，会写 sdkconfig 与 build/）
cd firmware
& $script:IdfPy scripts\build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16

# 3. 烧写（产物已合并）
& $script:IdfPy -m esptool --chip esp32s3 -p COM3 -b 460800 write-flash "@build\flash_args"
```

- ⚠️ `idf.py` 需要为 cmake 建匿名管道，**agent 会话内必须提权**（`workspace-write` 下会 `PermissionError [WinError 5]`）；你自己的终端没这个限制。
- 实际分区表：`partitions/v2/16m.csv`（ota_0/ota_1 各 4032K，`assets` 8M @0x800000）。

- 固件：`firmware/` 用 `idf.py build` / `idf.py -p COM3 flash monitor`（**新开终端即可用**，无需激活脚本）
- 字库：改 `main/ui/*.cc` 里的中文后，跑 `python tools\gen_fonts.py` 重新生成 `main/assets/fonts/*.c`
  （脚本会自动扫描 UI 源码里的中文字符串，避免漏字出现空白方块）
- 后端：`backend\` 用 `backend\.venv\Scripts\python.exe -m uvicorn app.main:app --reload`，验收 `curl /health`
- 网络：国际线路很慢（gyan.dev 约 13KB/s），**装依赖/下大文件走国内镜像**（aliyun PyPI 约 2.4MB/s、npmmirror 约 7MB/s）
- 部署：Linux 侧 systemd + Caddy；当前开发为 Windows 局域网后端，ADR-014 不再引入 Hermes 桥接
- ⚠️ `pip install` 请在**你自己的终端**里跑：DSH 沙箱不允许 pip 创建临时解包目录，agent 会话内装依赖会失败（本次是提权装的）

## 后端（T3–T5 已实现）

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q                      # 61 项单测
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
.\.venv\Scripts\python.exe checks\live_smoke.py              # 双通道端到端冒烟（不打上游）
.\.venv\Scripts\python.exe checks\live_roundtrip.py          # TTS→Opus→解码→ASR（打上游）
.\.venv\Scripts\python.exe checks\intent_accuracy.py         # T5 意图准确率 20 条（打上游）
.\.venv\Scripts\python.exe checks\live_pipeline.py           # 真组件全链路：语音→落库→回复（打上游）
```

**T5 实测结果（2026-11-18）**

- 意图准确率 **20/20 = 100%**（阈值 17/20）；20 条覆盖 9 类意图，含相对时间句
- 真组件全链路：TTS 合成「明天下午三点提醒我交数据库作业」→ 16k Opus → ASR 还原 → `todo_add`
  → 落库 `{"title":"交数据库作业","due_at":"2026-11-19T15:00:00+08:00"}` → 控制通道推
  `ui.confirm{id:"todo-1", when:"明天 15:00", ttl_ms:5000}` → 回复「好，明天下午三点提醒你交作业」→ 下行 169×20ms 包
- 时间二次校验已生效：LLM 若把「明天」解析到今天，会自动 +1 天；超过 1 年直接拒绝（`intent_low_conf`）


- **密钥位置**：`backend\.env`（`DESKPET_DEEPSEEK_KEY=...`，已在 `backend/.gitignore` 里）。`app/config.py` 启动时读取，
  已存在的环境变量优先；生产请用环境变量或 systemd `Environment=`，不要提交 `.env`。
  `GET /health` 的 `deepseek_key` 字段用于确认"到底读没读到"。
- 端点：`GET /health`、`GET /api/v1/devices`（调试）、`WS /ws`（音频）、`WS /api/v1/device/ctrl`（控制）
- 其他环境变量：`DESKPET_DEVICE_TOKEN`（空=关鉴权，仅开发）、`DESKPET_DB_PATH`
- **上游 API 契约（2026-11-18 实测）**
  - ASR：`POST /v1/tools/asr`（multipart `file`）→ `200 {"request_id","text","duration_ms"}`；16k/24k WAV 都接受
  - TTS：`POST /v1/tools/tts` `{text,voice_id,format}` → 二进制流，`Content-Type: audio/pcm; rate=24000; encoding=signed-integer; bits=16; channels=1`
  - 回环实测：TTS 2040ms → 103×20ms Opus 包（29.4kbps）→ 解码 → ASR 24k/16k 两条都还原「明天下午三点开会。」
- 下行 hello 固定回 `sample_rate=24000, frame_duration=20`（决策 (a)，见 ADR-001 §6.2）
- **下行必须节流**：设备解码队列按"包"计数，20 包 = **400ms**（`MAX_DECODE_PACKETS_IN_QUEUE = 1200/60`），队列满时固件 `wait=false` → **静默丢包**。`app/streamer.py`：先连发 10 包（200ms 预缓冲），之后每 20ms 一包，绝对时刻排包不漂移。对应 T2「20ms 下行连续 30s 无欠载」；不行就按 H10 回退 60ms 包
- `alarm.sync.version`：T3 目前常量 1；T5 改为 `devices.alarm_version` 单调递增（同事务 +1、初值 2），设备按「版本不等」重写 NVS（ADR-004 §4.1）
- 未接 Key 时 `asr.py`/`tts.py` 抛 `auth_failed`，不静默降级

**固件构建门禁**：`python scripts/check_aec.py`（在 `firmware/` 下、build 之后）断言 `CONFIG_USE_DEVICE_AEC=y` + `CONFIG_USE_AUDIO_PROCESSOR=y` + `CONFIG_USE_SERVER_AEC=n`，防止"符号被 Kconfig 依赖静默丢弃"重演（ADR-005）。fork 补丁清单见 `docs-impl/fork-patches.md`。

## 硬件速记

| 项 | 值 |
|---|---|
| SoC | ESP32-S3R8（8MB PSRAM / 16MB Flash） |
| 屏 | 2.16" AMOLED 480×480，CO5300 QSPI |
| 触摸 | **CST9220**（板背贴纸 + 芯片 ID `0x9220` 印证；上游驱动名为 `esp_lcd_touch_cst9217`） |
| 音频 | ES7210 双麦 + AEC / ES8311 + 功放 |
| 其他 | AXP2101 PMU、PCF85063 RTC、QMI8658 IMU、MicroSD |
| 按键 | Key3=GPIO18（PTT 主键，厂商文档确认存在）/ BOOT=GPIO0（对话 + 维护菜单 + PTT 兜底）/ PWR=PWRON |

## 状态

- [x] 产品设计、UI 设计、技术方案
- [x] P0 决策（音频 / 通道 / PTT 按键 / 闹钟与电源，见 `docs/adr/`）
- [ ] 固件 bring-up（v0.1）
  - [x] 源码导入 `firmware/`（v2.5.2）+ 首次 `scripts/build.py` 编译通过（2026-11-18）
  - [x] **烧写 + 真机初测（2026-11-18，负责人实测，串口日志为准）**
    - 启动正常：`Project name: xiaozhi` / `App version 2.5.2` / ESP-IDF v6.1.1 / 8MB PSRAM 80MHz / chip rev v0.2
    - 屏：CO5300 `LCD panel create success`，LVGL 池 2560KB@PSRAM，亮度 75
    - 触摸：`CST9217: Resolution X: 480, Y: 480`、`Chip Type: 0x9220`、`Touch panel initialized successfully`（**驱动/通信 OK；但当前 UI 无触摸交互，坐标未验**）
    - 音频：ES8311+ES7210 初始化成功，I2S TX 24k，AFE 输入 16k
    - **AEC：✅ 生效** —— `AFE Pipeline: [input] ->  AEC(FD_LOW_COST, NLP_VERY_AGGRESSIVE)  ->  VAD(WebRTC)  ->  WakeNet(...) `，
      且 BOOT 双击日志出现 `Disabling/Enabling device AEC`（ADR-005 补丁验证通过）
    - 配网/联网：`HUST_USELESS_2.4G` RSSI -39，IP 192.168.6.147，OTA 到 2.5.2 最新，激活成功
    - 对话：唤醒词 + 多轮对话正常；喇叭/麦克风无异常（负责人确认"对话无障碍"）
    - 内存：空闲 internal SRAM ≈ 130KB（min 33KB）——ADR-002 双 TLS 预算的实测基线
  - [ ] 触摸坐标实测（放到 T6 自定义 UI 时一次性验）
  - [x] GPIO18/KEY 键电气验证 **✅ 2026-11-19 实测通过（H1）**：`idle level=1`、按住 ≥300ms 触发、松开停止、短按被忽略、BOOT 行为未变
- [ ] 后端最小闭环
  - [x] **T3** 两条 WSS 通道（音频 `/ws` + 控制 `/api/v1/device/ctrl`）、`/health`、SQLite schema
  - [x] **T4** `audio_ops.py`（Opus 16k 解 / 24k 20ms 编）、`asr.py`、`tts.py`；真联调通过（回环 + ASR 24k/16k 都正确）
  - [x] **T5** `llm.py`（function calling 意图）、`todos.py`（CRUD + 撤销）、`pipeline.py`（ASR→意图→数据→TTS→节流下行）；意图 20/20，真链路落库+确认卡通过
  - [x] **T9 数据层（2026-11-19）**：`weather.py`（open-meteo + 15min 缓存 + 失败回退 stale）、
  `calendar.py`（SQLite + ICS 解析/去重导入）、`alarms.py`（`devices.alarm_version` 单调递增，同事务 +1）、
  `todos.cleanup_daily`（每天 04:00 清理已完成 + 已过期，含未完成但过期）、`snapshot.py` 改为真实数据
  - 后台任务：天气每 15 分钟刷新、待办清理每天 04:00（本地时区）
  - 调试接口：`GET /api/v1/weather`、`GET/POST /api/v1/calendar(/import)`、`GET /api/v1/todos`
  - 实测：open-meteo 返回「晴 10.8°C / 今天多云 14.6~5.6° / 三日」；ICS 导入 2 个事件后 `summary=今天 2 个日程`，UTF-8 完整
  - 单测：`tests/test_t9_data.py` 12 例，全后端 **73 例通过**
- [ ] T9 剩余：RRULE 展开、设备端消费这些字段
- [x] **设备接自建后端（A，第一步 2026-11-21）**
  - 后端新增 `POST/GET /xiaozhi/ota/`：返回 `{"websocket":{"url":"ws://<host>:8000/ws","token":...,"version":3}}`
    （`DESKPET_PUBLIC_HOST` 可覆盖回连地址；不做固件升级）
  - 固件新增 `main/app/backend_config.*`：启动时写 NVS `wifi/ota_url` → `http://192.168.6.191:8000/xiaozhi/ota/`
    （上游 `Ota::GetCheckVersionUrl()` 本来就读这个键，无需改上游）
  - 切回官方服务器：`DESKPET_USE_OFFICIAL=1` 重编译
  - **踩坑（2026-11-21）**：设备日志 `Ota: Failed to open HTTP connection (connect_failed, native=113)` 且后端无请求 → **Windows 防火墙挡入站 8000**；管理员 PowerShell 执行 `netsh advfirewall firewall add rule name="DaFeiYu-Backend-8000" dir=in action=allow protocol=TCP localport=8000`
  - 单测：`tests/test_ota.py` 3 例；后端共 **81 例**
- [x] **控制通道 + UI 数据绑定（2026-11-21）**
  - 固件 `main/app/ctrl_client.*`（hello 延后 200ms、20s ping、失败/断线 3s 重试）+
    `main/ui/ctrl_binding.cc`（`ui.todo/ui.prompt/ui.weather/ui.calendar` → 界面）
  - 勾选真源：双击 → 发 `todo.set{id,done}` → 后端 `todos.set_done` → 推回 `ui.todo`（解决"新增待办把勾选全刷掉"）
  - 待上机验证：`9fa36f7`
  - [x] T12 改为 Flash 对话与有限历史（ADR-014）：移除 Hermes 分流，6 轮/6000 字/10 分钟，真实接口已验证推理/追问；负责人反馈“还可以”，基础验机通过，专项仍待记录
  - [x] 局域网管理页（ADR-015）：`/manage`，独立口令；每设备 Prompt、两种音色试听、思考/回答长度/语音待办权限和清记忆，下一轮生效；195 例后端回归与桌面/手机浏览器交互通过。使用见 [`manage-ui.md`](../docs-impl/manage-ui.md)
  - [x] 真实数据与变更推送（ADR-016）：语音查武汉今明天气/单日已导入日程，最多播 3 条且计完整总数；旧数据明确提示、查询日期不顺延。天气/清理/ICS 变更推相关 UI，未接通控制明确拒绝；232 例后端回归、真实分类与天气源冒烟通过，KEY 语音验机待负责人执行。
  - [x] 技术方案 §6 耗时观测：stop→ASR/分类/回答/TTS/编码→首包/下行，trace 隔离，取消/错误不误记成功；239 例回归及两轮真实合成语音基线通过。不是流式播放交付，详见 [`voice-latency.md`](../docs-impl/voice-latency.md)。
  - [x] 完整助手工具（ADR-017）：待办增查改删/完成恢复/筛选清空、60秒批量删除确认、5分钟最近操作语音撤销；MCP状态/音量/亮度真实回执，最多4工具/轮，不加设备资源。294例回归和真实Flash16/16选工具通过；待负责人语音/屏幕/音量亮度验机，见 [`agent-tools.md`](../docs-impl/agent-tools.md) / HANDOFF §7.11。流式TTS已选择暂缓。
- [ ] UI 替换（T6）
  - [x] **T6.1** 四页骨架 + 横向手势 + 底部圆点 + 98px 大时钟 + 中文字库子集
    （新增 `main/ui/dafeiyu_ui.{h,cc}`、`main/assets/fonts/*.c`；只加文件，不改 `display/`）
  - [ ] 烧写验证：横滑切页、**触摸坐标/镜像**、中文渲染、闲置 30s 回主界面
  - [ ] T6.2 字库扩到 GB2312 一级：已完成（3871 字），且**移出 app 进 assets 分区**（LVGL bin + mmap），app 占 ota 91.2% → **73.2%**
  - [x] **T7 表情管线（2026-11-19）**：
  - PC 侧 `tools/emoji_pipeline.py`：洋红去背 → 裁切 → 240×240 半身 → **QOI 编码** →
    `tools/sd-stage/pet/<state>/pack.bin` + `index.json` + `system/pack.json`（另有 `--placeholders` 自测模式）
  - 固件侧 `main/app/fish_pack.*`（QOI 解码 + RGB565A8 + PSRAM 缓存，最多 4 个状态）、
    `main/app/fish_view.*`（帧循环 + 8 状态机 + 一次性动作 + 无素材兜底）
  - 主界面接 `FishView`（200×200），状态由设备状态驱动：idle/listen/speak/think/error；
    轻点 → touch 700ms，勾选完成待办 → happy 1200ms
  - 占位素材已生成并打包 `tools/dafeiyu-sd-assets.zip`（10 帧 / 8 状态 / 约 15KB 每帧）
  - [x] 真实素材已接入（2026-11-20）：Codex 生成 10 张 512×512 透明背景半身图 → 管线按**全局头宽归一化**（头宽 130/240）→ 8 状态 10 帧，QOI 平均 78KB/帧，总量 783KB
  - 校验手段：固件打印 `decode check '<state>' frame0 hash=xxxxxxxx`，与管线算出的 FNV-1a 期望值对照
  - 素材包：`tools/dafeiyu-sd-assets.zip`（解压到 SD 卡根目录）
  - **动画策略（2026-11-20 实测修正）**：独立生成的 10 张图彼此对不齐（角色位置/大小不一致，拼动画会左右跳），
    因此当前**每状态只播 1 帧**，动感由固件的缩放动画提供：idle 呼吸 256↔266/2.6s、speak 脉冲 256↔262/280ms、
    happy/touch 弹跳 256↔272 后回落；`index.json` 支持逐帧时长 `frame_ms`（眨眼/嘴动备用）
  - 补帧方式见 `docs-impl/emoji-prompts-codex.md` v3：以 `idle_1.png` 为底图做**局部编辑**，只改眼睛/嘴
  - **临时调整（2026-11-20）**：暂时没有读卡器，表情包同时打进了 `assets` 分区
    （`pet_<state>_pack.bin`，assets 3.66MB → 4.46MB / 53.2%）。
    固件加载顺序 **SD 优先 → assets 兜底**，日志 `loaded 'idle' from sd|assets` 可区分。
    ⏳ **待办：拿到读卡器后把素材拷进卡里，再从 assets 删掉 `pet_*` 并重刷**（管线重跑即可自动清理）
- [ ] T6.3 各页真实内容（日历网格、待办列表、天气卡）+ 浮层（聆听/确认/提醒）
- [ ] 按键 + PTT（T8）
  - [x] 新增 `main/app/ptt_controller.{h,cc}`：GPIO18 20ms 轮询、40ms 去抖、按住 ≥300ms → `StartListening()`，松开 → `StopListening()`
  - [x] 真机验证 H1：**✅ 通过**（2026-11-19）——KEY 键确在 GPIO18，PTT 时序正常，BOOT 未受影响
- [x] **microSD 挂载（T-SD）**：`main/app/sd_card.*`，SD SPI（CMD1/CLK2/D0=3/CS41）+ SPI3，
  挂载点 `/sdcard`，`format_if_mount_failed=false`
  - 实测（2026-11-19）：16G SDHC 卡挂载成功，`mounted at /sdcard, 15000.0 MB`，
    `Size: 15000MB / CSD capacity=30720000 / bus_width=1`（SDSPI 单线，正常），根目录空
- [ ] 语音待办
- [ ] 电源 + OTA
