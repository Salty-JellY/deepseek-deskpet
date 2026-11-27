# T13 · 后端真实资源观测（2026-11-26）

对应技术方案§10/T13、HANDOFF §7.21。上批SQLite连接收尾已修复，本批补实际资源曲线的采样入口；不是72小时稳定性验收结论。仅新增PC端工具及隔离回归，不改后端服务、固件、协议、UI或业务数据，不新增ADR。

## 当前运行

已启动一轮限时72小时的后台只读采样，上海时间 **2026-11-26 20:54:40**开始，计划至 **2026-11-29 20:54:40**结束。每600秒一次，正常约433个采样点；本地`/health`之外不发其他HTTP请求，不调用模型、读取业务数据库或占用COM3。电脑可以照常使用；关机/休眠/断网/停服会造成观测中断或缺口，不能自动视作连续稳定运行。

- 采样：`tools/backend-soak-20261126.jsonl`。
- 启动记录：`tools/backend-observer-active.json`，launcher42200/实际观察进程38064；后端当前37076。这些是本轮PID，日后必须现场核对，不作为永久身份。
- 标准输出/错误：`tools/backend-soak-20261126.stdout.log` / `.stderr.log`。
- 结果每条立即flush；输出最多8MiB、最多5000个采样，默认单进程72小时约0.2MB。一次只保留当前采样/当前进程段统计，不在内存积累全部历史；无新依赖、不常驻启动PowerShell子进程。
- 本轮观察进程启动后的实测工作集约25.773MiB、私有提交量14.816MiB、句柄178，累计进程CPU0.09375秒；记录在启动元数据中。这是PC端单个观察进程的时点开销，非ESP开销或72小时峰值。

查看最近记录（仓库根目录）：

```powershell
Get-Content tools\backend-soak-20261126.jsonl -Tail 3
```

启动记录只是元数据，不能证明当前还在运行；需核对进程及命令，或看后续采样/最终summary。默认10分钟间隔，短时间内文件不变化正常。

## 采什么，如何解释

`tools/observe_backend.py`仅用Python标准库和Windows只读API，自动查找IPv4本机/全地址监听端口的实际所属进程；不依赖可能已经过期的旧PID。校验`/health`的服务名和数字字段，并在采样前后复核监听PID；端口易主、权限错误、HTTP失败均写固定错误码，不复制响应体或异常敏感内容，也不伪造零资源值。HTTP代理禁用，只请求127.0.0.1。

- `rss_bytes`是进程工作集；`private_bytes`是私有提交量，不能将两者相加作为总物理内存。来源是[PROCESS_MEMORY_COUNTERS_EX](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex)。
- `handles`是Windows进程句柄总数，不等于SQLite连接数。每次采样打开的只读进程句柄均在finally中关闭；[GetProcessHandleCount](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesshandlecount)提供这一指标。
- `generation`结合PID与[GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes)的创建时间，同一PID被复用也分为新段；`segment`只统计本段首末/峰值/差值，不将重启前后的内存相减。`process_changes`仅指实际采到的身份变化，不能保证发现两次采样之间的所有重启。
- `uptime_s`、`devices_online`来自已有健康端点；在线数仅表示控制连接，不等于语音正常或设备heap/stack已测。0在线单独计数，不冒充设备通过。
- 按单调时钟调度，漏过的采样槽写`missed_intervals`，恢复后不突发补请求。服务未监听时保留缺口；不自动启动/重启服务。

一次HTTP请求及正常语音/网络活动都可能引起暂时的资源波动，需结合运行时段、负载及长时间趋势解释。summary显式`verdict=not_assessed`：工具只采样，不自动给“无泄漏”结论。退出码0表示计划采样结束且无HTTP/系统错误或漏槽，**不代表72h整机验收通过**；设备离线样本仍须单独审阅。出现采样错误/漏槽返回1；配置、文件/系统错误返回2；前台Ctrl+C写中止summary、返回130。

## 本轮已取得的证据

首次采样真实发现8000无监听，7个点全部记录`no_listener`，CLI返回1，见`tools/codex-backend-observer-baseline.jsonl`。同期系统端口表无监听、旧PID已不存在，health也失败；旧stderr最后一条带时间日志为15:35:59，不能据此确定实际退出时间或原因。

恢复前一致性备份`backend/data/backups/pre-backend-observer-20261126-3d0307ca.db`，quick_check=ok，待办1/闹钟0/配置1。隐藏恢复原服务，launcher29728/后端37076，日志`tools/codex-backend-observer-server.log/.err.log`。20:50:53设备控制恢复，快照待办1/1、闹钟0/v6，镜像ACK `ok=True clock_valid=True volume=70`。天气源当时HTTP429，快照stale=True，不能记天气已刷新。

随后一分钟在线基线7个有效点：RSS **59.645–60.090MiB**、句柄均**231**，无采样错误/漏槽；前2个点设备尚未重连，后5个为在线1。日志`tools/codex-backend-observer-online-baseline.jsonl`。采样循环CPU累计0.171875秒，包含该轮7次探测，不含工具启动前导入成本，也不能直接推算72小时开销。进程仍处于启动/重连后的阶段，此结果不构成泄漏判断。

新增20项隔离回归，覆盖实际Win32查询路径的句柄finally回收、监听表筛选/歧义、PID易主/复用分段、响应白名单/脱敏、缺口与慢请求/中止、采样数和输出容量上限、文件防覆盖；全后端**361例通过**。S3标准构建/AEC/PTT通过，app **3,103,792 B（75.175%）**、assets **4,009,384 B（47.796%）**不变，HEAD仍`d603685`。无需重启后端加载采样工具或重新刷机；本轮恢复服务是因实际已无监听。

## 手动启动与停止

不要为查看数据另开一轮相同观测。下次需新一轮时，确认旧观察进程已结束，并使用新输出文件（拒绝覆盖已有文件）：

```powershell
backend\.venv\Scripts\python.exe tools\observe_backend.py --output tools\backend-soak-next.jsonl
```

默认72小时/10分钟；短时冒烟可用`--duration 60 --interval 10`。工具不会自动保持电脑唤醒或设置开机自启，也不会结束已有后端。

前台运行时Ctrl+C会保存中止summary。若需停止本轮隐藏观察进程，先核对PID对应本脚本及本输出，再停止：

```powershell
$run = Get-Content -Raw tools\backend-observer-active.json | ConvertFrom-Json
$worker = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $run.ObserverPID)
if ($worker -and $worker.CommandLine -match 'tools[\\/]observe_backend\.py' -and $worker.CommandLine.Contains($run.Output.Replace('/', '\'))) {
    Stop-Process -Id $run.ObserverPID
}
```

强制结束/关机时，之前flush的行仍保留，但可能没有最终summary，不能将其记为完成。停止观察进程不停止后端，不删除数据。此采样工具只支持Windows开发机；Linux部署资源监控另做，不默认添加系统服务。

## 剩余验收

72小时尚未跑完，期间保持电脑与后端运行、照常语音使用即可；持续采样本身不制造模型调用或测试业务数据。运行结束后检查时长、缺口、进程变化、设备离线段及资源趋势，再决定是否需要针对性复现。设备真实heap/largest/stack、断网闹钟、语音耗时P95等仍是独立真机专项。T11认证/固件OTA、04:00停服补清理及暂缓流式TTS的边界保持。
