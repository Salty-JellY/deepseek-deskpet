# T10 / F-12 · 夜间显示第一阶段

对应产品§7、UI§3.8、技术§3.7/T10、ADR-003/004/018。实现已完成软件验证，负责人反馈“可以，没什么问题，继续”，记基础验机反馈正常；暗室、真实唤醒速度与夜间持续运行仍缺逐项证据。此阶段没有CPU light sleep、低电深睡或闹钟，不能按整机续航目标验收为完成。

2026-11-22补充：上游OTA已在系统时钟加上海偏移，原夜间回调重复加八小时；最小纠正获负责人批准，`device_clock.h`直接读取本地分钟，真实UI回调回归覆盖14:30/22:30/07:00及跨月午夜。详见[时间基准记录](timebase-proposal.md)/HANDOFF §7.16。早先基础反馈没有覆盖正确时间边界；新固件夜间实测仍待负责人。闹钟后续已按ADR-019单独接入，不在上述第一阶段验收结论内。

## 如何工作

`main/app/night_display.h`只维护时段、30秒单调时间租期、输入和亮度屏蔽。自建UI原有250ms回调检查上海时间与应用/PTT/音频忙碌状态；面板操作统一在LVGL线程完成。没有新任务、定时器、队列、全屏或音频缓存。

- 22:30–07:00空闲熄屏，CO5300 display off + 亮度0，不切共用供电轨。07:00不自动点亮，等输入；白天唤醒后常亮。未校时保持可见。
- 黑屏首个KEY/BOOT/整次触摸只唤醒；持续按住不回黑。松开再按KEY ≥300ms才录音，之后PTT的松开发送/BOOT取消/60秒上限不变。
- 夜间输入或忙碌结束约30秒回黑。录音请求/队列未空或非idle应用状态保持可见；配网、升级、错误提示等安全状态可亮屏，网络错误期间不保证一直黑屏。普通ui.*推送不会续亮。
- 暂停面板refresh、自建UI秒刷新与FishView动画，indev扫描保留；不全局关闭上游状态任务/动画。逻辑与NVS亮度不写0，唤醒恢复最新设定。熄屏改亮度不会点亮，MCP状态中的亮度仍是用户设定值。
- 移除本板旧PowerSaveTimer及300秒PMU关机回调。硬件PWR关机保留，低电软件保护仍未接通。

## 烧录与验收

在**已经加载ESP-IDF环境的终端、firmware目录**执行：

```powershell
idf.py -p COM3 flash monitor
```

如果新开普通PowerShell，从仓库根目录先加载项目环境，并使标准idf.py入口可见：

```powershell
$setup = Get-Content -Encoding UTF8 -Raw tools\idf-env.ps1
Invoke-Expression $setup
$env:PATH = "$env:IDF_PYTHON_ENV_PATH\Scripts;$env:IDF_PATH\tools;$env:PATH"
Set-Location firmware
idf.py -p COM3 flash monitor
```

负责人负责烧录、按键、拔插。不要修改PC系统时间、生产数据库或用语音测试批量灌任务。白天先确认UI/PTT/MCP亮度和原有日常操作；夜间自然时段验以下项目，主机虚拟时钟测试只能替代边界逻辑测试：

1. 22:30后空闲看到`DafeiyuUi: night display: off local=...`；暗室肉眼确认无残光。音频正在播报时先等结束，再等约30秒。
2. 黑屏长按KEY，日志出现`KEY wake-only; release required before PTT`，只亮屏、无录音红点/新语音请求。松开再长按KEY，说话、松开、正常回答。黑屏BOOT也只亮屏。
3. 黑屏触摸待办行/横滑只点亮，不勾选/翻页；松手后的新触摸恢复正常。首触位置不是新增控件。
4. 夜间停止输入、音频结束后约30秒再次黑屏；持续按住KEY/BOOT或触摸超过30秒不在中途回黑。
5. 亮屏设用户亮度后，熄屏再唤醒应恢复原值。白天唤醒后保持常亮；07:00不自动点亮。
6. 有电池时由负责人自行观察超过5分钟仍开机；整夜联网/掉电量需另外记录，不能从本次构建推断。

如需agent抓串口，先退出monitor（Ctrl+]），再提供同一操作的后端/串口时间。切换失败关键字：`night display transition failed; retrying at most once/s`，它表示指令未确认成功，不能据此记作已熄屏。

## 软件证据

- `scripts/tests/test_dafeiyu_night_display.py`：真实策略头文件经native C++17执行，含时段、无效时间、跨午夜/墙钟跳变、单调租期、整次触摸、长BOOT、显示失败重试、最新亮度恢复。
- `scripts/tests/test_dafeiyu_ptt.py`：实际Application/PTT代码替身回归，新增黑屏首个长KEY不录音、下一次按压恢复录音。
- 标准板级构建：`tools/codex-night-firmware.log`；完整后端：`tools/codex-night-pytest.log`。资源与提交号以HANDOFF §7.13最终记录为准。
- 本批最终：自建专项8例、后端294例通过；app 3,092,560/4,128,768 B（74.903%，+112 B），assets 4,002,426/8,388,608 B（47.713%，不变）。ELF中协调器静态状态40 B，不代表整机净RAM或功耗实测。自建支持`20cadd4`、板级独立补丁/HEAD `d0321fc`。
