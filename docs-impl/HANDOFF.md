# 交接文档（HANDOFF）· DaFeiYu DeskPet

> 最后更新：2026-11-27（根目录已统一管理固件/后端/文档，迁移见§7.24；F-13/T9 SD冷启动显示缓存见§7.23。旧固件HEAD d603685为迁移前追溯信息，流式TTS暂缓）
> 读者：接手开发的人或 AI agent。先读根目录 `AGENTS.md`，再读本文。
> 现状摘要：**设备端到端已跑通语音记账**（按住 KEY → 自建后端 → DeepSeek ASR/LLM/TTS → 设备播报 → 界面刷新）。

---

## 0. 完成度总览

| 模块 | 状态 | 说明 |
|---|---|---|
| 固件 UI（4 页） | ✅ 真机验证 | 主界面 / 日历 / 待办 / 天气；横滑切页、纵向翻页/详情 |
| 中文字库 | ✅ | GB2312一级汉字＋ASCII/标点，正文两档3872字符（含本批补的°）；3档44/30/22px bin在assets运行时mmap |
| 鲸鱼娘表情 | ✅（占位实现） | 8 状态单帧 + 固件缩放动画（呼吸/说话脉冲/弹跳）；SD 优先、assets 兜底 |
| PTT（KEY=GPIO18） | ✅ 真机验证 | 20ms 轮询 / 40ms 去抖 / 按住 ≥300ms 触发 |
| 触摸 | ✅ 真机验证 | 自建 LVGL indev + 软件 Y 轴映射；横滑切页、双击勾选、上下翻页 |
| microSD | ✅ 真机验证 | SPI3（CMD1/CLK2/D0=3/CS41），挂载 `/sdcard` |
| 设备→自建后端引导 | ✅ 真机验证 | NVS `wifi/ota_url` → `/xiaozhi/ota/` → 拿到我们 ws 地址 |
| 音频通道（/ws） | ✅ 真机验证 | v3 协议；ASR→意图→写库→TTS→20ms 节流下发全部跑通 |
| 控制通道（/api/v1/device/ctrl） | ✅ 已通 | hello/ping20s；`ui.todo/ui.prompt/ui.weather/ui.calendar` 驱动界面 |
| 控制通道所有者任务（ADR-010） | ✅ 基础上机通过，专项待测 | 用户烧录后反馈无明显问题；多次断线后的 heap/stack 仍待专项，见 §7.4 |
| 勾选写回（todo.set） | ✅ 真机验证 | `9fa36f7`：勾选落库、推回快照、语音新增后勾选保留；日志 + DB + 用户屏幕确认 |
| 待办容量统一（UI v2.6） | ✅ 新版基础验机通过，边界待测 | 用户反馈当前固件无明显问题，后端已有真实数据 12/12 日志；24/25 条边界尚无专门真机记录。见 ADR-009 / §7.3 |
| 月历与真实圆点 | ✅ 用户上机确认 | 用户烧录 UI v2.5 后反馈无明显问题；仅月历、上下滑切月、`days[]` 圆点。自动跨天/跨月等专项尚未单独做真机记录 |
| realtime / PTT 模式策略 | ✅ 用户基础验机通过，专项待测 | 用户烧录后反馈无明显问题；日常 KEY manual、BOOT 只停止/取消、唤醒关闭、AEC 保留。慢网/60 秒专项见 §7.5 |
| 电源（夜间熄屏/sleep） | 第一阶段有基础反馈，时间纠正待新固件验机 | 原夜间判断重复加8小时已修，见§7.16；暗室/延迟/整夜耗电没有逐项证据；CPU睡眠/低电仍未做，见ADR-018/§7.13 |
| 闹钟（F-21/T5） | ✅ 基础真机反馈正常，专项待测 | 负责人确认925e68b准点响铃/首按停止正常；断网、静音、三种输入逐项与资源仍待专项。时间基准见§7.16，操作见§7.14 |
| 后端正确性（ADR-012/013） | ✅ 软件回归通过，待语音验机 | 唯一匹配完成待办、真实计数；当时未支持的闹钟已由ADR-019接通；stop 单次消费、音频隔离与断线回收。见 §7.6 |
| 配网 / 后端地址 / 固件OTA | 地址/长按入口均有基础反馈，完整OTA未做 | ADR-020/021复用原配网页；亮屏空闲BOOT长按3秒，首按/忙碌保护、请求防重和失败重试。负责人对入口版反馈无明显问题，不据此记手机改地址/TLS或保护逐项已验。Token/维护菜单/在线升级后续，见§7.18–7.19 |
| Flash 对话/短期历史（ADR-014） | ✅ 基础验机通过 | 负责人反馈“还可以”；分类/对话统一 Flash，正式思考回复 + 6 轮历史；移除 Hermes 分流，见 §7.7 |
| 助手管理页（ADR-015） | ✅ 软件/浏览器验证通过，待个性化验机 | `/manage`，每设备人设/音色/思考/长度/语音待办开关；下一轮生效，无固件改动，见 §7.8 |
| 真实数据/变更推送（ADR-016） | ✅ 软件回归与真实接口冒烟通过，待语音验机 | 武汉今明天气/单日日程；日期独立、完整计数/最多 3 条；天气/清理/ICS 变更推现有 UI，未接通控制不假报成功，见 §7.9 |
| 语音耗时观测（技术方案 §6） | ✅ 软件回归与合成基线通过 | 每轮阶段耗时、TTS 首块与首包，失败/取消独立记录；未改播放机制，见 §7.10 |
| 完整工具与板级MCP（ADR-017） | ✅ 软件回归/真实Flash选择验证通过，待语音验机 | 待办增查改删/完成恢复/确认/撤销；状态/音量/亮度按既有MCP回执，见 §7.11 |
| 主题/设置（ADR-007） | 本批软件实现，待刷机 | 三内置/有界SD主题、共享样式/NVS、音量/亮度/原配网/关于；KEY按负责人选择保持现状，见§7.22 |
| 待办触摸确认（ADR-022） | 本批软件实现，待刷机 | 一项在途、现有快照状态确认、3秒/断线恢复、旧代次消息丢弃；不新增任务/协议字段，见§7.22 |
| 冷启动离线显示（ADR-023） | 软件实现，待刷机 | 现有SD两槽缓存24条待办/天气/月历，实时优先、明确标旧；未授时仍--:--，见§7.23 |
| 音乐页（ADR-008） | ❌ 未做 | 第五页/SD Ogg Opus/音频焦点尚未交付；不能把主题完成扩充为音乐完成 |
| T13 后端连接资源 | SQLite连接收尾已修复/部署，长稳待测 | 初始化/9条旧待办/PRAGMA失败显式close；15项专项、全后端341例通过，禁GC保留引用160次读结束0存留/峰值1。不是线上句柄测量或72h通过，见§7.20 |
| T13 真实PC资源曲线 | 一分钟基线完成，72小时采样进行中 | Windows只读观测工具20项新回归/全后端361例通过；600秒一次，限时72小时/有界输出、进程分段和缺口保留。实际RSS基线59.645–60.090MiB/句柄231，不等于无泄漏；ESP资源仍待专项，见§7.21 |

---

## 1. 环境与账号

| 项 | 值 |
|---|---|
| 硬件 | Waveshare ESP32-S3-Touch-AMOLED-2.16（16MB flash / 8MB PSRAM，双麦，ES8311/ES7210，CST9220 触摸，AXP2101，PCF85063 RTC，QMI8658 IMU，TF 槽） |
| ESP-IDF | **v6.1.1**（`C:\Espressif\...`），上游要求 `>= 6.0.1`，**不支持 5.x** |
| 构建入口 | `python scripts/build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16` |
| 串口 | **COM3**（独占：`idf.py monitor` 开着时不能用脚本抓） |
| 后端 | `backend/`，uvicorn :8000，SQLite `backend/data/deskpet.db` |
| DeepSeek key | `backend/.env` 的 `DESKPET_DEEPSEEK_KEY`（已配置；日志里打码） |
| PC 网络 | 必须与设备同一 WiFi（`HUST_USELESS*`，PC 曾因 WLAN 掉线导致 `connect_failed 113`） |
| 设备 IP / PC IP | 既有设备 `192.168.6.147`，PC `192.168.6.191`；后者为编译首次缺省。4db1d82开始可用现有配网页保存引导地址、重启生效，见ADR-020/§7.18；首次升级该能力仍需刷机 |

---

## 2. 目录与文件地图

```
deepseek-deskpet/
├── AGENTS.md                      # agent 入口（硬规则 + 坑）
├── docs-impl/
│   ├── HANDOFF.md                 # 本文
│   ├── backend-architecture.md    # 后端"提供什么功能"说明
│   ├── fork-patches.md            # 对上游的全部改动（9 条）
│   ├── emoji-prompts.md           # 表情素材生成 prompt（v3：局部编辑补帧）
│   └── emoji-prompts-codex.md     # 给 Codex 的画图任务书
├── dafeiyu-deskpet-docs-v1/       # 产品/UI/技术/ADR（契约）
├── backend/                       # FastAPI（294 个单测）
├── tools/                         # 开发脚本（构建/抓串口/字库/表情管线/参考图）
└── firmware/                      # ESP-IDF（git 仓库，含上游历史）
```

### 2.1 固件里**我们新增**的文件

| 文件 | 职责 | 关键点 |
|---|---|---|
| `main/app/backend_config.{h,cc}` | 把设备引导指向自建后端 | 写 NVS `wifi/ota_url`；`DESKPET_USE_OFFICIAL=1` 可切回官方 |
| `main/app/ptt_controller.{h,cc}` | PTT | GPIO18，20ms 轮询 / 40ms 去抖，≥300ms StartPttListening，松键停止；60 秒与一次按压只触发一次 |
| `main/app/ptt_request.h` | 可取消的按压请求 | 一个原子字保存代次与 held/released/cancelled/idle；迟到建连不得开麦 |
| `main/app/night_display.h` | 夜间显示第一阶段 | 复用UI 250ms回调，停显/亮度屏蔽、首触只唤醒/30秒回黑；不等同于CPU睡眠 |
| `main/app/sd_card.{h,cc}` | microSD 挂载 | SPI3；`format_if_mount_failed=false`；失败只打日志 |
| `main/app/fish_pack.{h,cc}` | 表情素材加载 | QOI 解码 → RGB565A8 → PSRAM；最多缓存 4 状态；SD 优先、assets 兜底；首帧 FNV 校验日志 |
| `main/app/fish_view.{h,cc}` | 表情状态机 | 8 状态、一次性动作、无素材兜底占位、缩放动画 |
| `main/app/ctrl_client.{h,cc}` | 控制通道 | 固定 4 KiB 栈任务 + 4×256 B 队列；Connect 返回后 hello；20s ping / 30s pong 超时；退避封顶 30s；统一回收（ADR-010） |
| `main/ui/dafeiyu_ui.{h,cc}` | 四页 UI 主体 | 见 §3；待办分页/双击/红点/天气/日历 |
| `main/ui/ctrl_binding.cc` | 控制消息 → 界面 | `ui.todo/ui.prompt/ui.weather/ui.calendar/toast/pong` |
| `main/ui/calendar_month.h` | 月历计算/日期校验 | 闰年、星期偏移、跨年切月、严格解析快照日期；主机对照 Python 标准库验证 |
| `main/assets/extra/` | 进 assets 的二进制 | `font_c{1,2,3}_*.bin`（中文字库）、`pet_<state>_pack.bin` |
| `main/assets/fonts/` | 进 app 的 C 字库 | 仅数字两档 `font_d1_120.c` / `font_d2_96.c` |

### 2.2 固件里**改过上游**的地方（必须同步 `fork-patches.md`）

1. `main/audio/audio_service.h`：`.enable_dtx = false`（AEC 下 DTX 会吞字）
2. `main/Kconfig.projbuild`：board 加入 `USE_DEVICE_AEC` 白名单（否则 AEC 配置被静默丢弃）
3. `main/boards/.../config.json`：`sdkconfig_append` 增加 `CONFIG_LV_USE_FS_MEMFS=y`
4. `main/CMakeLists.txt`：LVGL `LV_FS_MEMFS_LETTER=65`、`DEFAULT_ASSETS_EXTRA_FILES` 指向 `assets/extra`、加我们的源文件
5. `main/boards/.../esp32-s3-touch-amoled-2.16.cc`：**自建 LVGL indev** 做触摸软件映射（Y 翻转）
6. `main/application.{h,cc}`：独立 PTT 接口/事件、代次取消与开麦检查；WAKE_WORD_DISABLED 时不启用唤醒检测，其他自动 API 保留
7. 本板既有 `.cc`：BOOT 短按改为 PTT 取消，启动配网保留
8. 本板 `config.json`：禁用唤醒词与唤醒音频上传，AEC 保留
9. 本板既有`.cc`：移除旧闲置关机/降亮，接夜间面板/亮度及BOOT/触摸唤醒；`d0321fc`，见ADR-018

> 另有 `scripts/check_aec.py` / `scripts/check_ptt.py` 只读构建门禁（非上游文件）。

---

## 3. 固件 UI 结构（`main/ui/dafeiyu_ui.cc`）

```
screen ─ root_（铺满、不透明，250ms 提到最前防止上游遮挡）
        ├ strip_（480×4 = 1920 宽）
        │   ├ page0 主界面：时间(120px) / 日期(30) / 鲸鱼娘(200×200) / 提示行(22) / 页点
        │   ├ page1 日历：年月(44) + 星期(22) + 本月网格(30) + 真实日程圆点；上下滑切月
        │   ├ page2 待办：vwrap_[2] 纵向容器，内含 8 屏 × 3 行**固定槽位**
        │   └ page3 天气：地点 + 大卡(96 温度/30 摘要/三日) + 更新时间；vwrap 里第二屏=详情
        ├ dots_[4]          页点
        └ LISTENING 红点    全页通用，跟随设备状态
```

**待办数据流（关键）**
```
ui.todo(JSON) → ApplyCtrlJson → todos_[24]（含服务端 id、标题、截止短格式、done）+ total/open_count
             → ReorderTodos()（只按时间）→ RefreshTodoLists()（只改槽位内容，不删建对象）
双击整行 → 本地立即变色 + 发 todo.set{id,done} → 后端写库 → 推回 ui.todo → 界面与库一致
```
槽位/命中注意：
- 8 屏 × 3 行对象**只在 Build 时创建一次**，刷新只更新文本与 `user_data`（早期版本删建对象导致命中到旧行、双击错位）
- 行内每个子控件（标题/截止/圆圈）都挂了同一个回调 `AttachTodoRowClick()`；只挂 row 会导致"点文字没反应"
- 隐藏槽位 `user_data = -1`
- 容量固定 24 条（8 屏 × 3 行），页头使用后端完整未完成数；超限显示例如“显示24/30 · 未完28”。只扩数据数组，不增行控件；条目和计数同一读事务生成，后端保留全部（ADR-009）。

**手势**
- 横滑 `|dx|>40`：`dx<0` = 下一页
- 纵滑 `|dy|>40`：待办页翻页（`dy<0` 下一页）、天气页 `dy<0` 进详情
- 轻点（位移 ≤22px、<500ms）：角色 `touch` 表情；行内双击（600ms 内同 id）= 勾选/取消
- 日历页：上滑下个月、下滑上个月；日期无点击动作，不显示日程列表/摘要或详情浮层。仅快照匹配月份显示圆点，其他月份显示纯月历。

---

## 4. 后端（`backend/app/`，294 测试全绿）

| 文件 | 职责 |
|---|---|
| `main.py` | FastAPI 入口、`/health`、`/api/v1/*`、两条 WS、后台任务（天气 15min、待办清理每日 04:00） |
| `protocol.py` | 小智 v3 帧（`>BBH`）、hello、tts、ui.*、alarm.sync、错误码 |
| `ws.py` | 音频通道：ASR→`pipeline`→TTS→`streamer` 下发；设备标识支持 query / `Device-Id` / `Client-Id` |
| `pipeline.py` | ASR→Flash工具计划/对话→真实结果→整段TTS；业务回执≤400字，旧5秒确认卡不算闭环 |
| `tool_contracts.py` / `agent_tools.py` | 15个真实schema、参数/权限预校验、每轮最多4工具、逐项真实回执（ADR-017） |
| `todo_tools.py` | 完整待办筛选/修改/删除、版本绑定60秒确认、5分钟最近操作撤销、有界查询引用 |
| `device_tools.py` | 既有MCP状态/音量/亮度发现与回执，单在途请求/超时/取消回收 |
| `queries.py` / `updates.py` | 真实数据固定短句；串行天气刷新/去重推送，ICS 与清理后仅推相关 UI；见 ADR-016 |
| `latency.py` | ContextVar 隔离的每轮阶段/首包耗时，不改变协议或业务；见技术方案 §6 / §7.10 |
| `llm.py` | Flash真实工具规划（1024token/20秒）与正式回答；旧Intent兼容解析不向模型注册，新截止由todo_tools严格校验 |
| `todos.py` | 待办 CRUD、`set_done`（设备勾选）、`cleanup_daily`（删已完成 + 已过期）、只按时间排序 |
| `weather.py` | open-meteo + 15 分钟缓存 + 失败回退 `stale` |
| `calendar.py` | 事件 CRUD + ICS 解析（折叠/UTC/全天/TZID）+ 去重导入 |
| `alarms.py` | 闹钟 CRUD + `devices.alarm_version` 单调递增 |
| `snapshot.py` | 连上/重连推全量：`ui.prompt`→`ui.todo`→`ui.calendar`→`ui.weather`→`alarm.sync` |
| `ctrl.py` | 控制通道：hello/ping/state/ack/**todo.set**/event |
| `streamer.py` | 下行节流（burst 10 包 + 每 20ms 一包，绝对时刻） |
| `audio_ops.py` | Opus 编解码、重采样、WAV/PCM 工具 |
| `asr.py` / `tts.py` | DeepSeek 语音接口封装 |
| `hub.py` / `security.py` / `config.py` / `db.py` | 设备注册、Bearer 鉴权（dev 可关）、配置、SQLite schema |

### 4.1 接口速查

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/health` | 状态、在线设备、key 是否配置 |
| GET | `/api/v1/devices` | 在线设备 |
| WS | `/ws?device_id=` | 音频通道（也接受 `Device-Id` 头） |
| WS | `/api/v1/device/ctrl?device_id=` | 控制通道 |
| POST/GET | `/xiaozhi/ota/` | 设备引导（返回我们的 ws 地址；不做固件升级） |
| GET | `/api/v1/weather` `?refresh=true` | 天气（调试） |
| GET/POST | `/api/v1/calendar`、`/api/v1/calendar/import` | 日程/ICS 导入（调试） |
| GET | `/api/v1/todos` | 待办（调试） |

### 4.2 控制通道消息

| 方向 | 消息 |
|---|---|
| 设备→ | `{"type":"hello","fw","board","caps","tz"}`、`{"type":"ping","ts"}`、`{"type":"state","battery","charging","rssi","screen"}`、`{"type":"todo.set","id","done"}`、`{"type":"ack","id","ok"}` |
| →设备 | `ui.prompt{text}`、`ui.todo{date,items[≤24],total?,open_count?}`、`ui.calendar{month,events[],days[]}`、`ui.weather{now,today,days[],stale,fetched_at}`、`alarm.sync{version,items[]}`、`pong`、`toast`、`error` |

---

## 5. 真机验证记录（可复现）

| 功能 | 现象/日志 | 日期 |
|---|---|---|
| UI 触摸/翻页/双击 | 日志 `tap (x,y) page=2`、`todo tap target: idx=..`、`todo page 0 -> 1` | 11-20 |
| 触摸映射 | `touch raw=(x,479-y) -> mapped=(x,y)` | 11-21 |
| PTT | `KEY pressed` → `>=300ms -> StartListening` → `Release -> StopListening` | 11-19 |
| SD | `SdCard: mounted at /sdcard, 15000.0 MB` | 11-19 |
| 引导 | 设备 `Established new connection to 192.168.6.191:8000`、`Activation done`；后端 `ota bootstrap: device=44:bd:8d:79:b2:08` | 11-21 |
| 语音记账 | `intent: todo_add {'title':'交数据库作业','when':'2026-11-22T15:00+08:00'}` → `todo add id=2` → `downlink 161/161 packets cancelled=False` | 11-21 |
| 控制通道 | `tools/backend-run.err.log` 13:47:05 `ctrl online`；此前 hello 被 ping 抢先的问题已修 | 11-21 |
| 勾选写回与新增后保留 | 同一日志 13:47:14–17：id 8/4/9 `todo set_done ... done=True` + `pushed ui.todo`；13:47:40 语音新增 id 10。接手时只读查询 DB，id 4/8/9 仍为完成态，用户确认屏幕勾选也保持 | 11-21 |
| 接手构建与测试 | HEAD `9fa36f75e9c0aff7a07d4429f751bd8ea697f91c`；标准构建成功、AEC 检查通过；app 3,085,664 / 4,128,768 B（74.736%），assets 4,284,811 / 8,388,608 B（51.079%）；pytest 81 例全绿。日志 `tools/codex-baseline-firmware.log` / `tools/codex-baseline-pytest.log` | 11-21 |
| 精简月历 UI v2.5 | 构建成功、AEC 检查及后端 81 例全绿；主机对照 5,172 个月通过。app 3,087,248 / 4,128,768 B（74.774%），assets 4,292,335 / 8,388,608 B（51.169%）。用户烧录后反馈“验了，没啥问题”；本次未额外抓串口，未把跨天等专项写成已实测。构建/测试日志 `tools/codex-calendar-*.log` | 11-21 |
| 待办/控制通道新版基础验机 | 用户烧录控制通道版后反馈“没啥问题了，接下来继续推进工作”；后端日志有设备上线和真实待办 12/12、勾选写回。仅记基础功能通过，24/25 条边界与反复断线 heap/stack 专项不扩充为已测 | 11-21 |

---

## 6. 验收清单（接手后先跑一遍）

```powershell
# 1. 构建（必须成功且报体积）
$setup = Get-Content -Raw tools\idf-env.ps1; Invoke-Expression $setup
cd firmware; python scripts\build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16
# 当前基线：app 3,092,560 B (74.903%)，assets 4,002,426 B (47.713%)

# 2. 后端测试
cd ..\backend; .\.venv\Scripts\python.exe -m pytest -q   # 294 passed

# 3. 起后端（PC 必须连与设备同一 WiFi）
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. 烧写（用户手动，或确认 COM3 空闲后由脚本抓日志）
idf.py -p COM3 flash monitor
```

真机检查项：

1. 开机日志 `BackendConfig: ota_url ...` → `Activation done`
2. `CtrlClient: control channel connected` + `hello sent` → 后端 `ctrl online`
3. 待办页显示数据库真值（条目数与 `/api/v1/todos` 一致），**每页 3 条、页头都有"待办"**
4. 按住 KEY 说"记一下买牛奶，今晚 18:30" → 播报确认 + 待办页当场新增
5. 双击某行勾选 → 后端 `todo set_done ... done=True` → 再新增待办，**勾选状态不丢**
6. 天气页显示真实温度；`stale=True` 时显示"离线数据"
7. 横滑切页、待办上下翻页、左滑方向符合直觉

---

## 7. 待办任务（建议顺序）

| 优先级 | 任务 | 验收标准 | 落点 |
|---|---|---|---|
| 已完成 | 上机验证 `9fa36f7`（todo.set） | 勾选→后端落库→新增待办后勾选不丢；证据见 §5 | 后端 `ctrl.py` / 固件 `dafeiyu_ui.cc` |
| 已完成 | 纯月历 + 真实圆点（范围已由负责人收敛） | 用户已烧录确认；自动跨天/跨月、异常快照专项另行补测，不扩大本次验收结论 | `dafeiyu_ui.cc`、`ctrl_binding.cc`、`calendar_month.h` |
| 基础验机通过，边界待测 | 待办显示上限统一 24 条（负责人批准优先修复） | 用户新版反馈正常；24 条 8 屏、25 条提示显示24/25 的专项仍待实测，后端保留全部 | 后端 `todos/snapshot/protocol` + 自建 UI，见 §7.3 |
| 基础验机通过，专项待测 | 控制通道可靠性（负责人已同意实施） | 用户新版反馈正常；多次断线的资源余量与 KEY 响应专项仍待实测 | 自建 `ctrl_client.*`，见 ADR-010 / §7.4 |
| 基础验机通过，专项待测 | 手动 PTT 策略（已获批准） | 用户烧录确认正常；慢连接松键、60 秒超时后必须松键重按仍待专项记录 | 固件 PTT + `Application`，ADR-011 / §7.5 |
| 软件完成，待语音验机 | 后端正确性修复（已获批准） | 无匹配/多条匹配不误改待办；不把闹钟写成待办；语音计数准确；一次录音只处理一次、断线回收任务 | [后端审计与复现](backend-audit-2026-11-21.md) / §7.6 |
| 基础验机通过 | 统一 Flash 对话（负责人要求优先提升 AI 能力） | 用户反馈“还可以”；知识/代码/复杂推理正式回答、追问有上下文，保留待办正确性 | ADR-014 / §7.7 |
| 软件完成待个性化验机 | 局域网轻量管理页（已获批准） | 页面能编辑人设/声音/思考/长度/语音待办权限、试听与清记忆；保存下一轮生效 | ADR-015 / §7.8 / [手册](manage-ui.md) |
| 当前优先，软件完成待语音验机 | 语音天气/日程与变更推送（已获批准） | 真实武汉今明预报、单日已导入日程计数/最多 3 条；过期/范围明确，未执行不说成功 | ADR-016 / §7.9；后端 queries/updates/pipeline/main |
| 软件完成，待语音验机 | 完整工具与板级MCP（已批准） | 优先验批量清空→明确确认→撤销、改名/恢复、设备音量/亮度回执，不能把模拟设备测试说成真机通过 | ADR-017 / §7.11 / agent-tools.md |
| 观测已完成，播放优化暂缓 | 技术方案 §6 首句等待 | 负责人选择保留观测、暂不改播放；不承诺 2.5 秒，后续方案保留 | §7.10 / latency.py / voice-latency.md |
| 第一阶段基础验机反馈正常，专项待测（T10，F-12/P0） | 夜间显示；CPU睡眠/低电后续 | 负责人反馈无明显问题；整机功耗未达成验收结论 | `main/app/night_display.h` + 自建UI/板级适配，见§7.13 |
| 基础真机通过、专项待测（F-21/T5） | 本地闹钟闭环 | 负责人确认925e68b准点/首按正常，断网/资源等尚待专项 | §7.14–7.17 / [说明](alarms.md) |
| P1 | 表情补帧 | idle 眨眼、speak 嘴动（局部编辑产出 2 帧） | `tools/emoji_pipeline.py` + `fish_view` |
| 部分完成（T11） | 配网/后端地址 | 已复用现有热点与BOOT入口；Token/完整认证/定制页仍未做 | ADR-020/021 / §7.18–7.19 |
| P2 | 固件 OTA | `esp_https_ota` + 回滚 + `/xiaozhi/ota/` 返回 `firmware.url` | 后端 + 固件 |
| 本批软件完成（T15） | 主题/设置（ADR-007） | 固定11项palette、共享颜色样式/控件复用、NVS保留，不改字号 | UI / §7.22 |
| P3 | 音乐页（ADR-008） | 见 ADR；旧 Hermes 桥接由 ADR-014 的 Flash 对话取代 | — |

### 7.1 接手发现，待负责人拍板

- **待办快照截断（已批准修复，待上机）**：原后端只发 6 条、固件只收 8 条；现按 ADR-009 统一为显示前 24 条 + 全部计数，超限提示且不删后端数据，见 §7.3。
- **控制通道重连资源未释放（已批准修复，待真机）**：旧客户端覆盖 socket/周期定时器、固定 3s 重试、未校验 pong 超时；现按 ADR-010 统一所有者任务与有界队列、落实 ADR-002，见 §7.4。
- **勾选失败反馈已补软件实现、待刷机**：本批按负责人批准的ADR-022补单项在途、快照状态确认/3秒或断线恢复；入队只记queued、不画完成勾；见§7.22，不能当请求ID级别ACK。
- **电池供电旧闲置关机已移除，待真机**：ADR-018第一阶段移除本板`PowerSaveTimer(-1,60,300)`及PMU关机回调；不等同于低电软件保护已实现。见§7.13。
- **契约残留冲突**：本次已把HANDOFF旧23:00更正为ADR-004的22:30；UI仍混有旧字号，横滑方向描述需实现相关功能时对照代码/真机核对，不能把旧描述当成事实。

### 7.2 月历改动（2026-11-21，用户已上机确认）

- 负责人明确屏幕不适合精确点击，日历只做月历；按 UI v2.5 移除“今天 N 个日程”、小箭头和日期跳转。上下整页滑动切月，横滑仍切四页。
- 日期控件固定创建 31 组，刷新只更新位置/样式，不重建对象；保留今日高亮，消除开机写死日期与跨天后网格不更新的问题。
- 控制协议保持 `ui.calendar{month,events[],days[]}`；UI 只消费 `month/days[].date`。圆点为完整替换，校验月长/闰年并忽略跨月与非法日期；其他月份无数据时不画圆点。
- 主机验证入口：`python -m unittest discover -s scripts/tests -p test_dafeiyu_calendar_month.py -v`（在 firmware，需 native g++）。编译实际头文件，与 Python `calendar.monthrange` 对照 1970–2400 年的 5,172 个月，并验证跨年/边界/非法输入。
- 用户已烧录并反馈无明显问题，本轮基础上机验收通过。后续专项可复核六行月（如 2026-11）、闰年二月（2028-02）、跨天/跨月和快照清除圆点；串口关键字为 `calendar view:` 与 `ui.calendar applied: month=... event_days=...`，尚无本轮专项串口记录。

### 7.3 待办 24 条显示窗口（2026-11-21，基础验机通过，边界待测）

- 复用已建的 8 屏 × 3 行；模型容量由 8 改为 24，绑定仍最多存 24 条，不增页面、行、浮层。
- 后端 `display_snapshot` 用一个 SQLite 读事务生成前 24 条与 `total/open_count`，SQL 聚合计数；完整未完成数也用于主界面提示，避免原先 200 条计数截断。超限仅限制显示，不触发新增限制或删除；原每日清理规则不变。
- 每页右侧计数固定 300px、右对齐；未超限为“未完成 N 件”，超限为“显示24/总数 · 未完N”。勾选时临时更新完整未完成数，最终以服务端快照校正。旧消息缺元数据时回退，负数/分数/越界元数据不直接采信。
- 新增 `backend/tests/test_todo_display.py`：0/6/8/10/24/25/305 条、设备隔离、显示外条目补位、最后一条勾选后新增与重连、并发写入下快照一致性；测试使用隔离 DB，不改业务数据。
- 软件验证通过：后端 **92 例全绿**（原 81 + 新增 11），标准固件构建、AEC 和改动范围格式检查通过。日志 `tools/codex-todo24-pytest.log` / `tools/codex-todo24-firmware.log`。
- 本次体积：app **3,089,232 / 4,128,768 B（74.822%）**，较月历版 +1,984 B；assets **4,293,547 / 8,388,608 B（51.183%）**，字库重生成后 +1,212 B。ELF 符号表中 `DafeiyuUi::GetInstance()::instance` 从 `0x74c` 增至 `0xcd4`，静态数据对象增加 **1,416 B**；行控件数量未变，动态 heap 余量仍需真机日志确认。
- **部署要配套**：重启后端加载新代码，再由用户烧录新固件；老进程仍只发 6 条，单刷固件不能解决。上机检查现有 10 条显示 4 屏、24 条显示 8 屏、25 条显示“显示24/25”；日志 `snapshot: ... todos=24/25 open=...` / `ui.todo applied: shown=24 total=25 open=...`。
- 本轮发现 8000 端口未运行服务，已用隐藏窗口启动新后端，`/health` 返回正常；日志 `tools/codex-todo24-backend.log` / `tools/codex-todo24-backend.err.log`。核验时设备未在线，未额外抓串口。只读查询当时真实数据为 12 条 / 未完成 8 条，新固件预期 4 屏；24/25 条边界使用隔离测试数据验证，未向业务库添加测试待办。
- 控制通道重连问题随后单独获批修复，见 §7.4；勾选发送失败无 UI 反馈仍待决策。

### 7.4 控制通道可靠性（2026-11-21，基础验机通过，专项待测）

- 生产代码仅修改自建 `main/app/ctrl_client.{h,cc}`；不改上游、分区、业务帧字段或 UI。新增 [ADR-010](../dafeiyu-deskpet-docs-v1/docs/adr/ADR-010-control-channel-owner.md)，说明异步 Stop / SendText、资源上限与验证范围。
- 删除三个 esp_timer 网络回调，固定 `ctrl_owner` 任务统一 Connect/Send/回收；Start/Stop 复用同一个任务和静态队列。网络回调标记代次，旧回调失效；TCP Disconnect 等待接收任务后再销毁 WebSocket，失败握手也清理。
- hello 在 Connect 成功返回后发送；成功前不发送业务/ping。hello 后立即发 ping，此后每 20s；只有当前未确认 ping 的匹配 pong 刷新计时，30s 无有效 pong 释放连接。失败后 1/2/4/8/15/30s 退避，成功重置；底层阻塞连接/发送/回收耗时另计。
- SendText 最多入队 4 条、每条 256 B 含终止符，额外 4 B 代次；入队不等待网络。true 仅表示入队，断线/队满/非法长度返回 false；断线或停止清队列，不把旧操作重放到新连接。UI 对失败/业务确认的反馈仍是独立未修问题。
- `scripts/tests/test_dafeiyu_ctrl_client.py` 编译实际生产客户端并链接真实 cJSON，使用虚拟时钟和网络/FreeRTOS 替身：验证完整封顶退避、hello 首位、旧回调隔离、30s pong 超时、队列上限、发送失败/断线不重放、阻塞 Connect/Send 期间 Stop、快速 Stop→Start、20 次重连后恰好一个活连接/任务/队列。主机日志内存数字是替身值，不能当设备实测。
- 两项自建固件专项测试（控制通道、月历）与后端 92 例通过。额外跑了仓库 112 项主机测试，未全绿：GCC 8 缺 C++20 / ubsan 库、Windows 临时工作目录占用及 CI bash 测试环境问题。默认 Python 日志有 12 项 error 记录；IDF Python + UTF-8 重试仍有 13 项 error 记录，不能算完整主机测试通过。证据 `tools/codex-ctrl-targeted.log` / `tools/codex-ctrl-pytest.log` / `tools/codex-ctrl-host-all.log` / `tools/codex-ctrl-host-idf-python.log`。未为这些平台问题改上游或跳过测试。
- 最终标准构建和 AEC 检查通过（`tools/codex-ctrl-firmware.log`）。app **3,091,152 / 4,128,768 B（74.869%）**，比待办版 +1,920 B；assets **4,293,547 / 8,388,608 B（51.183%）**，无增加。ELF 中 CtrlClient 单例为 `0x1504` = **5,380 B**；用当前 Xtensa 工具链编译 HEAD 旧类布局得 `0x20` = 32 B（`tools/codex-ctrl-static-baseline.log`），静态 RAM 增量 **5,348 B**，在批准的 5–6 KiB 范围。动态网络 heap 与最低栈余量仍待真机。
- 待真机：刷写后看 `owner started / connecting / hello sent / released / retry in`；hello 后应有后端全量快照。重启后端再恢复至少 5 次，比较 `internal_free / internal_largest / stack_min`（字节）是否持续下降；同时验证 KEY、勾选与语音新增后状态保留。所有硬件操作由负责人执行，抓串口前先关闭 COM3 monitor。
- 本轮排障：用户待办版日志同时出现 OTA/控制通道连接 `192.168.6.191:8000` 失败（native=113）。电脑 `netsh wlan show interfaces` 实测 disconnected，但后端 `0.0.0.0:8000` LISTENING 且本机 health 正常。重连已保存的 `HUST_USELESS` 配置后，WLAN 恢复 `192.168.6.191`、health 设备在线数 1，后端已记录 `todos=12/12` 与多条 `todo.set → pushed ui.todo`；原因是电脑 WiFi 掉线，不能归因于固件待办修改。电脑保存的配置名没有 `_2.4G` 后缀，设备 SSID 为 `HUST_USELESS_2.4G`，两者实测可达同一后端。没有抓取串口或替负责人做硬件操作。

### 7.5 手动 PTT 策略（2026-11-21，用户基础验机通过，专项待测）

- 用户确认当前固件无明显问题后，按第 7 节推进 PTT；[具体方案](ptt-policy-proposal.md) 获负责人回复“同意，先做好按键说话”后实施，决定见 ADR-011。
- 审计纠正原描述：旧 KEY 的 StartListening 明确用 manual；旧 BOOT ToggleChatState 与启用的 AFE 唤醒词才使用 AEC 对应的 realtime 默认模式。后端没有 realtime 断句，只在 listen stop 时启动流水线。本轮新固件关闭后两条日常入口。
- 新增只读审计 `tools/audit_ptt_release.py`：提取实际 Application 的 Start/Stop 事件处理、延后建连和 SetListeningMode 方法进行编译，确认主事件循环的 START→STOP→SCHEDULE 顺序。模拟主循环忙时按下/松开请求同时到达，输出 `state=listening stop_messages=0 reproduced=yes`（`tools/codex-ptt-release-audit.log`）。该源代码路径证明确有取消缺口，尚未制造硬件慢网做专项测量。
- 实现：Application 新增独立 PTT 事件与 Start/Stop/CancelPttListening 接口，保留原自动 API；PttRequest 原子字记录按压代次和期望状态。主循环调度时、建连前后、发送 listen start 前后核对请求；过期结果统一清理，空连接/处理器失败不报告录音，不提交识别。正常录音松键走 listen stop；BOOT 取消走 abort/关闭音频连接。
- 控制器复用原 20ms 轮询与 40ms 去抖；上电 3 秒保护且需先松键，300ms 请求录音。60 秒从 PttStartedAtMs 实际开麦时刻算，时间回绕安全；到点发停止请求，该次长按被消费，松键重按才可恢复。拒绝/失败/BOOT 取消同样不在持续长按中反复重试。不新增任务/音频缓存，停止处理延迟仍受主循环和网络影响。
- 本板 BOOT 短按只停止/取消，原 starting 配网分支和双击 AEC 调试保留；配置关闭唤醒词/唤醒音频上传，设备 AEC 保留。Application 对唤醒禁用配置也加运行入口保护。上游改动登记 fork #6–8；UI v2.7、ADR-003/005/011、产品/技术说明已同步。
- 主机验证：`test_dafeiyu_ptt.py` 的两项测试分别编译提取的真实 Application 方法和完整真实 PttController，加真实 PttRequest；覆盖慢连接松键、快速重按、开麦前/期间取消、连接/处理器失败、播报打断、激活期拒绝、去抖/启动保护/300ms、60 秒/回绕/超时后重按。含控制通道/月历共 4 项自建专项通过；后端 92 例全绿。日志 `tools/codex-ptt-targeted.log` / `tools/codex-ptt-pytest.log`。完整主机测试 114 项仍有此前 12 项 Windows/旧 GCC 环境错误（`tools/codex-ptt-host-all.log`），未报全绿。
- 最终标准构建、AEC 与 PTT 配置检查通过（`tools/codex-ptt-firmware.log`）；app **3,092,448 / 4,128,768 B（74.900%）**，比控制通道版 +1,296 B；assets **4,002,426 / 8,388,608 B（47.713%）**，禁用唤醒模型后减少 **291,121 B**，未增加 UI 素材。ELF 中 Application 单例 `0xe80→0xe90`（+16 B），PttController `0x20→0x28`（+8 B），合计净增 **24 B 静态 RAM**，不代表动态 heap 或任务栈实测；前后证据为 `tools/codex-ptt-static-before.log` / `tools/codex-ptt-static-after.log`。
- 按 fork-patches 的隔离原则提交本轮三处上游改动：`50c5294`（应用 PTT + 自建控制器/测试）、`9b5f60e`（本板 BOOT）、`33bc62e`（本板禁用唤醒）。固件 HEAD **33bc62ea60e65972acf0a999bc34f98ae5e22acd**。此前月历/待办/控制通道的工作区修改仍保留，未混入上述提交，也未推送远端。
- 真机由负责人执行：`idf.py -p COM3 flash monitor`；确认普通一句话、播报中再次按住、建连尚未完成就松开、BOOT 停止、60 秒持续按住后不会重触发。关键词 `PTT requested/connecting/listening/released/cancelled`、`KEY timed_out`；后端仍为 listen start(mode=manual)→stop→pipeline。未额外抓 COM3，配置检查为 `python scripts/check_aec.py` 与 `python scripts/check_ptt.py`。
- ADR-003 的通道预热/首字缓冲、滑动取消、维护/BOOT 兜底尚未完成，不能因 PTT 基础收敛就标记全部验收。
- 用户烧录本版后反馈“没啥问题，继续推进。是不是该写写后端了？”，基础验机通过；尚无本轮慢连接/60 秒专项串口记录。接下来转后端，五项隔离复现、业务未闭环及建议顺序见 [后端审计](backend-audit-2026-11-21.md)。

---

### 7.6 后端正确性（2026-11-21，软件回归通过，待语音验机）

- 负责人批准“同意，先修后端正确性”后实施。修复前后同脚本证据见 [审计记录](backend-audit-2026-11-21.md)，不调用真实模型、不向业务库添加测试数据。
- 业务判定：完成待办优先唯一完整标题，否则唯一字面子串；无匹配/歧义不修改，成功文案使用实际数据库标题。alarm_set 明确未接通、不写待办；语音 SQL 统计全部未完成，只读最多 3 个标题，不变更排序或清理策略（ADR-013）。
- 会话机制：一轮 stop 只提交一次；Opus 列表转移给独立轮次，不复制音频；每轮新取消位。start/abort/断线都取消并等待旧流水线，录音状态外的音频忽略，保留 1000 包上限、无等待队列（ADR-012）。已提交写入不会因取消自动撤销；同步处理期间的取消仍要等到异步等待点。
- 后端 **123 例**（原 92 + 新增 31）全绿；包括真实流水线重复 stop 只写一次、ASR/意图/TTS 取消、三类断线出口与连接处理器取消传播。日志 `tools/codex-backend-correctness-pytest.log`。UI 契约 v2.8；没有改上游固件或分区，fork-patches 无新增。
- 本轮固件标准构建及 AEC/PTT 检查通过；app **3,092,448 / 4,128,768 B（74.900%）**，assets **4,002,426 / 8,388,608 B（47.713%）**，与上一版相同，设备 RAM 无增加。日志 `tools/codex-backend-correctness-firmware.log`。固件 HEAD `33bc62ea60e65972acf0a999bc34f98ae5e22acd`，现有自建 UI/控制通道未提交改动仍保留。
- 只需重启后端加载本批代码，无需为本批重刷固件。运行日志 `tools/codex-backend-correctness.log` / `tools/codex-backend-correctness.err.log`，重启会让控制通道短暂重连。
- 负责人语音验收：不存在的标题“某某完成了”不改变其他条目；有重复/相似标题时拒绝歧义，完整唯一标题能完成；查询数量与真实未完成数一致；设置闹钟明确说暂不支持且待办不新增；连续两轮 KEY 录音/BOOT 取消后继续录音，语音内容不串轮。后台查看 `todo completion rejected`、`todo completed by voice`、`listen start/stop round=`、`pipeline cancelled round=`。不要为了验收在真实数据库批量灌入测试任务。
- 尚未接通：语音天气/日程、数据变更主动推送、真正闹钟、确认卡/撤销期限、设备控制、勾选发送失败反馈、电源与维护等；见审计，不把这批修复描述成后端全部完成。

### 7.7 Flash 对话大脑（2026-11-21，基础验机通过）

- 负责人认为优先级是 AI 能力，并选择“功能都交给 flash”，不引入额外 Hermes。现使用 `DESKPET_DEEPSEEK_MODEL=deepseek-flash` 默认配置；分类与回答均为同一个模型，ASR/TTS 保持原接口。旧 deepseek-chat 硬编码、hermes_task 枚举和拒答占位分支已移除，ADR-014 / UI v2.9 / 产品技术文档同步。
- 分类关闭思考，指定 parse_intent，最多 512 token/20 秒；普通问答另走正式回答、开启 Flash high 思考，最多 4096 token/30 秒，只读最终 content。知识/计算/分析/写作/代码不会因复杂而被分给空代理；不再将分类器的短确认当答案。单轮最多两次模型调用，无模型重试或自动代理循环。
- `backend/app/conversation.py`：每设备最近 6 个完整 user/assistant 轮次，合计≤6000 字符，距最后成功轮次闲置 10 分钟后过期；后端最多 16 设备，按最近成功写入淘汰。内存≤96,000 保留字符加对象开销，不写 SQLite、重启即清空。分类与回答读取同一历史快照，跨音频 WS 连接仍可追问；错误、取消、下行 0 包的轮次不记忆，记忆中的确认不能代替当前业务库。
- 单次识别文字上限 2000 字，过长拒绝而非截断后写库；回答通常 150–250 字，硬上限 400 字并尽量按句末截断；只存实际下发的回复，不保存内部思考。当前仍是整段 TTS/Opus 编码再下发，首句等待不是流式；设备录音/红点/页面/缓存均未增加。
- 完整后端 **160 例**（本批新增 37）通过，覆盖上下文隔离/容量/过期/总设备数、请求参数、坏响应/限流/超时/截断、推理阶段取消、不重放旧待办、朗读格式及业务/模型/音频失败不进历史。日志 `tools/codex-flash-pytest.log`；真实接口脚本 `tools/check_flash_brain.py` 使用 4 次模型调用验证代码问题→chitchat、买牛奶→todo_add、书架题 9/6→追问7/8，耗时约 **7.8 秒**，日志 `tools/codex-flash-live-final.log`。合成题目不碰业务库或硬件，不能代替完整能力评测。
- 标准固件构建、AEC/PTT 配置检查通过，日志 `tools/codex-flash-firmware.log`。app **3,092,448 / 4,128,768 B（74.900%）**，assets **4,002,426 / 8,388,608 B（47.713%）**；与上一版相同，固件 HEAD 仍为 `33bc62ea60e65972acf0a999bc34f98ae5e22acd`。没有修改固件、上游、分区或 fork-patches。
- 后端重启后生效，无需刷机；日志 `tools/codex-flash-backend.log` / `tools/codex-flash-backend.err.log`，启动应显示 `llm config: model=deepseek-flash`。硬件验收由负责人操作：问一道推理/解释题，再只说“为什么/举个例子”；知识/代码问题能正常回答；连续录音与 BOOT 打断仍能恢复，待办新增/完成规则不退化。抓串口前仍须先关闭 COM3 monitor。
- 能思考不等于能联网/执行：本轮对话未开放搜索、浏览网页、代码运行或外部服务，不得谎报已执行。语音天气/日程、推送、闹钟、控制等既有缺口仍单独待办；复杂外部工作若以后需要，先接真实工具，不默认再加代理。

### 7.8 局域网助手管理页（2026-11-22，已启用，待负责人个性化验机）

- 用户对 Flash 反馈“还可以”，转而要求可编辑 Prompt/声音与能力，确认“先做轻量管理页”；按 ADR-015 实现，UI 规格 v2.10。操作、字段、API 与限制见 [管理页手册](manage-ui.md)。
- FastAPI `/manage` + 原生 HTML/CSS/JS，不加框架/前端服务、CDN或常驻任务。每设备名称/≤2000 字符 Prompt、stella/tide、正式回答思考、80–400 字上限、语音待办读/写权限；屏幕勾选与按键不变，业务校验不由人设覆盖。
- 新表 assistant_profiles 保存冻结配置与 revision，最多 16 台。管理页 GET/PUT/恢复/清记忆带独立口令与版本，旧页面写入返回 409；保存与清记忆同步递增版本并清历史。轮次开始取配置/历史快照，当前轮保持原人设与声音，后续轮生效；旧任务结束核对版本，不恢复已清空历史。
- 管理口令不复用设备 token：`DESKPET_ADMIN_TOKEN`，或首次自动生成到数据库目录 `manage-token.txt`。不把口令打印日志、放 HTML、返回 API 或写浏览器存储；根 `.gitignore` 忽略 .env、数据、venv 和 QA 浏览器目录。页面 CSP 仅同源，API 无口令 401、跨 Origin 403、no-store。
- 试听只用浏览器播放、不落盘、不发设备、不改配置；≤80 字符、全局一次一条不排队、20 秒超时、流式接收≤2 MiB WAV，失败明确显示。官方两种音色不支持用户声线克隆/语速设置，本版不提供假开关。
- 后端 **195 例**（本批 +35）通过；包括严格校验、口令、设备隔离/容量、并发版本冲突、Prompt/声音/长度/权限、旧轮快照/失效记忆、试听失败/并发/超时回收。日志 `tools/codex-manage-pytest.log`。Node 检查前端语法通过。
- 复用已有 Edge，在独立临时库/假 WAV 的回环服务上自动执行错误口令/登录、加载、保存、音色试听、清记忆、恢复默认、刷新重新登录。桌面与 390px 手机无横向溢出、JavaScript 异常 0；`tools/codex-manage-browser.log` / `manage-desktop.png` / `manage-mobile.png`。没有用浏览器 QA 向业务库灌测试数据或假称验证真实音色；QA 结束关闭该测试服务与专用浏览器。
- 标准固件构建与 AEC/PTT 检查通过，`tools/codex-manage-firmware.log`；app **3,092,448 / 4,128,768 B（74.900%）**、assets **4,002,426 / 8,388,608 B（47.713%）**，均不增加，HEAD 仍 `33bc62ea60e65972acf0a999bc34f98ae5e22acd`。无固件/分区/上游修改，fork-patches 无新增。
- 后端重启后可访问，本机 `http://127.0.0.1:8000/manage`，局域网使用 PC 当前 IP；运行日志 `tools/codex-manage-backend.log/.err.log`。根目录复制口令：`Get-Content -Raw backend\data\manage-token.txt | Set-Clipboard`，粘贴登录；无需烧录。真实两种音色试听 API 核对记录于 `tools/codex-manage-live-preview.log`。
- 负责人验收：选择实际设备，改名字/Prompt/声音并保存，KEY 下一轮确认；关闭语音待办修改后不写库，屏幕仍可勾选；清记忆后追问不再带旧上下文。声音实际听感、手机真机访问仍由负责人确认，浏览器/接口结果不替代硬件结论。
- 11-22 额度恢复后完成部署收尾：正式后端健康检查通过，`/manage` HTTP 200，无口令管理 API 401，有口令清单 200；设备已重新上线。真实 stella/tide 试听分别返回 126,764 / 121,004 B WAV，实际 PCM 时长 2.64 / 2.52 秒，Edge 解码时长一致；未改用户配置或业务数据。配置门禁补验日志为 `tools/codex-manage-config-check.log`。临时 QA 后端（8011）和专用无头 Edge（9237）均已关闭，仅保留正式后端 8000。

### 7.9 真实数据、相关变更推送与控制拒绝（2026-11-22）

- 负责人批准“按此方案接真实数据并修假成功”；新增 ADR-016，UI v2.11、内部工具字段/技术文档同步。仅后端，无固件/上游/分区更改。
- `llm.Intent` 新增 query_date/query_scope/location；查询不再套用写入 when 的过去时间 +1 天规则，兼容旧 when 转本地日期。多日/不明确范围要求指定一天。真实分类冒烟证实“昨天日程”保持昨天、“本周”标 unsupported、“下雨原理”仍走普通聊天。
- `queries.py` 读取武汉今明天气、精确匹配日期；其他城市/日期不代查，旧数据先说明更新时间，无缓存/缺字段明确失败。日程同事务完整计数、只取 3 条、单条标题 18 字；含跨日重叠、排除零点已结束记录，RRULE 未展开需提示。结果固定短句，无第二次回答模型，仍沿用本轮音色/回答长度。
- `updates.py` 复用已有任务/控制通道：天气刷新串行，只有内容/stale 变化才推 ui.weather（常驻 32 B 摘要与一个锁）；每日清理有删除推 ui.todo/ui.prompt，ICS 新增推当前月 ui.calendar/ui.prompt。离线不排队，重连快照不变；`data update ... sent=True/False` 是发送证据，不等同屏幕已更新。
- `_dispatch(control)` 删除假 toast/“好”，明确说明语音亮度/音量/切页尚未接通且这次没有执行。闹钟及撤销未闭环状态不变。天气/日程不通过人设改写数据。
- 后端 **232 例全绿**（本批新增 37），日志 `tools/codex-real-data-pytest.log`；专项 `tools/codex-real-data-targeted.log`。覆盖精确日期、设备隔离、跨日/重复、旧数据/缺数据、完整计数/上限、去重/stale 转换、取消锁回收、HTTP/ICS/每日清理真实推送路径。所有单测隔离数据库/禁止外网，不污染业务库。
- 真实接口脚本 `tools/check_real_queries.py` 使用 6 次公开合成问题 Flash 分类 + 一次天气源读取，全部通过，日志 `tools/codex-real-data-live.log`。不写业务库、不连接设备、不调用 ASR/TTS，不当作真机验收。
- 标准固件构建及 AEC/PTT 门禁通过，日志 `tools/codex-real-data-firmware.log`；app **3,092,448 / 4,128,768 B（74.900%）**，assets **4,002,426 / 8,388,608 B（47.713%）**，均无增加；HEAD `33bc62ea60e65972acf0a999bc34f98ae5e22acd`。首次构建命令因 PowerShell 将上游 stderr 警告当作终止错误而提前结束，不计成功；修正命令处理后完整重跑成功。
- 新后端已重启启用，无需烧录；运行日志 `tools/codex-real-data-backend.log/.err.log`。11-22 02:01 设备重连，健康检查 online=1，`/manage` HTTP 200；正常强制刷新天气 HTTP 200、stale=false、首日 2026-11-22，02:01:21 出现 `app.updates: data update ... type=ui.weather sent=True`。仅正常更新天气缓存，没有向业务库添加测试待办/日程；发送成功仍不扩充为屏幕验收通过。
- 负责人验机：KEY 问“今天天气怎么样”“明天天气呢”“北京天气呢”“昨天有什么日程”“把音量调大”；应分别读对应武汉预报、明确不支持北京、保留昨天日期/只报已导入记录、明确未执行音量。日历仍为纯月历，不加事件列表或跳转；不向真实业务库灌验收数据。

### 7.10 语音耗时观测与公开合成基线（2026-11-22）

- 对应产品技术方案 `03-tech-plan.md` §6 的延迟预算与本文件 §7.7 的整段 TTS 遗留。本批完成观测，不把它写成流式播放或首句速度已优化；播放/会话机制仍需负责人拍板。详细实现、日志口径与复测命令见 [耗时手册](voice-latency.md)。
- 接受有效 stop 时记录单调时钟；pipeline 以 ContextVar/trace 隔离每轮，观测 prepare/decode/wav/asr/intent/answer 或 action/tts/encode/downlink。首块是现有 8192 B 迭代器首个非空块；首包只在 send_bytes 成功后记录，不是设备实际出声。没有首包的失败/取消不记作 0ms；finally 记录状态并释放上下文，取消继续传播。新增日志不附加识别文字、回答、人设或凭证，不声称原有日志已全量脱敏。
- 新增 7 例观测回归，专项 **52 例**通过、完整后端 **239 例全绿**。日志 `tools/codex-latency-targeted.log` / `tools/codex-latency-pytest.log`。首次专项发现 stop 时间戳变量放错位置，已修正，原有业务/取消回归全部通过后才部署。
- `tools/measure_voice_latency.py` 仅临时库/假设备、公开合成输入，最多 9 次真实 API 请求。思考关闭样本首包 **9.422 秒**（ASR 2.531 / 分类 1.141 / 回答 1.906 / TTS 3.734）；开启样本首包 **10.235 秒**（2.281 / 1.938 / 2.094 / 3.843）。首块到 TTS 完成间隔为 **2.234 / 1.281 秒**，是下一批可重叠等待的候选空间，非保证收益。结果 `tools/codex-latency-live.log`；不是 P95、真实设备出声或可归因的思考速度比较，不改用户配置或业务数据。
- 标准固件构建与 AEC/PTT 检查通过，`tools/codex-latency-firmware.log`。app **3,092,448 / 4,128,768 B（74.900%）**、assets **4,002,426 / 8,388,608 B（47.713%）**，HEAD `33bc62ea60e65972acf0a999bc34f98ae5e22acd`，均无变化，无上游/分区修改。
- [流式 TTS 方案](tts-streaming-proposal.md) 未实施：负责人已选择“先保留耗时观测，暂不改播放”，后续重新提出再确认。
- 观测代码已重启后端启用，日志 `tools/codex-latency-backend.log/.err.log`；健康检查与 `/manage` HTTP 200。最后核验时 PC WLAN 仍为 192.168.6.191、devices_online=0；没有把本轮记成设备已重连或真机出声验证。下次真实 KEY 请求会自动产生日志，不需烧录或占用 COM3。

### 7.11 完整待办工具与板级 MCP（2026-11-22）

- 对应产品 F-03/F-05/F-06、技术 §5.5/§5.6/T5，负责人批准“按方案实施，先待办再板级控制”。根因证据：旧日志02:21:55把全部清空解析成 todo_done(title=全部待办)，02:21:59实际回复没找到。需求矩阵见 [实施方案](agent-tools-proposal.md)，使用/边界见 [工具手册](agent-tools.md)，决策 ADR-017；产品v1.5、UI v2.12、技术v1.8同步。
- `tool_contracts` 一份15工具schema同时供Flash选择与严格参数验证；`agent_tools` 按会话注入设备、预验整组参数/权限、每轮最多4次执行，无自动代理循环。规划1024token/20秒、普通聊天另一次正式回答，仍最多2次模型请求。结果来自数据库/回执，拒绝模型的预写成功话术；逐项失败/待确认停止后续，前项提交不因取消/TTS失败而回滚。
- `todo_tools` 完成新增、状态/日期/标题/过期筛选、分页计数、改名/截止/取消截止、完成/恢复、单条/筛选/全部删除。全部覆盖后端数据，不限24条。唯一标题优先/唯一字面子串兜底，重复需本页真实序号；同一计划多个序号保持定位，外部变化拒绝。新截止拒绝过去及超过一年，不悄悄顺延；查询日期仍保留真实过去日期。
- 批量删除先播范围/完整条数，60秒内下一轮明确确认；普通好/否定/引用不执行。触发器覆盖所有todos写入，确认绑定版本；重启确认失效。语音撤销最近一次成功修改，5分钟内有效，受影响原行/目标ID与操作同事务保存，最多16台；新增只存新ID，不为单条修改复制整库。后续触摸/清理/其他写入使撤销保守失效；期限内重启可恢复，无多级撤销。内存每设备只留3个ID/小筛选/一项确认，最多16台、5分钟闲置回收，无新后台任务。
- `device_tools` 复用已有音频WS MCP，首次需要时发现工具，只允许状态/音量/亮度；普通聊天不增加握手。音量0–80、亮度10–100、相对默认10，先读当前值，明确成功回执才确认。单连接单在途请求、5秒/次、25秒/操作总期限；回包ID隔离、错误/超时不重试、取消/断线释放Future。没有改固件、上游、分区或设备缓存/任务；fork-patches无新增。
- 完整后端 **294例全绿**（原239，新增55）；`tools/codex-agent-tools-pytest.log`。覆盖超24条清空/原值恢复、筛选/重名/序号、权限/版本/过期/并发/事务回滚、有界日志、语音流水线及TTS失败不丢提交；MCP发现/限幅/迟到/错误/超时/断线/取消、真实接收循环模拟回执。仅隔离库/模拟设备，无业务测试数据或自动调整真机参数。
- 真实Flash公开合成语句 **16/16** 选择符合预期：全部清空、只删完成、全部完成、改名/恢复、确认/撤销、含糊澄清、多条新增、知识解释、音量/亮度与天气等；`tools/check_agent_tools.py` / `tools/codex-agent-tools-live.log`。只选工具不执行业务，不等同语音识别/用户设备验收。
- 标准固件构建通过，`tools/codex-agent-tools-firmware.log`；AEC/PTT补验 `tools/codex-agent-tools-config-check.log` 均OK。app **3,092,448 / 4,128,768 B（74.900%）**、assets **4,002,426 / 8,388,608 B（47.713%）**；HEAD **33bc62ea60e65972acf0a999bc34f98ae5e22acd**，无本批固件源文件修改，现有未提交UI/控制通道工作保留。
- 更新前发现原后端已停止、8000无监听；先SQLite一致性备份至 `backend/data/backups/pre-agent-tools-20261122-114829.db`（quick_check=ok），随后隐藏启动新后端。运行日志 `tools/codex-agent-tools-backend.log/.err.log`；launcher PID24324、server PID12076。健康检查与/manage均200、无口令管理API401；新触发器3个，原有12条待办/1份配置均保留，undo记录0，没有用真实清空或设备设置验证。核验设备在线数0，不记作已重连或真机通过；无需刷机。
- 待负责人KEY验机：真实标题编辑/完成恢复；确实想清空时先听条数再说确认删除、5分钟内撤销并核对原勾选；查当前音量/亮度，再设置40/60看实际效果；BOOT打断后继续录音。无需刷机，不抓COM3。闹钟/计时/页切换/音乐/主题仍拒绝。负责人再次明确：每日04:00清已完成或过期（含未完成过期项）是其要求，保留，不再列作待改缺陷。

### 7.12 计划书复核后的建议顺序（更新至§7.21）

1. 收尾§7.11的真机验收：完整待办确认/撤销与板级MCP；软件通过不直接勾选硬件完成。由负责人操作，可与后续只读设计并行。
2. T10/F-12夜间显示第一阶段已按负责人同意实施，见§7.13/ADR-018。先验纯黑、唤醒、30秒回黑与超过5分钟持续运行；真正light sleep/低电深睡仍待独立方案与实测，功耗目标不能只靠构建宣称。
3. T5剩余/F-21闹钟已实现软件闭环并获准点响铃/首按停止基础确认（§7.14–7.17）；继续验已校时持续供电下断网到点、静音与真实heap/stack等专项，不再重复列为尚未实现。
4. T11后端地址与BOOT长按配网入口已有基础反馈（§7.18–7.19），手机改地址/TLS/首按/忙碌保护逐项待验；Token认证、定制页面、完整OTA与回滚仍须后续具体方案。T13连接回收已修（§7.20），真实PC基线和72小时采样已启动（§7.21）；先核对运行记录，别重复启动或提前勾选通过。观测期间可推进T11鉴权的具体方案，按机制约定确认后再实现，固件OTA随后；主题/音乐/表情补帧继续排后，流式TTS暂缓。

清理规则保持负责人要求。执行可靠性另有待办：当前_cleanup_loop仅等待下一个04:00，停服跨过清理时刻不会补跑。可后续记录清理批次并按最近一次应执行的04:00截止补理，保护该时刻之后新建/完成的条目；这是未实施建议，不能直接变成“开机按当前时间删过期”。不为此默认加回收站、长期归档或额外设备存储。

### 7.13 T10 / F-12 夜间显示第一阶段（2026-11-22，基础验机反馈正常）

- 对应产品§7/F-12、技术§3.7/T10、UI§3.8，负责人同意推进夜间电源优先项。ADR-018细化本阶段范围；产品v1.6、UI v2.13、技术v1.9及PROMPT同步。操作与验收见[夜间显示手册](night-display.md)。
- `app/night_display.h`纯策略+输入原子标记+亮度屏蔽，复用自建UI现有250ms LVGL回调；上海22:30–07:00空闲停显+亮度0，夜间输入/忙碌结束约30秒回黑。07:00不自动点亮，白天手动醒后常亮；无有效时间保持可见。录音请求、非idle应用状态或音频未排空保持可见，配网/升级/错误等安全状态可亮屏。普通ui.*快照不续亮。
- 首个KEY/BOOT/整次触摸只唤醒，持续按住不在中途回黑；松开再按KEY≥300ms才录音，原有PTT/AEC/BOOT取消保持。面板refresh、自建UI秒刷新及FishView动画暂停，输入扫描保留；上游状态/动画任务未全局暂停。不覆写逻辑/NVS亮度，唤醒采用最新用户值；硬件切换失败最多每秒重试并首次警告，不假记成功。
- 本板移除PowerSaveTimer及60秒降亮/300秒PMU关机路径；板级只增加面板/亮度适配与BOOT/触摸消费，登记fork-patches #9。无新任务、定时器、队列、音频或整屏缓存；ELF符号表中NightDisplay协调器静态状态为40 B（不是整机净RAM测量）。未改音频/协议/分区，04:00待办清理不变。
- 自建主机专项8例通过（新夜间4例、实际PTT控制器与Application 2例、既有月历与控制通道各1例），`tools/codex-night-native.log`；覆盖边界/跨午夜/墙钟跳变、忙碌、30秒单调计时、长BOOT、整次触摸、失败重试、最新亮度恢复及首个长KEY不录音。完整后端294例全绿，`tools/codex-night-pytest.log`。没有把控制通道主机替身里的heap/stack数字当真实资源余量。
- 最终标准构建通过：`tools/codex-night-firmware.log`；AEC/PTT检查`tools/codex-night-config-check.log`均OK。app **3,092,560 / 4,128,768 B（74.903%，较前版+112 B）**，assets **4,002,426 / 8,388,608 B（47.713%，无增加）**。自建支持独立提交`20cadd4fccea07a666de29c0b3a4ba7dc5aa7d1a`；板级fork #9独立提交/当前HEAD **d0321fc6828e7e525c69b2f22a72141358d24249**。只暂存本轮UI新增方法/声明，不把既有月历/待办/控制通道工作纳入提交；原工作区改动保留，构建基于完整当前工作区。无烧录、无占用COM3、无操作业务数据。
- 负责人随后反馈“可以，没什么问题，继续”，记基础验机反馈正常；不从笼统反馈推断暗室无残光、30秒/5分钟边界、亮屏延迟/整夜WiFi/耗电量已逐项实测。CPU light sleep、降频、低电深睡、RTC、闹钟与可配置时段没有实现，不宣称T10整体完成或一晚掉电≤12%。下一开发项为T5剩余/F-21闹钟闭环，见§7.14。

### 7.14 F-21 / T5 本地闹钟闭环（2026-11-22，软件完成、待真机）

- 负责人明确批准“按此方案实施闹钟闭环”。对应产品F-21、技术§4.2/§5.3/§5.5/T5、UI§3.5；产品v1.7/UI v2.14/技术v1.10、ADR-019同步。批准方案见[提案](alarm-proposal.md)，使用/实现/边界与上机步骤见[手册](alarms.md)。旧调查日志`tools/codex-alarm-readiness.log`保留为历史，不再把旧审计脚本当新路径通过命令。
- 后端新增6种严格闹钟工具：最多20项（含停用），单次/每天/工作日/周末，增查改删/启停、每页3条/完整计数、60秒批量确认/5分钟单次撤销，与待办共享当前业务域防误确认。旧库21条提交后报错、无效时刻可写、版本/内容分读、无变化涨版本均已修复；写入/版本同事务，完整快照同一读事务，不截断坏旧数据。幂等增`alarm_undo/alarm_results/voice_action_domains`，04:00待办清理保留。
- `alarm.v1`能力门禁及当前socket/版本绑定5秒ACK；设备NVS保存成功才确认，未校时/静音/未送达分开说明。旧固件不假开新闹钟；离线删除/停用仍可能让旧镜像响，不能报保证生效。取消/TTS失败不丢已提交设置。结果回执校验真实发生时刻、每项最近结果幂等保存。
- 自建固定4KiB栈所有者任务，单NVS镜像/20项最新发生标记、响前reserved防重、120秒忙碌补处理/超窗missed；3秒裸Opus铃声/20ms非阻塞逐包、项间500ms。Application主循环令牌授权/结束，独立等待AI回复标记保护松键idle间隙，断网/迟到TTS/过期令牌不抢铃声。音量0仅显示；首个KEY/BOOT/整次触摸停止已到点批次，不兼录音/勾选。复用250ms UI计时器、110px横幅/22与30px字，不加小按钮、详情或页面。
- 后端**326例全绿（本批+32）**：`tools/codex-alarms-pytest-final.log`，包括混合命令闹钟删除确认/后续停执行、合并播报保留设备送达/校时/静音说明、真实ctrl接收循环、ACK/结果落库、容量并发/事务竞态、坏数据/权限/确认/撤销、错误连接/取消/超时、提交后推送异常。自建实际源码主机**9例通过**：`tools/codex-alarms-native-final.log`；完整上游119例仍12个既有Windows/GCC8环境错误，无新增失败，`tools/codex-alarms-host-full-final.log`，不称全绿。真实Flash合成闹钟12/12、原有工具16/16，均只分类、不执行；浏览器权限保存/恢复/桌面手机布局及Node语法通过，日志见手册。
- 最终标准构建`tools/codex-alarms-firmware-final.log`与AEC/PTT检查通过。app **3,101,872/4,128,768 B（75.128%，+9,312 B）**，assets **4,009,384/8,388,608 B（47.796%，+6,958 B）**，铃声6885 B。ESP ELF所有者**7024 B**（包含固定4096 B栈、任务控制块及2264 B镜像）；夜间协调器48 B（+8 B），临时JSON/NVS/音频库峰值和真机heap/stack另测。日志`ready/after_sync/after_ring`可抓真实余量；未触碰COM3/烧录/引脚/分区/audio/或上游protocols/。
- 获批上游补丁#10 Application=`f318632`、#11 CMake=`3aa200f`、#12 main初始化=`e7bf140`分别提交；自建支持=`46f47f1`。当前固件HEAD **e7bf140a5b2516f707f70f24f97ed02f28fd700c**。闹钟依赖的控制所有者已独立归档`fd8a591`，本批ctrl/UI钩子独立提交`05874fe`；原月历/待办及绑定层未提交工作保留。HEAD源码独立标准构建通过，随后按字节恢复原UI并重建完整工作区，两次均退出0（`tools/codex-alarms-head-validation.log`/`codex-alarms-head-firmware.log`）；此前失败仅为系统TEMP写权限，原日志保留，改工作区专用TEMP后通过。最终烧录产物对应恢复后的完整工作区，HEAD单独不包含此前全部月历/24条待办变更。
- 续接时只读检查未发现旧8000监听/uvicorn进程，已重新启动最终实现并健康验证；没有据此推断退出原因。正式库已在线备份`backend/data/backups/pre-alarms-20261122-141758.db`并quick_check通过；重启后端加载新实现，健康/管理200、无口令401，幂等增表通过，真实待办12/闹钟0/配置1保持，无业务测试数据。运行日志`tools/codex-alarms-backend-final.log`/`.err.log`，launcher PID15284（监听子进程需现场查）。隔离QA的8011/9237服务与浏览器已关闭。
- 下一步由负责人`idf.py -p COM3 flash monitor`，说“两分钟后提醒我喝水”确认设备ACK，再在持续供电/已校时下断后端/网络验3秒出声；验KEY/BOOT/触摸首按停止、静音、同时到点与重启/重连防重，抓真实heap/largest/stack_min。声音与断网尚未实际验证，不把播放队列排空当人耳证据。CPU sleep/低电/RTC、贪睡/复杂重复、闹钟管理列表、日程自动提醒均未做，流式TTS继续暂缓；T11配置/OTA与T13长时稳定性后续。

### 7.15 闹钟首次上机启动断言修复（2026-11-22，待复刷）

- 负责人反馈新版循环重启，关闭monitor并允许COM3抓日志。只监听25秒，11次`xTaskCreateStaticPinnedToCore ... xPortCheckValidTCBMem(pxTaskBuffer)`；设备ELF指纹`fac6160c9`匹配本地ELF SHA256。回溯落在`AlarmController::Start():508` → `app_main:45`。证据`tools/codex-alarm-reboot-serial.log`、`codex-alarm-reboot-backtrace.log`；[详细排查](alarm-reboot-2026-11-22.md)。不是据WiFi日志猜测；没有擦NVS或重配网络。
- 根因是自建闹钟State普通new可能位于PSRAM（本板malloc内部阈值1024 B），嵌入的StaticTask_t却必须内部字节可访问RAM；原主机替身未模拟此平台约束。此前软件回归/构建通过不能代替目标内存属性验证，首版不能记真机可用。
- 修复提交/当前HEAD **ce9f0d2cbbbbd9298276b19b08d7b512281444ae**：只改自建alarm_controller与回归，明确INTERNAL|8BIT heap_caps分配+placement new，失败不发布能力、正确析构/释放；保留同一7024 B状态/4KiB栈，不增加任务或缓存。不改上游/分区/配网/业务库，fork仍12条；ADR-019/技术资源约束同步，UI行为无变化。
- 新启动用例执行实际Start、校验内部TCB/完整栈地址、内存/素材/任务创建失败回收和重复Start。修复前确定性触发同样断言（`tools/codex-alarm-internal-repro.log`），修复后自建**10项通过**（`codex-alarm-internal-native.log`），后端**326例全绿**（`codex-alarm-internal-pytest.log`）。最终标准固件构建通过（`tools/codex-alarm-internal-firmware.log`），AEC/PTT检查通过（`codex-alarm-internal-config.log`）。app **3,102,080/4,128,768 B（75.133%，较闹钟首版+208 B）**，assets **4,009,384/8,388,608 B（47.796%，不变）**；ELF状态仍7024 B/镜像2264 B，新ELF SHA256开头`f1f3b5fbf`（`codex-alarm-internal-summary.json`）。首轮乐鑫组件索引HTTP连接中断日志保留为`codex-alarm-internal-build-network-failure.log`，失败没有计为验证通过，按原标准命令重试后成功。
- 复刷后先验启动不再断言且出现`AlarmController: ready`，再验WiFi/IP/控制hello与UI；启动稳定后继续§7.14闹钟实测。新增状态明确占用约7KiB内部RAM，实际heap/largest/stack_min待新日志，不把sizeof当实际heap增量。设备烧录/按键/拔插由负责人操作，COM3抓取已结束释放。

### 7.16 WLAN 恢复与设备时间偏移（2026-11-22，软件修复完成、待新固件验机）

- 负责人复刷后反馈时间`--:--`、大肥鱼无反应、月历缺失。获准只监听COM3，未见新重启断言，设备持续运行但OTA/控制连接`192.168.6.191:8000`均失败；PC WLAN实际断开，后端本机health为200。负责人重连WLAN后设备自动恢复，无复位/重刷/擦库；22:52控制上线、12/12待办及天气/月历快照发送、OTA HTTP200，22:53闹钟镜像ACK `ok=True clock_valid=True`。负责人随后确认三项界面都已恢复。证据`tools/codex-alarm-stall-serial.log`、`codex-alarm-stall-recovered-serial.log`及正式后端日志；COM3已释放。`ce9f0d2`本次已实际运行，启动断言未再出现，不据此推断全部闹钟真机验收通过。
- 同时确认独立时间基准缺陷：上游OTA把UTC+480分钟写入系统时钟，自建夜间代码又加八小时，实际22:52却记录06:52；闹钟调度直接把该系统值当UTC，同样有偏移。实际控制器隔离回放该授时口径，编译成功后触发到点播放断言，`tools/codex-timebase-repro.log`。旧主机测试理想UTC口径遗漏此集成边界。
- 负责人随后确认时间、大肥鱼、月历都已恢复，并明确批准“按最小方案修复”。自建`device_clock.h`区分本地墙钟与真实UTC；UI夜间使用本地分钟，闹钟所有到点/错过/首触批次/校时ACK入口还原UTC。保留上游/协议/NVS格式/分区，无新增常驻状态、任务或缓存；UI v2.15/技术v1.11、ADR-018/019同步。具体证据、实施和验收见[时间基准记录](timebase-proposal.md)。准点闹钟仍待新固件验机。
- 修复前真实OTA口径回归编译成功后分别触发夜间和播放运行断言，`tools/codex-timebase-before-fix.log`；修复后自建**11项通过**（`codex-timebase-native.log`），后端**326例全绿**（`codex-timebase-pytest.log`）。新集成执行实际UI夜间回调/控制器，覆盖未授时、14:30/22:30/07:00、跨月/跨年、相对单次、工作日/周末、120秒补响和121秒错过，以及真实UTC结果回执。原TCB/栈地址与失败回收回归保留。没有重复扩跑已知12项环境失败的完整上游套件，边界仍见§7.14。
- 最终标准构建成功，`tools/codex-timebase-firmware.log`；AEC/PTT门禁通过，`codex-timebase-config-size.log`。app **3,102,080/4,128,768 B（75.133%，不变）**，assets **4,009,384/8,388,608 B（47.796%，不变）**；ELF所有者仍**7024 B**/镜像2264 B（`codex-timebase-elf.log`），真实内部heap/stack余量待上机。新ELF SHA256 **599913140734ebb84d328e283cda91c1270ce20306816c5ad26dd1cb092de939**，见`codex-timebase-summary.json`。
- 独立提交/当前HEAD **925e68bcf8c112d393a4f83d6569730d9b429825**；只纳入时间修复及相关回归，原月历/24条待办与绑定层未提交工作保留，UI精确暂存未覆盖工作区。构建产物对应完整工作区；不宣称HEAD单独包含此前未提交UI。未操作业务数据/新增测试闹钟/重启服务或烧录设备，fork仍12处。下一步负责人在已加载环境的firmware目录运行`idf.py -p COM3 flash monitor`，先验夜间日志与上海时间一致，再说“两分钟后提醒我喝水”验3秒响铃/首按停止，随后验已校时持续供电下断网到点。

### 7.17 续接与下一步T11（2026-11-26）

- 负责人对`925e68b`“两分钟后提醒我喝水”是否准点响铃、首次按键能否停止的问题答复“已验证正常”，记基础真机通过。没有据此扩充为断网到点、静音、KEY/BOOT/触摸逐项、夜间时段和heap/stack均已实测；专项继续保留。
- 当前HEAD仍`925e68bcf8c112d393a4f83d6569730d9b429825`，原UI/月历/待办未提交工作保持。续接标准固件构建、AEC/PTT检查通过，后端**326例全绿**、自建**11项通过**，日志`tools/codex-resume-20261126-{firmware,config-size,pytest,native}.log`。app **3,102,080/4,128,768 B（75.133%）**，assets **4,009,384/8,388,608 B（47.796%）**，体积不变。
- 只读检查时8000未监听、PC WLAN断开；负责人重连后已connected至HUST_USELESS。恢复后端前一致性备份`backend/data/backups/pre-resume-20261126-24960251.db`，quick_check=ok，当时真实待办1/闹钟0。隐藏启动当前实现，launcher18840/监听子进程11700，健康HTTP200；日志`tools/codex-resume-20261126-backend.log/.err.log`。PID须现场核对，不猜测旧服务退出原因，没有新增业务测试数据。
- 负责人已关闭monitor并允许监听；实际系统无COM3，`serial.tools.list_ports`显示无串口，监听以FileNotFoundError退出。证据`tools/codex-resume-20261126-serial.log`。本机健康查询在线设备0；不能推断设备重启、坏线或固件错误，也没有复位/烧写/拔插。后续串口与离线闹钟专项待设备可连接时继续。
- 随后设备已自动恢复：后端10:01:50收到OTA引导，10:02:10控制hello含`alarm.v1`、快照待办1/1和闹钟0/v6；设备ACK `ok=True clock_valid=True volume=70`，再次查询在线数1。PC WLAN地址仍192.168.6.191，证据见本轮后端日志。天气快照当时stale=True，不据此声称天气源已更新；串口仍无新证据，heap/stack保持待测。
- 按§7.12转向T11只读核对，发现上游现有AP高级设置已支持保存`wifi/ota_url`，但自建控制URI仍使用编译常量，`CurrentOtaUrl`也误报缺省值。假NVS编译实际配置代码及实际URI函数，保存`.99:9000`却报告/连接`.191:8000`，见`tools/codex-t11-config-audit.log`。最小方案为复用原配网页、统一后端origin、保存后重启、无新任务HTTP服务，具体见[方案](network-config-proposal.md)，按§10等待负责人确认，尚未修改运行代码。T11完整OTA、Token和维护菜单仍未交付。

### 7.18 T11 / F-10 后端地址配置第一阶段（2026-11-26，软件完成、待真机）

- 负责人明确批准“按最小方案实施”，对应产品F-10/技术§3.8/T11/UI§3.12；ADR-020确认，产品v1.8/UI v2.16/技术v1.12/PROMPT与入口同步。方案见[记录](network-config-proposal.md)，负责人操作及错误恢复见[说明](network-config.md)。不把此阶段当成T11完整OTA交付。
- 隔离旧实现实际配置/控制URI复现保存`.99:9000`却报告/连接`.191:8000`，`tools/codex-t11-config-audit.log`。现自建`backend_url.h`复用原WiFi/HTTP解析库、严格ASCII≤255 B及固定`/xiaozhi/ota/`，拒绝userinfo/query/fragment/错误端口等；`backend_config`诊断返回真实选用值，控制从相同origin派生WS/WSS，音频继续取该引导服务响应。配置启动加载，页面保存后须重启；不做运行中热切换。
- 仅空配置及精确已知旧官方缺省迁移，用户有效自定义值不覆盖；错误保存值保留于NVS、控制零socket不回退旧IP。日志不打印无效URL内容；超长无效值不缓存。仍采用原Settings的NVS提交/失败语义。官方调试模式停用自建控制；Token仍无客户端配置闭环，不宣称完整认证已支持。
- 完整后端**326例全绿**（`tools/codex-network-config-pytest.log`）；自建**18项通过、无跳过**（`codex-network-config-native.log`），新增6项配置分组和实际控制所有者无效配置零分配。覆盖IP/域名/HTTP(S)/IPv6语法、1/65535及非法端口、255/256长度、精确迁移/不覆盖相似域名、重启保留、保存未重启不切换、无效输入/设备ID、官方模式与错误编译缺省；原重连/心跳/队列、PTT、夜间和闹钟回归保留。原完整上游套件12项环境失败边界仍见§7.14，未重复扩跑。
- 标准构建成功（`tools/codex-network-config-firmware.log`），AEC/PTT检查通过（`codex-network-config-size.log`）。app **3,102,960/4,128,768 B（75.155%，+880 B）**；assets **4,009,384/8,388,608 B（47.796%，不变）**。ELF两份地址对象各24 B，新增静态对象24 B（`codex-network-config-elf.log`）；字符串动态内存和分配器/临时开销须另测，不把静态24 B当作总RAM增量。有效地址缓存有界、常驻目标≤1KiB，无新任务、队列或HTTP服务；控制4KiB栈/4×256 B队列保持。
- 独立提交/当前HEAD **4db1d829119a06fc1cbb5180d57c0fdb9da0d1ca**，只提交本批自建代码与回归。原UI/月历/待办及绑定层未提交改动保留，构建对应完整工作区；fork仍12处，无上游/托管组件/分区变更，无业务数据操作或烧录。ELF SHA256 **810c6706fb4745e451c58eaba5c8d29ed743de8dfbf82726514cc785137e8a7b**，元数据`tools/codex-network-config-summary.json`。
- 后端无需因本批重启，继续使用§7.17恢复的服务。下一步负责人接回USB串口后，在已加载环境的firmware目录执行`idf.py -p COM3 flash monitor`；进入原热点高级设置保存真实可用地址并重启，核对bootstrap/control同源与后端OTA/hello，再验普通对话/UI更新及重启保持。手机配网≤3分钟、实际改地址/TLS/heap栈仍待真机；Token、定制网页、正常运行维护菜单、在线升级/回滚没有交付。04:00清理与暂缓流式TTS保持。

### 7.19 T11 / F-09/F-10 BOOT长按配网入口（2026-11-26，软件完成、待真机）

- 后续基础反馈：负责人对本版回复“没什么问题，请你继续”，记无明显问题的基础反馈。没有逐项操作或串口证据，不扩充为手机改地址/TLS、夜间/闹钟首按、忙碌保护及资源专项已验。

- 负责人对地址版回复“应该没什么问题，继续做”，仅记基础反馈，没有新增手机改地址/TLS逐项证据。随后明确批准[长按方案](provisioning-entry-proposal.md)“按此方案实施”。本批实现技术§3.6/§3.8/T11、产品F-09/F-10、UI§3.9/§3.12；产品v1.9/UI v2.17/技术v1.13、PROMPT与ADR-021同步，完整维护菜单仍规划中。
- 正常亮屏空闲BOOT≥3秒请求原配网；自建`boot_provisioning.h`保留整次唤醒/停铃消费，不将双击的第二次down当作新业务手势。按下时捕获idle/无PTT请求/无AI等待/无本地闹钟/音频排空资格，忙碌转空闲不误入；长按提交Application主循环后再次检查，短按停止与双击AEC/KEY保持。没有新设备页、常驻任务、计时器、音频缓存、引脚或NVS键。
- 公共`WifiBoard::EnterWifiConfigMode`改为bool受理结果（不代表AP就绪），原子在途位限制临时任务；分配失败不重置协议、不提示已进入，释放在途位后可重试；成功才ResetProtocol，沿用原4096 B栈/1秒延迟和AP生命周期。其他板原忽略返回值的调用兼容；本板既有MCP配网返回真实受理值，不新增语音配网工具。
- 后端**326例全绿**（`tools/codex-provisioning-entry-pytest.log`）；自建**20项全通过、无跳过**（`codex-provisioning-entry-native.log`）。新增两组编译运行实际板级回调/实际公共方法，覆盖3秒阈值接线、首按/停铃消费、忙碌转空闲、主循环复核、短按/双击、重复长按/请求、任务申请失败与重试、原启动入口及其他板现有调用状态。完整主机**130项、12项既有环境错误，无新增失败**（`codex-provisioning-entry-host.log`），仍为Windows脚本/git工具及GCC8不支持旧上游测试代码等边界，不能记作全套全绿。
- S3标准构建成功（`tools/codex-provisioning-entry-firmware.log`），AEC/PTT门禁通过。app **3,103,792/4,128,768 B（75.175%，+832 B）**，assets **4,009,384/8,388,608 B（47.796%，不变）**。目标ELF新策略3 B、原子位1 B，替换原1 B板级位，净增字段3 B；具体类大小WifiBoard52 B、本板180 B（`codex-provisioning-entry-elf.log`及`layout.log`），不把字段大小当作系统/分配器峰值。原临时4KiB栈仍在配网期间使用，真实heap/stack和手机耗时待验。
- 公共板另在隔离工作区检查ESP32-C3 Wi-Fi代表板`surfer-c3-1.14tft`：本次公共WifiBoard实际交叉编译成功，RISC-V对象证据`tools/codex-provisioning-entry-c3-common.log`；整板未成功，既有自建SD用了C3不存在的GPIO41/SPI3，字体未开启对应binfont配置。仅在隔离目录撤销本补丁、用原HEAD重编这两文件，同样复现全部错误（`codex-provisioning-entry-c3-toolchain.log`及`c3-baseline.log`），不作为本批回归或完整多板支持；未改引脚或移植其他板。首轮工具PATH缺RISC-V已通过本次环境补入已安装工具修正。S3当前build目录/配置始终保留；隔离目录在保存证据后清理，不长期占用额外构建容量。
- 自建支持`177d905149ef26371e2fe4a0873f6688c6fa12ae`；公共补丁#13 `11b076fafc5c4d7af140865060e7379a138626e5`；板级补丁#14/当前HEAD **d603685ee4c6367aa7610413cf252e09fdc18d25**，各独立提交、fork累计14条。原UI/月历/24条待办及绑定层未提交工作保留，最终构建对应完整工作区，HEAD不单独代表原UI全部成果。ELF SHA256 **7ce98c5535b98840e7bbca21eb3c976fa62089d550296abab08049fb7266b639**。
- 操作见[配网说明](network-config.md)：负责人在已加载环境的firmware目录执行`idf.py -p COM3 flash monitor`；亮屏空闲长按BOOT3秒，手机连Xiaozhi热点访问192.168.4.1，**先高级选项保存自定义OTA地址，再Wi-Fi配置连接**，随后负责人重启。验夜间/停铃首按只唤醒/停止、松开重按才配网，录音/AI等待/播报长按不配网，返回后KEY语音/短按取消正常。不烧录、不复位设备，不操作真实业务库，后端无需重启。Token/定制网页/完整维护菜单/固件OTA回滚仍未交付；04:00清理和暂缓流式TTS保持。

### 7.20 T13 / 技术§5.1、§10 后端SQLite连接收尾（2026-11-26，已验证并部署）

- 顺着负责人对性能/容量的要求，先处理既有后端审计“with连接只提交事务、不close”的明确缺陷，不增加新功能或硬件开销。实现记录见[SQLite生命周期](sqlite-lifecycle.md)。这是兑现已有调用方close责任，保留原事务/表结构/协议/UI/04:00清理语义，不新增ADR；技术v1.14、入口/架构/审计同步，UI仍v2.17、决策仍21条。
- `backend/app/db.py`初始化与`todos.py`的9条旧路径使用`with closing(connect()) as conn, conn`，先提交或回滚再关闭；PRAGMA初始化失败先close再抛原异常。现有日程/闹钟/工具/天气/配置已显式closing，不改写。不新增连接池、任务、缓存、模型调用或运行期资源计数器。
- 新`backend/tests/test_db_lifecycle.py`使用真实临时SQLite、追踪Connection子类并保留引用。修复前**15项全部失败**（`tools/codex-sqlite-lifecycle-before.log`），禁GC的160次读取结束**160存留/峰值160**；修复后**15项通过**（`tools/codex-sqlite-lifecycle-after.log`），同样条件**0存留/峰值1**。覆盖建表/9路径/缺失事项/SQL与两种PRAGMA失败，及提交时延迟外键失败：待办状态、额外写入和版本触发器都回滚，成功写入对新连接可见。不是线上实测句柄曲线，不能直接推成真实进程节省160句柄或整个服务无泄漏。
- 完整后端**341例通过**（`tools/codex-sqlite-lifecycle-pytest.log`）。固件源码无变更，仍完成S3标准构建（`codex-sqlite-lifecycle-firmware.log`）及AEC/PTT门禁。app **3,103,792/4,128,768 B（75.175%，不变）**，assets **4,009,384/8,388,608 B（47.796%，不变）**；ELF SHA256仍**7ce98c5535b98840e7bbca21eb3c976fa62089d550296abab08049fb7266b639**。HEAD仍**d603685ee4c6367aa7610413cf252e09fdc18d25**，fork仍14处，原UI/月历/待办工作区保留。无需重复已知环境失败套件或C3检查，本批未改固件；无需重新烧录。
- 部署前只读确认旧服务11700/父18840确为本工作区虚拟环境uvicorn，health正常/在线1。SQLite在线一致性备份`backend/data/backups/pre-sqlite-lifecycle-20261126-b3063eb1.db`，quick_check=ok，待办1/闹钟0/配置1（`tools/codex-sqlite-lifecycle-backup.json`）。隐藏重启新launcher**27128**/监听子进程**33844**，health正常/设备在线1，启动日志`codex-sqlite-lifecycle-backend.log/.err.log`，PID仅为本轮记录、后续须现场核对。11:18:53控制hello后快照**todos=1/1 open=1、alarms=0 v6、weather_stale=False**，11:18:54镜像ACK **ok=True clock_valid=True volume=70**；没有发送测试语音/写假事项/操作硬件或串口。
- 下一步仍是真实后端RSS/句柄与设备heap/stack的长时/断线专项，**72小时稳定性没有完成**。T11 Token认证、完整固件OTA/回滚须另出可审阅方案确认；停服跨04:00补清理仍未实施，04:00删除已完成或过期（含未完成）的原规则不变。流式TTS继续暂缓。

### 7.21 T13 / 技术§10 真实后端资源采样（2026-11-26，工具完成、72小时进行中）

- 接着负责人“继续，接下来做什么”，实现T13后端RSS/句柄真实曲线的采样入口。仅新增`tools/observe_backend.py`及`backend/tests/test_backend_observer.py`，不修改后端生产服务或固件；不占串口、读写业务库、触发语音或模型、不加依赖。技术v1.15/入口/架构和[操作手册](backend-observation.md)同步，UI仍v2.17、ADR仍21/fork仍14，不改变协议/机制。
- 标准库通过Windows API读取IPv4监听所属PID、创建时间、工作集/私有提交量/句柄/累计CPU，并只GET本机已有health，禁用代理、白名单响应字段。采样前后PID复核，PID复用也按创建时间分段；错误记固定码/缺失指标、不记假0；单调时钟漏槽保留且不突发补采。每次句柄finally关闭，JSONL逐条flush；默认600秒/72h，最多5000点/8MiB文件，常量规模状态，无内存历史列表。正常默认输出约0.2MB。summary固定`verdict=not_assessed`，不自动判无泄漏。
- **实际发现服务停了**：首轮20:48:46–20:49:46的7点均no_listener，`tools/codex-backend-observer-baseline.jsonl`，工具退出1；同时系统8000无监听、旧进程不存在、health失败。旧stderr最后一条带时间日志为15:35:59，不能据此确定实际退出时间或原因，不推断是崩溃/关机/网络。恢复前备份`backend/data/backups/pre-backend-observer-20261126-3d0307ca.db`，quick_check=ok，待办1/闹钟0/配置1（`codex-backend-observer-backup.json`）。隐藏启动原服务launcher**29728**/后端**37076**，health正常，PC WLAN为HUST_USELESS；没有改服务自启/恢复机制。
- 恢复后20:50:53设备控制hello含alarm.v1，快照todos=1/1 open=1、alarms=0 v6，镜像ACK `ok=True clock_valid=True volume=70`（`tools/codex-backend-observer-server.log/.err.log`）。源天气HTTP429，stale=True，不记为已刷新。20:50:37–20:51:37的一分钟基线7点均有效，RSS **59.645–60.090MiB**、句柄均**231**，无采样错误/漏槽；前2点设备0在线、后5点在线1，见`codex-backend-observer-online-baseline.jsonl`。启动/重连期小幅增长不能判泄漏；观察循环CPU0.171875秒是该7次采样时段值，不含导入，不能外推成72h承诺。
- **72小时已启动，尚未完成**：上海时间**2026-11-26 20:54:40**开始，计划**2026-11-29 20:54:40**结束，每600秒一次。数据`tools/backend-soak-20261126.jsonl`，启动记录`tools/backend-observer-active.json`；launcher**42200**/观察进程**38064**。首次正式点健康/设备在线1。观察进程自身启动时RSS约**25.773MiB**、私有提交14.816MiB、句柄178，累计CPU0.09375秒；这是PC时点开销，不是ESP开销或72h峰值。记录是历史元数据，不代表以后仍在运行；先查PID/命令和输出，不要重复开进程。前台Ctrl+C可写中止summary；隐藏进程停止方法见手册，强杀/关机可能无summary，不能算完成。
- 新工具**20项回归通过**，完整后端**361例通过**（`tools/codex-backend-observer-pytest-final.log`）。覆盖Win32句柄成功/各失败路径关闭、监听筛选/歧义、易主与PID复用、健康白名单/脱敏、无监听/断档/慢请求/中止、采样与文件硬限/防覆盖。S3标准构建成功（`codex-backend-observer-firmware.log`），AEC/PTT检查通过；app **3,103,792/4,128,768 B（75.175%，不变）**、assets **4,009,384/8,388,608 B（47.796%，不变）**，ELF SHA256仍**7ce98c5535b98840e7bbca21eb3c976fa62089d550296abab08049fb7266b639**。HEAD仍**d603685ee4c6367aa7610413cf252e09fdc18d25**，原UI工作区保持，无需刷机。
- 后续先读取这轮采样进展/summary，结合时长、错误/漏槽、分段、设备离线和真实负载审阅趋势；保持电脑/后端运行、照常使用设备即可。PC采样不等于ESP heap/largest/stack、语音P95或断网闹钟验收；本批没有新增固件每10分钟上报。72h未到期、也没有自动无泄漏结论。T11鉴权/OTA仍需具体方案确认；04:00清理规则和暂缓流式TTS保持。

### 7.22 F-27/T15主题与设置、F-02/T9真实显示、ADR-022触摸确认（2026-11-26，软件交付、待刷机）

- 负责人要求按计划核对并做缺失功能、测试先不扩张。已逐项核对F-01–13/F-20–28与T0–T16，形成[差距清单](plan-audit-2026-11-26.md)和[操作与维护手册](operations-manual.md)。项目**尚未全部完成**：鉴权/真正OTA、冷启动时间/缓存、维护自检、后续电源与音乐/备忘等仍缺；取消项/暂缓流式TTS不当成待补回功能。04:00删除已完成或过期（含未完成）保持。
- 按已确认ADR-007实现T15：`ui/theme_palette.h`固定3内置＋最多8SD，逐文件≤4096 B/有限目录扫描、坏颜色/对比度兜底、NVS`ui/theme`提交成功后换色；共享语义样式更新四页/动态状态/横幅/占位图，不重建页面。`settings_panel.h`首次打开19对象、以后复用，音量/亮度走既有Board接口、配网走既有主循环受理/复核，关于读实际信息。无新任务/计时器/大图片/分区/上游改动。负责人明确选择“先保持按键现状，只用屏幕返回”，因此不补KEY双击。说明见[主题设置](themes-settings.md)。
- 实际发现并修复：天气详情原写死14/7/70%/82%等样例，原三日标签可能把旧缓存叫今天/明天；现`weather_view_data.h`统一绑定既有真实字段、缺失清--、真实MM-DD/抓取时间、风km/h/体感。主页网络/电量原只有初始化图标，现复用秒计时器检查控制在线、10秒读Board电量，未知?、天气旧数据/离线降亮与角标。`InitTodoData`5条演示事项移除，首快照前显示等待同步；未对业务库灌数据。
- 先修SendText拒绝仍假勾/记sent，随后负责人对[完整最小方案](todo-delivery-proposal.md)回复“按最小方案补齐待办确认”。新增ADR-022：`todo_delivery.h`一项在途，页头正在同步/标题强调色，暂不显示完成勾/happy；现有同连接`ui.todo`中ID/期望状态吻合才完成反馈，3秒阈值/断线/代次变化恢复最近服务端值/计数，不自动重发。超时不证明没提交，迟到真值仍应用；不是请求ID级ACK。
- 追查本地LVGL `src/misc/lv_async.c`与`lv_timer.c`发现异步投递创建timer并插链表头，不能假定同轮FIFO。`ctrl_ui_order.h`独立记录四类快照的接收序号，较旧同类不覆盖新值，处理序号回绕；原异步拷贝新增12 B代次/序号/长度头，旧连接投递丢弃、申请失败释放。没有新增UI消息队列/协议字段或任务。
- 最终标准构建通过（`tools/codex-themes-firmware-final.log`），AEC/PTT门禁通过；后端**361例通过**（`codex-themes-pytest-final.log`），自建固件**26项通过**（`codex-themes-native-final.log`）。新增6项覆盖实际SD解析/NVS保存失败/数量及坏文件上限/对比度、真实天气/缺值，以及在途/匹配/超时/断线/新代次/迟到快照和计时/接收序号回绕。没有扩大旧Windows/GCC环境失败的完整上游套件或重复开72小时观察。格式检查新头文件及git diff空白检查通过；不据此称真机视觉/保存/发声已验。
- app **3,114,928/4,128,768 B（75.444%，+11,136 B）**；assets **4,004,068/8,388,608 B（47.732%，-5,316 B）**。已重跑字体管线，固定文案集242字符；正文两档保留原全部覆盖并补温度`°`，共3872字符。固定字库减少来自移除演示文案，未裁业务正文；最后补°后已重新标准构建，ELF保持 **c7906fa100954097ae9c4662611f2c87aa93f822c2035c80220397f1bed1a40c**。产物散列/摘要`tools/codex-themes-summary.json`，字体日志`codex-themes-fonts-final.log`。
- 目标ELF `UiTheme` **2084 B**、`SettingsPanel` **84 B**、`TodoDelivery` **28 B**、`CtrlUiOrder` **24 B**、完整`DafeiyuUi` **3476 B**（`codex-themes-elf.log`）。52 B确认/次序状态在≤64 B预算内。设置/确认/次序是UI对象内成员，不能与3476 B重复相加；主题独立。LVGL样式/对象、4KiB临时主题JSON、NVS/文件库与栈峰值仍待实际日志，类大小不等于新增运行期总RAM。
- 当前HEAD仍 **d603685ee4c6367aa7610413cf252e09fdc18d25**，本批及原月历/24条待办在完整工作区；原成果未丢弃、未把混合改动冒充独立已提交HEAD。fork仍14、ADR22、产品v1.10/UI v2.18/技术v1.16；PROMPT/入口/历史审计状态同步。不改后端生产服务、不烧录/复位/抓COM3；原后端8000与72h观察继续运行，近期样本设备在线1，不把采样中当长稳通过。
- 负责人在已加载环境的firmware目录执行 **`idf.py -p COM3 flash monitor`**即可使用本批功能。先正常开设置、选主题/返回；真实需要时调音量/亮度，待办双击等确认、检查真实天气详情即可。SD主题重启保持/断线失败提示/真实heap栈等专项目标待负责人，不扩大为已通过。当前上游把保存音量0重启恢复10、素材无独立发布号，两项手册如实说明，未擅改音频。
- 后续状态：负责人已批准[SD离线显示缓存方案](offline-cache-proposal.md)，2026-11-27实现见§7.23。鉴权/真正OTA与其他机制仍分别先方案后拍板，不把编写手册当全部功能完成。

### 7.23 F-13/T9 SD冷启动离线显示（2026-11-27，软件交付、待刷机）

- 负责人已明确回复“按方案继续离线缓存”，按ADR-023实施。对应产品F-13、技术§3.5/T9、UI v2.19；当前产品v1.11/技术v1.17，操作维护手册§11补启动、查看、恢复、清理缓存。冷启动可靠时间/RTC仍未做；04:00清理仍由后端执行。
- 自建`app/offline_cache.h`两个固定4KiB缓冲，明确小端格式v1/长度/序号/CRC32/设备MAC/完整引导URL，缓存24条显示待办及完整计数、天气显示与完整原始抓取时间、一个月的日期位图。单槽**2,986 B**，两槽逻辑长度**5,972 B**（FAT簇开销另计）。UTF-8按字符截断，字段/日期/月/条数校验；完整URL不同、坏槽/截断/超长均不加载，优先较新有效槽。服务端数据异常导致校验不通过也不覆盖好槽。
- `sd_card.cc`现有初始化挂载后读；`ctrl_client.cc`已有4KiB所有者空闲周期写；`ctrl_binding.cc`只从已接受的实时快照捕获，既有LVGL秒计时器恢复缓存。无新任务/计时器/协议字段/分区/上游变更。锁内固定字段/缓冲复制，文件I/O在锁外；10秒静置合并，未变不写，检查write/flush/fsync/close，失败≥60秒后才重试。网络建连阻塞/连续变化/慢卡可延后落盘，不保证10秒上限；整卡FAT损坏不保证双槽恢复。
- UI按待办/天气/月历区分实时与缓存，先到实时数据不会被迟到缓存覆盖，实时空快照也清旧数据。缓存只恢复已确认显示，不满足ADR-022本连接快照门槛；不恢复在途请求、不自动重放。待办/月历页及天气首页标“离线缓存”，天气保留原更新时间/降亮；未授时主时钟--:--、月历无今日高亮，仍可滑页浏览。
- 标准S3构建成功：`tools/codex-offline-firmware.log`；AEC/PTT门禁通过；完整后端**361例全绿**（一条既有Starlette/httpx弃用警告），自建主机**31项全绿**，日志`codex-offline-pytest.log`/`codex-offline-native.log`。新增5项直接执行生产C++/真实临时文件，覆盖容量、源时间、身份隔离、合并/限频、CRC/字段坏、掉电截断回退、实时空快照先后与不解锁勾选。没有向业务库造数据或操作COM3。
- app **3,121,008/4,128,768 B（75.592%，较§7.22增加6,080 B）**；assets **4,004,068/8,388,608 B（47.732%，不变）**。目标ELF `OfflineCache` **8,292 B**，完整UI **3,484 B**（增加8 B）；新增固定对象合计**8,300 B**，在9KiB目标内。`WeatherViewData`825 B是UI栈临时值，较前版多40 B，非新增常驻副本。互斥量/FILE/FAT/LVGL标签及真实调用栈/慢卡延迟仍待真机测量，不能用类大小冒充总峰值。
- ELF SHA256 **66c86f9df2d0427c0d9b2f5c616fcba29bfb42f2cdf4aaf745096ae7675977d3**；产物散列/资源摘要见`tools/codex-offline-summary.json`，目标大小见`codex-offline-elf.log`。HEAD仍 **d603685ee4c6367aa7610413cf252e09fdc18d25**，功能在未提交工作区，含前批主题/待办及原月历改动；fork仍14，不把HEAD当完整发布快照。
- 待负责人使用已加载环境的firmware终端执行`idf.py -p COM3 flash monitor`。正常联网等待`display cache flush: saved`后，真实需要时断开网络再冷启动，检查旧内容标识与--:--、待办不可修改；重连后新快照应替换并消除缓存标识。硬件操作由负责人完成；未将上述步骤记成已实测。既有后端/72小时观测未重启，不把历史样本当长稳完成。

### 7.24 统一Git仓库（2026-11-27）

- 负责人授权“统一成一个仓库，然后提交”。原根仓库`firmware`是160000 gitlink，只记录d603685，没有`.gitmodules`或自己的固件远程；根仓库推送不含固件源码，导致GitHub入口不可访问。
- 已先验证根/固件两个history bundle，保存索引、补丁、1819项固件工作区清单及源码zip，再把`firmware/.git`移至工作区内`.repo-backups/20261127-monorepo/firmware.git`。文件和历史均保留，固件现为普通目录；备份目录忽略上传。
- 当前提交包含完整固件、后端、管理页、产品/技术/使用文档和工具；字库/表情/铃声在`firmware/main/assets/extra/*.bin`明确纳入。移除当前索引中的浏览器配置、测试临时文件、构建产物/日志、工厂Flash备份等，本地保留；不改写旧历史、不强制推送。详情见[迁移记录](repository-layout.md)。
- 提交前检查已知本机密钥/口令未出现在暂存内容中，暂存区无gitlink、业务数据库/环境文件/浏览器目录，无超过20MiB文件。整体导入保留原上游代码格式，其已有尾部空白不作为此次重排上游的理由。历史中的已跟踪私有目录不会因新提交删除而自动消失，后续清历史须独立处理。
- 项目入口改为根`README.md`，AGENTS已更新。以后从根目录提交推送；旧固件commit保存在本地bundle及元数据备份中，不假定能直接在GitHub根仓库定位。此次不改运行机制、上游源码、UI契约或分区。
- 迁移后标准构建成功，AEC/PTT检查通过，后端**361例全绿**；日志`tools/codex-monorepo-firmware.log`/`codex-monorepo-pytest.log`。app **3,121,008 B（75.592%）**、assets **4,004,068 B（47.732%）**，字节数与SHA256均和迁移前一致；摘要`codex-monorepo-summary.json`。备份zip的1819项与迁移后固件文件逐字节一致。此批无需重新烧录。

## 8. 排错手册（日志关键字 → 结论）


| 日志 | 结论 / 动作 |
|---|---|
| `xTaskCreateStaticPinnedToCore ... xPortCheckValidTCBMem` | TCB不在内部字节可访问RAM；闹钟首版已复现，更新ce9f0d2内部cap分配修复，见§7.15，不擦WiFi/NVS |
| `Ota: Failed to open HTTP connection (connect_failed, native=113)` | 先查 `netsh wlan show interfaces` 是否 connected、PC 是否仍为目标 IP、后端 8000 是否监听及 health；曾两次因 PC WLAN 掉线导致，不能仅据此判断固件或防火墙 |
| `ctrl protocol error: expected hello, got 'ping'` | hello 未先发出；旧版延后 200ms，现 ADR-010 在 Connect 返回后由所有者发送，成功前不发 ping |
| `CtrlClient: network not ready` / `retry in ... ms` | WiFi 可能未就绪；按 1/2/4/8/15/30s 退避，旧版固定 3s |
| `connection lost or pong timeout` / `released gen=...` | 当前连接断开、发送失败或 30s 无匹配 pong；所有者回收后重连，结合后端与 heap/stack 日志定位 |
| `audio rejected: missing device_id` | 后端未从 `Device-Id` 头取标识（已修） |
| `downlink 0/N packets cancelled=True` | 旧版曾因取消位残留；ADR-012 改为每轮新 Event，不在 TTS 清位。先核对新 start/abort/断线取消，不能 clear 复活旧轮次 |
| `FishAssets: no pack for 'x' (SD or assets)` | 表情包没打进 assets / SD 路径不对 |
| `FishAssets: decode check 'idle' frame0 hash=...` | 与 `tools/emoji_pipeline.py` 算出的 FNV 期望值对照，验证 QOI 解码 |
| `DafeiyuUi: todo tap target: idx=N abs y=..` | 与 `todo slot pX rY -> item N` 对照，看命中是否一致 |
| 屏幕闪烁/切页来回跳 | 上游屏幕切换与我们容器抢层级；`RaiseAboveUpstream()` 250ms 保险 |

---

## 9. 素材流程

**表情（8 状态）**
1. Codex/GPT 生成 512×512 透明背景半身图 → `tools/emoji-src/<state>.png`（`idle_1/idle_2/speak_1/speak_2` 可多帧）
2. `python tools\emoji_pipeline.py` → 去背/按头宽全局归一化 → QOI → `tools/sd-stage/pet/<state>/pack.bin` + `index.json` + 同步写 `firmware/main/assets/extra/pet_<state>_pack.bin`
3. 刷机即生效（无需读卡器）；有读卡器时把 `tools/sd-stage/*` 拷到卡根目录，SD 优先
4. 补帧必须用**图生图局部编辑**（只改眼睛/嘴），独立生成的两张图无法对齐（会左右跳）

**字库**
- `python tools\gen_fonts.py`：数字两档出 C 数组（进 app），中文三档出 bin（进 assets）
- 中文改动字符串后必须重跑，否则新字可能缺字形

---

## 10. 协作约定（重要）

- **机制变更先确认**：涉及状态机、分区表、协议语义、上游文件改动，先和用户说清楚再动手。
- **硬件操作归用户**：烧写、拔插、按键测试由用户执行；agent 负责代码 + 读日志（串口独占，先让用户关 monitor）。
- **每次改完**：构建成功 + 后端测试绿 + 报体积；真机问题以日志证据定位，不猜。
- 提交信息用 `feat/fix/docs(scope): ...`，一行说清"改了什么、为什么"。
