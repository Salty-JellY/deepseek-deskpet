# DaFeiYu DeskPet · Agent 上手须知（AGENTS.md）

> 这是一个 **ESP32-S3 桌面 AI 时钟**（Waveshare ESP32-S3-Touch-AMOLED-2.16，480×480 AMOLED）。
> 设备只负责"听、看、说"；ASR / 意图 / TTS / 数据全在自建后端（FastAPI）。
> 本文件是给 AI agent 的入口；细节见 `docs-impl/HANDOFF.md`。

## 三个目录，三种角色

```
deepseek-deskpet/
├── firmware/                  # ESP-IDF 固件（普通目录，与根仓库统一管理）
├── backend/                   # FastAPI 后端（源码纳入根仓库，私有配置/数据忽略）
├── dafeiyu-deskpet-docs-v1/   # 产品/UI/技术/ADR 文档（契约，纳入根仓库）
└── docs-impl/                 # 实现侧记录：交接、fork patches、素材 prompt
```

## 必读顺序

2026-11-27已按负责人要求统一Git仓库。所有提交在项目根目录完成，不在firmware内重新git init；原固件历史与工作区备份在`.repo-backups/20261127-monorepo/`（不上传），详见`docs-impl/repository-layout.md`。旧段落里的固件HEAD是迁移前追溯信息，不是当前根仓库HEAD。

1. `docs-impl/HANDOFF.md` —— 现状、模块地图、坑、待办
2. `dafeiyu-deskpet-docs-v1/PROMPT.md` —— 产品定义与硬约束
3. `dafeiyu-deskpet-docs-v1/docs/02-ui-spec.md` —— 界面契约（v2.19）
4. `dafeiyu-deskpet-docs-v1/docs/adr/` —— 23个已确认决策（新增ADR-023 SD离线显示缓存；主题/设置按ADR-007实施，KEY保持现状）
5. `docs-impl/fork-patches.md` —— 我们对上游的**全部**改动（共 14 处，改前先看）

## 命令

```powershell
# 固件构建（必须先加载环境）
$setup = Get-Content -Raw tools\idf-env.ps1; Invoke-Expression $setup
cd firmware
python scripts\build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16

# 烧写（COM3；monitor 会独占串口，agent 抓日志前需用户先关掉）
idf.py -p COM3 flash monitor

# 串口抓日志（不占终端，落盘 tools/boot.log）
python tools\serial_log.py -p COM3 -s 120 --reset

# 后端
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
.\.venv\Scripts\python.exe -m pytest -q        # 361 例（含完整工具/MCP/闹钟/SQLite回收/观测工具），必须全绿

# 自建固件主机回归（仓库根目录；先加载idf-env，依赖已导出的IDF_PATH与本机GCC）
backend\.venv\Scripts\python.exe -m unittest discover -s firmware/scripts/tests -p "test_dafeiyu*.py" -v

# 表情素材管线（PNG → QOI → SD 包 + assets 兜底）
python tools\emoji_pipeline.py                 # 输入 tools/emoji-src/*.png
```

## 硬规则

1. **不要改上游固件模块**（`display/`、`audio/`、`protocols/`、`boards/` 等）。只新增文件；
   必须改上游时，先看 `docs-impl/fork-patches.md` 的格式，改完登记（现状14条；#6–8为批准的PTT修复，#9夜间显示，#10–12闹钟接入，#13–14为批准的配网请求保护/BOOT长按入口）。
2. **文档是契约**：UI 行为改了就同步 `02-ui-spec.md`（带版本变更行）；决策变了走 ADR，不要口头改。
3. **体积预算**：app占ota **75.592%**（3,121,008 B / 4,128,768），assets **47.732%**（4,004,068 B / 8,388,608）。
   大素材（字库/表情）进 `assets` 或 SD，不要塞进 app；每次构建后报数值。
4. **每次改动都要构建 + 跑后端测试**；无效的构建不算验证。
5. **串口是独占资源**：`idf.py monitor` 开着时 agent 抓不到日志，先让用户关掉。
6. **不要动分区表**（v2/16m.csv）；要动先问用户并记 ADR。
7. **进度与交付要对应文档**：说明本批正在实现产品/技术/HANDOFF 的哪一节、具体怎样实现、验证结果及尚未完成的边界；不要只报文件改了或测试通过。

## 当前真机状态（更新于2026-11-27）

- 已通：UI 四页（主界面/日历/待办/天气）、PTT（KEY=GPIO18）、SD 挂载、鲸鱼娘表情（单帧+缩放动画）、
  **设备 → 自建后端** 的 OTA 引导、音频通道全链路（ASR→意图→写库→TTS→播放）、控制通道 + UI 数据绑定
- 已验证：`9fa36f7`（勾选写回后端 `todo.set`）；日志、数据库与用户屏幕确认均证明语音新增后勾选保留（见 HANDOFF §5）
- 已验证：纯月历（上下滑切月 + 真实日程圆点，UI v2.5）；用户烧录后反馈无明显问题。日期点击/事件列表/摘要已由负责人取消
- 基础上机通过：待办显示窗口 24 条（UI v2.6 / ADR-009），后端真实数据已记录 12/12；用户反馈新版无明显问题。24/25 条边界仍待专门真机验证，不向业务库添加测试数据
- 基础上机通过：控制通道所有者任务（ADR-010），固定 4 KiB 栈与 4×256 B 队列；用户烧录后反馈“没啥问题了”。多次断线的 heap/stack 专项仍待实测；标准构建/AEC、后端 92 例与自建专项通过，完整主机测试有 Windows/旧编译器环境失败，见 HANDOFF §7.4
- 基础上机通过：ADR-011 手动 PTT；负责人烧录后反馈“没啥问题，继续推进”。KEY 300ms、建连松键取消、实际录音 60 秒上限；BOOT 停止/取消、唤醒关闭、AEC 保留。慢连接/60 秒等专项仍待日志验证
- 夜间显示第一阶段基础验机反馈正常：负责人回复“可以，没什么问题，继续”；22:30–07:00停显+亮度0、首触只唤醒/30秒回黑、保留亮度/07:00不自动亮屏、移除旧闲置关机。暗室、真实唤醒延迟/整夜耗电等专项没有逐项日志，不扩充为已实测。CPU sleep/低电仍未做；闹钟另按ADR-019实现，待真机。见ADR-018 / HANDOFF §7.13 / docs-impl/night-display.md
- F-21闹钟基础真机通过：负责人2026-11-26明确反馈`925e68b`“两分钟后提醒”准点响铃与首次按键停止已验证正常。最多20项、单次/每天/工作日/周末，语音CRUD/启停/确认/撤销、alarm.v1/NVS保存ACK均已软件实现；后端326例、自建主机11项、真实Flash闹钟12/12与既有工具16/16选择通过。断网到点、静音、KEY/BOOT/触摸逐项及真实heap栈仍待专项，不能由笼统反馈扩充。固定4KiB栈，ESP ELF所有者7024 B、铃声6885 B。见ADR-019 / HANDOFF §7.14–7.17 / docs-impl/alarms.md。
- 闹钟首版`e7bf140`真机循环重启已由`ce9f0d2`明确内部RAM分配修正。上游授时已加8小时的问题由`925e68b`自建无状态时间适配修正，真实OTA口径回归已补，2026-11-26负责人确认准点响铃/首按停止正常。夜间正确时段、断网和资源专项仍待日志。见HANDOFF §7.15–7.17 / docs-impl/timebase-proposal.md。
- T11地址配置第一阶段软件完成、待真机：负责人已批准最小方案，`4db1d82`复用原Xiaozhi热点高级设置，保存的HTTP(S)引导地址统一驱动控制origin，保存后重启；严格≤255 B/固定路径、有效自定义不覆盖、无效值零socket且不回退旧IP。无新任务/HTTP服务/上游补丁，后端326例、自建18项及标准构建/AEC/PTT通过。Token/定制配网页/维护菜单/完整固件OTA仍未做，见ADR-020/HANDOFF §7.18/docs-impl/network-config.md。
- T11入口补齐基础反馈正常：负责人2026-11-26对`d603685`回复“没什么问题，请你继续”。亮屏空闲BOOT长按3秒直接配网，保留夜间/停铃首个完整按压消费、按下和主循环执行前忙碌保护；公共`11b076f`防重复建任务、申请失败不重置协议且可重试。自建20项/当时后端326例与S3标准构建/AEC/PTT通过，app只增加832 B；沿用原临时4096 B栈、不新增常驻任务/页面。fork共14处，ADR-021/HANDOFF §7.19；不据此扩充手机改地址/TLS/夜间/闹钟/忙碌逐项通过，完整维护菜单未交付。
- T13先修SQLite连接收尾：`db.init_db`与9条旧待办路径先提交/回滚再closing，连接PRAGMA失败也回收；不引入连接池、任务或新业务机制。保留引用/禁GC的160次读取从160存留改为0、峰值1；15项新回归与完整后端341例通过，标准构建/AEC/PTT通过，固件体积不变。72小时与线上RSS/句柄、设备heap栈仍待专项。见技术§5.1/§10/T13、HANDOFF §7.20、docs-impl/sqlite-lifecycle.md。
- T13已补真实PC观测：`tools/observe_backend.py`仅标准库+Windows只读API，默认600秒/72h、5000点/8MiB硬限，PID/创建时间分段，错误不写假0；20项新回归/全后端361例与标准固件构建/AEC/PTT通过，固件未改。真实一分钟7点RSS59.645–60.090MiB、句柄均231；72h后台20:54:40开始，计划2026-11-29同刻结束，采样`tools/backend-soak-20261126.jsonl`、启动记录`tools/backend-observer-active.json`。观测进程自身RSS约25.8MiB（PC端），每次采完休眠；不占COM3、不调用模型，不将正在采样当通过。后端恢复37076/设备已重连；旧服务无监听原因未知。见技术v1.15、HANDOFF §7.21、docs-impl/backend-observation.md，日后先核对记录/进程，别重复启动观测。
- T15/F-27主题与设置本批软件完成、待刷机：三内置＋最多8个SD主题（4KiB/文件/64目录项）、共享颜色样式/NVS提交；主页齿轮、大行设置音量/亮度/网络/关于。负责人明确保持KEY现状，只用屏幕返回/30秒关闭；不加任务/整屏缓存，不改上游/分区。真实天气详情/日期、连接及电量绑定，启动不再放演示待办，并补正文温度°字形。后端361例/自建26项、标准构建/AEC/PTT通过；app+11,136 B，assets-5,316 B。目标ELF主题2084 B、设置84 B（在UI对象内），动态LVGL/JSON峰值待测。见技术v1.16/UI v2.18、HANDOFF §7.22、docs-impl/themes-settings.md。
- ADR-022待办触摸确认本批软件完成、待刷机：负责人已批准单项在途，等现有快照状态吻合才完成反馈；3秒阈值/断线恢复、旧代次/同类旧异步快照丢弃。固定完成位/在途28 B＋次序保护24 B=52 B（断言≤64）；原消息拷贝头12 B。入队不算保存，不自动重发，不改后端字段或KEY。见HANDOFF §7.22及docs-impl/todo-delivery-proposal.md。
- F-13/T9离线显示缓存按负责人批准方案软件完成、待刷机（2026-11-27）：现有SD双槽共5,972 B逻辑文件，24条待办/天气完整原时间/月历，按类实时优先、缓存不解锁勾选；未授时仍--:--。现有初始化读/控制所有者空闲写/秒计时器显示，无新任务/上游/分区。目标ELF缓存8,292 B＋UI增加8 B，固定状态8,300 B；动态库/文件/栈峰值待实测。后端361例、自建31项、标准构建/AEC/PTT通过，app+6,080 B，assets不变；见ADR-023/HANDOFF §7.23。
- 统一操作维护手册为`docs-impl/operations-manual.md`（缓存操作见§11），完整功能差距为`docs-impl/plan-audit-2026-11-26.md`；不要继续把旧文字的主题/设置、MCP、闹钟、夜间和离线显示缓存当未实现。当前音量0重启会被上游恢复10，仅承诺本次静音；素材未有发布号如实显示。缓存已获批准，不重复请批。
- 未做：PTT预热/首字缓冲/维护与兜底、电源后续CPU休眠/低电、冷启动可靠时间、定制配网页/Token/完整固件OTA、音乐及其余P1；Hermes默认分流已由ADR-014取消，流式TTS仍暂缓。KEY短按/双击本轮明确保持现状，不擅自补。
- 后端正确性已软件验证，待语音验机：完成待办只接受唯一匹配、播报真实总数；当时拒绝的普通闹钟已由ADR-019真实工具接通；录音单次处理、音频与取消位独立、断线回收。见 ADR-012/013、HANDOFF §7.6
- Flash 对话基础验机通过：负责人反馈“还可以”；分类关闭思考，正式回答默认开启思考；6 轮/6000 字/10 分钟历史只放后端，最多 16 设备，回答≤400 字。无 Hermes、无设备资源增加；外部执行仍要真实工具。见 ADR-014 / HANDOFF §7.7
- 管理页 `/manage` 已通过 API/浏览器回归，待负责人个性化验机：每设备人设、音色试听、思考/长度/语音待办开关和清记忆；独立管理口令见 `backend/data/manage-token.txt`，保存下一轮生效。见 ADR-015 / `docs-impl/manage-ui.md` / HANDOFF §7.8
- 真实数据/变更推送已通过 232 例后端回归及真实分类/天气源冒烟，待语音验机：武汉今明天气、单日已导入日程（最多 3 条/完整计数），过去查询日期不顺延；旧预报明确提示；天气/清理/ICS 变更推现有 UI。亮度/音量/切页未接通时不再假报成功。见 ADR-016 / HANDOFF §7.9。
- 语音耗时观测已通过 239 例回归：stop 起点、ASR/分类/回答/TTS/编码/下行、TTS 首块与首个成功音频包，按 trace 隔离；公开合成样本首包 9.422 / 10.235 秒，不是真机出声或 P95。负责人已暂缓流式TTS，保留观测。见 `docs-impl/voice-latency.md` / HANDOFF §7.10。
- ADR-017完整工具已通过294例软件回归与真实Flash16/16选择：待办增查改删/完成恢复/筛选清空，60秒批量删除确认、5分钟最近操作语音撤销；既有MCP状态/音量/亮度回执，不加设备资源。待负责人语音/物理效果验机，边界与部署见 HANDOFF §7.11 / `docs-impl/agent-tools.md`。旧5秒确认卡、页切换等仍未闭环；闹钟另见ADR-019。

## 已知坑（踩过的，别再踩）

| 坑 | 现象 | 结论 |
|---|---|---|
| 触摸 Y 轴镜像 | 点 y=150 报 y=330 | 驱动返回 `y=479-y`，X 正常；已用**自建 indev + 软件映射**（`config.h: TOUCH_SW_MIRROR_Y=1`） |
| 驱动 mirror 标志 | 改 `mirror_x/y` 无效 | 该 CST9217 驱动不认这些 flag，只能软件处理 |
| 控制通道 hello | 后端报 `expected hello, got 'ping'` | 不能直接依赖 `OnConnected` 回调发送；旧版延后 200ms，ADR-010 改为所有者任务在 Connect 成功返回后发 hello，成功前不发 ping |
| 控制通道启动时机 | 一直连不上 | `main.cc` 启动早于 WiFi；必须失败重试，ADR-010 按 1/2/4/8/15/30s 退避（旧版固定 3s） |
| 快照冲掉勾选 | 新增待办后勾选全变回未勾 | 勾选必须写回后端（`todo.set`），服务端是真源 |
| 触摸坐标/事件命中 | 点文字无反应 | LVGL 命中是最内层可点对象；行内所有子控件都要挂同一回调 |
| 表情多帧 | 换帧时人物左右跳 | 独立生成的图拼不成动画；当前单帧 + 缩放动画，补帧要用**图生图局部编辑** |
| 中文字库 | app 塞不下 GB2312 | 中文 3 档进 `assets`（`pet_*.bin`/`font_*.bin`），运行时 mmap 加载 |
| SD 素材 | 无读卡器也能跑 | `FishAssets` 先查 SD，缺失回退 `assets` |
| 设备连不上后端 | `Ota: connect_failed (native=113)` | 先确认 PC 的 WLAN 连到与设备同一 SSID（曾因 WLAN 掉线误判防火墙） |
| Windows 防火墙 | 后端无任何设备请求 | 需放行入站 8000：`netsh advfirewall firewall add rule name="DaFeiYu-Backend-8000" dir=in action=allow protocol=TCP localport=8000`（管理员） |
| 每次构建 ota 余量 | 只剩 ~25% | 加素材先想 assets/SD |
| 静态任务TCB落入PSRAM | 创建任务时`xPortCheckValidTCBMem`断言、循环重启 | 普通new可能进入PSRAM，即便允许外部任务栈，TCB仍必须内部/8bit RAM；含TCB状态使用明确的heap_caps分配，失败安全降级，启动测试模拟目标地址约束 |
| 系统时钟误当UTC | 夜间日志比上海快8小时、闹钟误判错过 | 上游OTA已把UTC+480分钟写入系统时钟；自建device_clock直接取本地分钟/减28800秒还原UTC。后续授时改动须同步适配与真实OTA口径回归，不能再用理想UTC替身掩盖集成边界 |
| 改引导地址但控制仍连旧IP | 音频能用但待办/天气不更新，诊断还报默认值 | ADR-020以保存的wifi/ota_url统一控制origin并修正诊断；配网页保存后重启。原界面高级设置“自定义OTA地址”已有，Token/维护菜单/完整OTA尚无闭环，不另开HTTP服务 |
| 把清理契约误当缺陷 | 重复建议保留已过期未完成待办 | 每日04:00删除已完成或已过期（含未完成过期项）是负责人明确要求并再次确认的规则；无截止未完成保留，不默认改成只清已完成或增加回收站 |

## 交接文档

详细模块地图、接口契约、验收清单、下一步任务见 **`docs-impl/HANDOFF.md`**。
后端当前缺陷、隔离复现与下一批方案见 **`docs-impl/backend-audit-2026-11-21.md`**，不可把模块存在或测试绿等同于业务闭环。
