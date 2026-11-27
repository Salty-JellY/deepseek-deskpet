# T13 · SQLite连接生命周期修复（2026-11-26）

对应技术方案§5.1/§10/T13，以及后端审计的“SQLite连接依赖回收”遗留项。本批是既有close责任的缺陷修复，不改变表结构、事务语义、设备协议、UI或每日04:00清理规则，不新增ADR或设备资源。

## 问题与实现

`sqlite3.Connection`的上下文管理器负责提交/回滚，不负责close。旧`db.init_db`及9个旧待办路径仅使用`with connect()`，连接释放依赖Python对象回收。日程、闹钟、工具、天气、配置等现有路径已显式closing，本批不重复改写。

初始化及旧待办路径改成`with closing(connect()) as conn, conn`：按逆序先提交/回滚事务，再关闭连接；保留原返回值、rowcount及异常传播。连接工厂在PRAGMA初始化失败时先关闭已打开的连接再抛出原异常。仍按次打开连接，不引入连接池、常驻任务、缓存或运行期计数器。

## 隔离证据

`backend/tests/test_db_lifecycle.py`连接真实临时SQLite，以连接子类记录显式close，并保留连接对象引用；全部与业务库隔离，不调用模型或天气服务。

- 修复前15项失败，日志`tools/codex-sqlite-lifecycle-before.log`。关闭GC并保留引用的160次读取后：未显式关闭160个、峰值160个。
- 修复后同样15项通过，日志`tools/codex-sqlite-lifecycle-after.log`：未关闭0个、峰值1个。覆盖初始化、9条待办路径、缺失事项、SQL/PRAGMA失败，以及延迟外键导致提交失败时的回滚和关闭；原勾选与版本触发器都回滚，成功写入对新连接可见。
- 此处的160是控制对象回收条件下的隔离结果，不是线上进程实时句柄增长或72小时泄漏测量。它证明调用方不再依赖GC关闭连接，不能据此宣称整个服务无泄漏。

复现命令（仓库根目录）：

```powershell
backend\.venv\Scripts\python.exe -m pytest -o addopts='' backend/tests/test_db_lifecycle.py -q -s
```

完整后端341例通过，日志`tools/codex-sqlite-lifecycle-pytest.log`。固件源码未变，仍按项目规则做标准构建和AEC/PTT检查，精确体积与部署记录见HANDOFF §7.20。无需重新烧录设备。

## 未完成边界

72小时稳定性、真实后端RSS/句柄曲线、设备重连heap/stack、断网闹钟等仍须专项；不将本项修复记成T13整体通过。Token/认证与完整OTA仍需独立方案，流式TTS继续暂缓。停服跨过04:00的补清理未实施，清理规则保持负责人原要求。
