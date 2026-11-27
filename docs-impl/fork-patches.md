# fork patch 清单（我方对 `78/xiaozhi-esp32` 的刻意偏离）

> 原则：每条补丁**单独提交**，附 diff 摘要与回退方式，便于跟上游合并时识别。
> 上游基线：`v2.5.2`（本仓库为 tarball 导入 + git 基线提交，`upstream` remote 待补历史）。

| # | 补丁 | 依据 | 状态 | 回退方式 |
|---|---|---|---|---|
| 1 | `main/audio/audio_service.h` 的 `AS_OPUS_ENC_CONFIG` 关掉 DTX（`.enable_dtx = false`） | ADR-001 §4.7：DTX 在静音段不发包，服务端解码会缺帧，时长统计与 ASR 尾音都受影响 | ✅ 已应用（`365bfc4`） | 改回 `true`，代价是静音段丢帧 |
| 2 | `main/Kconfig.projbuild` 的 `USE_DEVICE_AEC` depends 白名单加入 `BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16` | ADR-005：上游漏了本板，`CONFIG_USE_DEVICE_AEC=y` 被静默丢弃 | ✅ 已应用（`744e1a6`） | 删掉该 token；构建门禁会立刻报错 |
| — | 构建门禁 `scripts/check_aec.py`（新增，非上游文件） | ADR-005 §4.2：同类"符号被依赖静默丢弃"必须在构建后失败 | ✅ 已添加（`bf6a00f`） | 删除文件并去掉调用 |
| 3 | 板级 `config.json` 的 `sdkconfig_append` 增加 `CONFIG_LV_USE_FS_MEMFS=y` | 中文字库改成 assets 里的 LVGL bin，需要用 `lv_binfont_create_from_buffer`（依赖 MEMFS） | ✅ 已应用（`df544a0`） | 删掉该行；字库回退为编进固件的 C 数组 |
| 5 | 板级 `esp32-s3-touch-amoled-2.16.cc`：**自建 LVGL indev**，在喂坐标前做软件映射（`TOUCH_SW_MIRROR_X=0`、`TOUCH_SW_MIRROR_Y=1`） | 这颗 CST9217 **不认 `tp_cfg.flags.mirror_x/y`**（改 0/1 行为不变）；实测驱动返回 `y_raw = 479 - y_display`，X 轴已与显示一致。用驱动标志改不动，只能软件翻 Y | ✅ 已应用（`165909a`） | `TOUCH_SW_MIRROR_*` 置 0 即回到"点不准/左右反"，纯坐标映射，不影响显示 |
| 4 | `main/CMakeLists.txt`：给 `lvgl__lvgl` 加编译定义 `LV_FS_MEMFS_LETTER=65`，并把 `DEFAULT_ASSETS_EXTRA_FILES` 指向 `main/assets/extra` | LVGL 的 Kconfig **没有暴露** `LV_FS_MEMFS_LETTER`（默认 `'\0'` 会 `#error "Invalid drive letter"`）；extra files 让字库 bin 进 assets 包 | ✅ 已应用（`df544a0`） | 去掉编译定义则 MEMFS 编译失败；去掉 extra dir 则字库不打包 |
| 6 | `main/application.{h,cc}`：新增可取消 PTT 接口、独立事件位；开麦前核对按压代次；WAKE_WORD_DISABLED 下不启用唤醒检测 | ADR-011，2026-11-21 负责人批准。旧 Start/Stop 在 connecting 阶段丢失松键，导致迟到建连后开麦；原自动 API 保留给其他板型 | ✅ 已应用（`50c5294`）；待真机 | 同步回退 Application 与自建 PTT 调用方，不单独删接口；代价是恢复 connecting 松键缺口 |
| 7 | 本板 `esp32-s3-touch-amoled-2.16.cc`：BOOT 短按改调自建 `PttController::Cancel()`，保留 starting 配网分支 | ADR-011；后端没有 realtime 断句，正常 BOOT 不再开启自动对话。不改引脚、双击 AEC 或触摸映射 | ✅ 已应用（`9b5f60e`）；待真机 | 恢复 `app.ToggleChatState()` 并移除 PTT include；BOOT 再次进入默认 realtime |
| 8 | 本板 `config.json` 追加 `WAKE_WORD_DISABLED=y`、`USE_AFE_WAKE_WORD=n`、`SEND_WAKE_WORD_DATA=n` | ADR-011；产品收敛为按键说话，保留 DEVICE_AEC，不手改 sdkconfig | ✅ 已应用（`33bc62e`）；待真机 | 删除这三个追加项并重新标准构建；唤醒词恢复，需同步 ADR/UI |
| 9 | 本板 `esp32-s3-touch-amoled-2.16.cc`：移除旧 `PowerSaveTimer` 的60秒降亮/300秒PMU关机；接自建夜间策略的CO5300停显/亮度屏蔽、BOOT与整次触摸唤醒消费 | ADR-004/018；2026-11-22负责人同意先推进T10夜间显示。无新增任务/定时器、无引脚/音频/协议/分区改动，CPU sleep/低电/闹钟未做 | ✅已应用（`d0321fc`）；标准构建/主机回归通过，待真机 | 回退本板此隔离提交即恢复旧闲置关机/降亮；自建夜间模块可保持未配置，但会失去T10显示功能。若回退整批，自建UI/PTT/FishView支持提交`20cadd4`一并回退；不要回退此前PTT/触摸补丁 |

| 10 | `main/application.{h,cc}`：本地铃声焦点令牌/非阻塞入队，保护AI等待、迟到TTS及断网，结束不覆盖新状态 | ADR-019，负责人2026-11-22批准完整闹钟方案；复用idle↔notifying，不改audio/或protocols/ | ✅已应用（`f318632`）；标准构建/软件回归通过，待真机 | 先停用闹钟初始化和自建调用，再回退本提交；不能只删接口留下调用。会恢复原idle等待间隙，失去本地铃声焦点保护 |
| 11 | `main/CMakeLists.txt`：登记自建`app/alarm_controller.cc` | ADR-019获批接入；铃声沿用既有assets extra机制 | ✅已应用（`3aa200f`）；配套自建支持`46f47f1`，待真机 | 先撤销main/ctrl/UI闹钟调用，再移除该源登记；不能单独删编译项留下符号引用 |
| 12 | `main/main.cc`：控制hello前初始化闹钟镜像/铃声任务 | ADR-019；资源与素材就绪后才公布alarm.v1，避免空能力 | ✅已应用（`e7bf140`）；待真机 | 先关闭ctrl/UI闹钟能力调用再回退初始化；保留原PTT/SD/UI启动，不回退其他补丁 |
| 13 | `main/boards/common/wifi_board.{h,cc}`：配网请求返回受理bool、原子在途防重、检查临时任务申请；申请成功后才重置协议 | ADR-021；负责人明确批准；仍用原4096 B栈/1秒延迟，不增加常驻任务 | ✅已应用（`11b076f`）；S3构建及实际方法主机回归通过，真机待验 | 先撤销#14中依赖bool返回的板级工具调用，再回退本提交；恢复旧重复建任务及分配失败后协议被重置的缺口，不能留下bool调用方配void接口 |
| 14 | 本板`esp32-s3-touch-amoled-2.16.cc`：BOOT阈值3秒，亮屏空闲长按直达原配网；按下资格及主循环复核、首按/停铃消费；原MCP配网返回真实受理值 | ADR-021；负责人明确批准；KEY/短按/双击/引脚不变，自建策略独立支持`177d905` | ✅已应用（`d603685`）；S3构建/实际回调回归通过，真机待验 | 回退本板此提交恢复原长按无动作，保留之前夜间/PTT补丁；自建策略可保留但无调用。完整回退应先#14再#13再自建支持 |

## 验证记录（2026-11-18）

- 打补丁前：`sdkconfig` 里既无 `CONFIG_USE_DEVICE_AEC=y` 也无 `is not set`（符号不可见）。
- 打补丁后：`CONFIG_USE_DEVICE_AEC=y`、`CONFIG_USE_AUDIO_PROCESSOR=y`、`# CONFIG_USE_SERVER_AEC is not set`，
  `python scripts/check_aec.py` 退出码 0。
- 体积（ADR-005 §5 要求记录）：`xiaozhi.bin` = **2,952,736 B**（2.816 MB），
  `merged-binary.bin` = **11,374,505 B**（10.848 MB）；与补丁前两次构建的四舍五入值（2.82 / 10.85 MB）一致，
  即两条补丁带来的增量 **< 10KB**（精确基线需要一次干净重建，待 T1 记录）。


## 说明

- 2026-11-26新增ADR-021的#13–14，两处上游独立提交、自建支持`177d905`单列。S3标准构建/AEC/PTT通过，后端326例、自建20项全绿；完整主机130项仍有与旧版逐名一致的12项环境错误。公共WifiBoard在C3实际交叉编译成功，整板仍被既有S3专用SD/字体配置阻断，去掉本补丁同样复现，不能记多板整包通过。app **3,103,792/4,128,768 B（75.175%，+832 B）**，assets **4,009,384/8,388,608 B（47.796%，不变）**；新策略3 B/原子1 B替换原1 B，真实动态峰值另验。证据及完整边界见HANDOFF §7.19/`tools/codex-provisioning-entry-summary.json`，热点/手机/首按与忙碌保护等待负责人烧录验机。

- 2026-11-22负责人随后对夜间版反馈“可以，没什么问题，继续”，#9记基础验机反馈正常；暗室/延迟/整夜功耗未给出逐项记录，保留专项待测。随后明确批准闹钟方案，新增#10–12，合计12条。

- 闹钟最终构建`tools/codex-alarms-firmware-final.log`及AEC/PTT检查通过；后端326例，自建主机9例通过。完整主机119例仍有12个既有Windows/GCC8环境错误，无新增失败。app **3,101,872/4,128,768 B（75.128%，+9,312 B）**，assets **4,009,384/8,388,608 B（47.796%，+6,958 B）**；固定铃声6885 B。ESP ELF所有者7024 B包含4KiB栈，镜像2264 B，库/系统动态峰值和真机栈余量另测。三处上游接入分别提交，自建支持独立提交；控制所有者作为已批准依赖独立归档`fd8a591`，闹钟ctrl/UI钩子提交`05874fe`；原月历/待办及绑定层改动保留。HEAD源码与恢复后的完整工作区均已标准构建成功，UI原文件逐字节恢复，证据`tools/codex-alarms-head-validation.log`；最终验收对应完整工作区，HEAD不代表原月历/24条待办全部工作。见[闹钟手册](alarms.md)。

- 2026-11-22 #9验收：标准板级构建`tools/codex-night-firmware.log`、AEC/PTT检查均通过；自建主机专项8例、完整后端294例全绿。app **3,092,560/4,128,768 B（74.903%，+112 B）**，assets **4,002,426/8,388,608 B（47.713%，不变）**；协调器静态状态40 B，未新增任务/计时器/整屏缓存。板级与自建支持分别提交，原月历/待办/控制通道工作区保留。暗室无光、真实唤醒、夜间持续运行待负责人烧录验收；CPU sleep/低电/闹钟未交付，见[手册](night-display.md)与HANDOFF §7.13。

- `check_aec.py` 只读 `sdkconfig`，不修改任何生成产物（遵循 `firmware/AGENTS.md`）。
  ADR-005 原文写的是 `check_aec.sh`；本项目在 Windows 上开发，改用 `.py` 保证两个平台行为一致。
- 新增文件（`scripts/check_aec.py`、未来的 `main/ui/`、`main/app/`、`main/power/`）与上游无冲突，
  但**不要**改 `main/boards/**` 既有引脚定义 —— 会破坏 OTA 板型身份（`AGENTS.md`）。
- 2026-11-21 PTT 新增文件：`app/ptt_request.h`、`scripts/check_ptt.py`、`scripts/tests/test_dafeiyu_ptt.py` 与主机替身；修改自建 `ptt_controller.*` 不单独计上游补丁。审计工具 `tools/audit_ptt_release.py` 保留旧 API 的复现，修复后的设备改走独立 PTT API，新回归应跑 `test_dafeiyu_ptt.py`，不要将旧 API 复现误当成新路径验收。

- 2026-11-22闹钟首次真机失败已定位：含TCB状态普通new落PSRAM，xPortCheckValidTCBMem断言重启。自建修复`ce9f0d2`改用明确内部8bit RAM，失败安全停用；只改alarm_controller/主机替身，不新增上游补丁，仍12条。原假平台未验证TCB地址，新增启动回归修复前复现同断言、修复后自建10项/后端326例通过；标准构建/AEC/PTT通过，app3,102,080 B（75.133%）/assets4,009,384 B（47.796%）。修复待负责人复刷启动确认，见[证据与交付](alarm-reboot-2026-11-22.md)/HANDOFF §7.15。
