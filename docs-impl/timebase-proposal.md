# 设备时间基准核对与最小修复记录（2026-11-22，负责人已确认）

2026-11-26续验：负责人明确确认`925e68b`准点响铃与首次按键停止正常，记基础真机通过。夜间正确时段、断网到点和实际资源仍待专项，见HANDOFF §7.17；下文2026-11-22“待验机”为当时交付状态。

负责人答复“按最小方案修复”，并确认网络重连后时间、大肥鱼和月历都已恢复。以下方案已获批准，运行代码实施与验证结果见HANDOFF §7.16。

对应产品 F-12 夜间显示 / F-21 闹钟、技术方案 T5 / T10、ADR-018 / ADR-019、HANDOFF §7.16。

## 现场结论

本次 `--:--` / 启动未完成时，设备没有再次出现闹钟启动断言。串口显示持续运行并反复连接 `192.168.6.191:8000` 失败，PC 的 WLAN 当时为 disconnected，后端本机 health 为 200。负责人重连 WLAN 后，设备自动恢复控制通道和 OTA 引导，无烧录、复位、擦 NVS 或业务数据修改。

- 后端 22:52:00：control online；快照 todos=12/12、events=0、alarms=0 v2，天气未过期。负责人随后明确确认时间、大肥鱼、月历都已恢复。
- 22:52:05：设备请求 OTA bootstrap 成功，HTTP 200。
- 22:53:22：设备再次 hello，闹钟 ACK `ok=True clock_valid=True volume=70`，证明已保存镜像且有有效设备时间。此前授时前的 `clock_valid=False` 不代表授时后仍无效。
- 串口运行到 215951 ms，无新的重启断言；夜间日志却在实际 22:52 显示 `off local=06:52`。

原始证据：`tools/codex-alarm-stall-serial.log`、`tools/codex-alarm-stall-recovered-serial.log`、`tools/codex-alarms-backend-final.err.log` / `.log`。COM3 监听已结束释放。

## 时间偏移根因

1. 后端 `backend/app/main.py` 的 OTA 响应给出真实 UTC Unix 毫秒及 `timezone_offset=480`。
2. 上游 `firmware/main/ota.cc` 在 `settimeofday` 前给毫秒值加上这个偏移。因此当前系统 `time(nullptr)` 已是加八小时的本地墙钟数值，不能直接当作真实 UTC epoch。未发现固件另行设置 TZ。
3. 主界面现有时钟按该系统值显示上海时间；自建 `DafeiyuUi::UpdateNightDisplay` 却又加八小时，产生 22:52 → 次日 06:52。
4. 自建闹钟模型内部的 ISO 时间、NVS scheduled 和结果回执均使用真实 UTC epoch；调度器直接把上述系统值传给模型，导致单次时间比较、错过窗口和重复日期存在八小时偏移。

原主机测试用理想 UTC 替代系统时间，未覆盖上游 OTA 的真实口径。隔离重放给实际控制器输入 UTC+8 系统时钟后，原到点播放断言 `app.audio_service_.packets == 150 && !app.HasLocalAlarm()` 失败，见 `tools/codex-timebase-repro.log`。编译成功后发生运行断言才计为本次复现；先前 TEMP 权限导致的编译失败不计为复现。

## 已批准实施范围

- 保留上游 OTA / 后端授时响应和现有主界面时钟行为。
- 自建夜间策略直接读取已偏移的本地墙钟，去掉第二次八小时转换。
- 自建闹钟在读取系统时间的边界统一减去 28800 秒，随后全部调度、防重、超时及回执使用真实 UTC。未校时继续拒绝调度；ISO / NVS 镜像格式和版本不变。
- 补实际 OTA 口径回归：未授时、上海 22:30 / 07:00、跨午夜与月末、相对单次、工作日/周末、忙碌 120 秒窗口、结果 scheduled epoch。保留旧内存属性启动回归。
- 不增加任务、队列、音频/整屏缓存，不改分区或上游文件；运行代码实施后重新构建、跑完整后端与自建主机测试，报 app/assets 精确占比。
- 同步 ADR-018 / ADR-019 与技术方案的时间口径、UI 规格修复记录、HANDOFF 验收状态。当前准点响铃验收受此问题阻塞，不能仅凭 ACK 报完成。

## 实现

`app/device_clock.h`提供无状态的系统墙钟→UTC转换及本地分钟读取；`alarm_controller.cc`所有计划比较/错过判断/校时ACK统一调用`UtcNow`，`DafeiyuUi::UpdateNightDisplay`直接使用本地分钟。原测试替身同步改成UTC+8系统时钟；新增集成用例编译实际夜间回调和调度器，验证跨月/跨年、相对两分钟、周一/周六边界、120秒补响和121秒错过，以及真实UTC计划结果回执。

`tools/codex-timebase-before-fix.log`记录新回归在修复前编译成功、分别触发夜间显示与闹钟播放运行断言；原内存属性启动用例仍通过。修复后完整验证与精确体积见HANDOFF §7.16，不把主机解码包数当真机人耳证据。

最终标准构建、AEC/PTT、自建11项和后端326例均通过；app 3,102,080 B（75.133%）、assets 4,009,384 B（47.796%）均不变。闹钟ELF状态仍7024 B，镜像2264 B。提交`925e68bcf8c112d393a4f83d6569730d9b429825`，原未提交UI保留；日志`tools/codex-timebase-{firmware,native,pytest,config-size,elf}.log`，指纹见`codex-timebase-summary.json`。新固件的真实时间边界与准点声音尚待负责人验证。

## 修复后真机验收

由负责人烧录、轻触唤醒及设置两分钟后的闹钟。对照 PC 上海时间与夜间日志，验证到点三秒响铃、首次输入停止；再在持续供电和已校时条件下验证断网到点。期间不向业务库预置测试闹钟或待办。
