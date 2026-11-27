# 后端遗留问题核对（2026-11-21）

> **2026-11-26当前状态**：本页保留历史复现，下面“尚未闭环”有旧阶段文字，不能当最新待办。天气/日程/变更推送、MCP、闹钟与夜间基础已分别按ADR-016–019实现；本批又按ADR-022补触摸在途/快照状态确认、入队拒绝与3秒/断线反馈，主题/设置及天气详情也已软件接通。完整当前缺口与未做项以[计划核对](plan-audit-2026-11-26.md)/HANDOFF §7.22为准；旧5秒确认卡、鉴权/OTA/冷启动缓存等仍未交付，不用旧结论重复开已经修完的功能。

> 当前固件 PTT 版获用户“没啥问题”反馈，记基础验机通过；慢网/60 秒/反复断线内存等专项不因此扩充为已实测。
> 第一批方案已获负责人回复“同意，先修后端正确性”，现已实现并通过软件回归；真机语音验收待负责人执行。下表为修复前的直接证据，不代表当前行为。

## 第一批：优先修正确性

| 问题 | 直接证据与影响 | 建议边界 |
|---|---|---|
| 语音完成待办会误改别的条目 | `todos.find_open_by_title` 模糊找不到后选第一条；`pipeline._dispatch(todo_done)` 直接完成。隔离库仅有“交数据库报告”，说“买牛奶完成了”后，报告变成完成态 | 完整标题优先，否则仅唯一的字面子串匹配；无匹配或歧义不修改，明确回复。SQL LIKE 的 `%/_` 不应当被当成用户通配符 |
| 闹钟冒充待办 | `_dispatch` 合并处理 `todo_add/alarm_set`，调用 todos.add。复现 alarm_set 后 added_todos=1、alarms=0；设备尚未实现 alarm.sync 持久化和本地响铃 | 未完成全链路前明确告知“闹钟还没接通”，不写待办、不谎报设好；真正闹钟另开 ADR-004 交付任务 |
| 语音待办总数错误 | todo_list 只取 list_open 默认 5 条，再拿 len 当总数。复现实际 8 条，回复“今天有 5 件” | SQL 完整计数，仍只读/播报少量标题，不加载全表 |
| 重复 stop 会重复执行 | 每个 listen stop 无条件 create_task，旧任务指针被覆盖。复现同一轮重复 stop 后两个活跃流水线任务，且引用同一个 session | 一轮录音只消费一次；未录音、重复 stop 不触发识别/写库 |
| 断线后任务继续运行 | handle_audio 的 finally 只打印统计，没有取消/等待 speaking_task。复现 WS 已断开后仍有 1 个运行中的流水线 | 断线取消并回收本连接未完成任务；已完成写入不承诺自动撤销 |
| 音频与取消状态跨轮共用 | pipeline 接收同一个 AudioSession/payloads/cancel_event；新的 start 清空同一 payloads，未 await 前轮取消；非 listening 时仍 add_packet | 每轮音频/取消标记独立，边界外音频忽略；维持 1000 包容量上限，不加无界缓存/后台队列 |

复现入口：`backend\.venv\Scripts\python.exe tools\audit_backend_state.py`。证据 `tools/codex-backend-audit.log`：

```text
unmatched_completion: unrelated_todo_marked_done=True
completion_reply: 好，交数据库报告 完成了
alarm_set: added_todos=1 alarms=0
spoken_count: actual=8 reply=今天有 5 件：事项0、事项1、事项2 等 5 件
duplicate_stop: active_pipeline_tasks=2 same_session=True
after_disconnect: active_pipeline_tasks=1
```

脚本使用临时 SQLite、假推送/假流水线，清空 API key，不调用模型、不触碰真实待办或设备。现有 `test_find_open_by_title_fuzzy_and_fallback` 甚至将错配回退作为预期；应修业务契约及回归，不能因当前 92 例绿就认为业务完整。

### 第一批修复结果

按表内边界完成，记录 ADR-012/013 与 UI v2.8。错误回退预期已替换；独立测试建表不再依赖 HTTP 用例先运行。完整后端 **123 例通过**（新增 31 例），覆盖真实流水线单次写入、ASR/意图/TTS 等待点取消及连接处理器自身的取消传播。已提交写入不会因取消回滚，同步解码/SQL 也不能在执行中间抢占。

同一隔离脚本修复后结果（`tools/codex-backend-fixed-audit.log`）：

```text
unmatched_completion: unrelated_todo_marked_done=False
completion_reply: 没找到这条待办
alarm_set: added_todos=0 alarms=0
spoken_count: actual=8 reply=还有 8 件待办：事项0、事项1、事项2等
duplicate_stop: active_pipeline_tasks=1 same_session=False
after_disconnect: active_pipeline_tasks=0
```

生产修改仅 `backend/app/todos.py`、`pipeline.py`、`ws.py`；没有改固件/分区、添加设备 RAM 或新增模型请求。构建、部署、负责人验机步骤见 HANDOFF §7.6。

## 第二批：把已有数据接到语音和推送

**2026-11-22 更新：负责人已批准本批方案，以下三条历史缺口已按 ADR-016 完成软件修复。** 武汉今明天气、单日已导入日程、变更推送及控制假成功修复通过 232 例回归、6 次真实分类与天气源读取；KEY/屏幕验收待负责人执行，部署记录见 HANDOFF §7.9。范围查询、异地天气、RRULE 展开仍不支持。

负责人随后将优先级调整为 AI 对话能力：已按 ADR-014 统一 Flash、正式思考回答与有限历史，取消 Hermes 分流（HANDOFF §7.7）。下列真实数据接入/主动推送并未因此完成，保留待办，不能把普通对话的知识推理当作已联网或已读数据库。

- **语音天气/日程仍为占位**：`pipeline._dispatch(query_weather/query_schedule)` 仍给 LLM “当前没有天气/日程数据”，但 weather/calendar 数据模块、HTTP 查询和设备快照都已有真实数据。可以复用缓存和数据库，限量读数据，不必新建服务或持续模型任务。
- **变更缺少主动推送**：天气后台刷新后只记日志；每日待办清理后也只记日志；HTTP ICS 导入后不推 ui.calendar。控制快照主要在重连时发送，因此长期在线设备可能继续显示旧数据。应复用已有后台循环，在变更成功后仅推相关消息。
- **语音查询日期范围不完整**：Intent 只提供一个 when，日程的查哪天/哪段时间尚未端到端接入；需要定清范围后补测试，不应把 ICS 存储存在等同于语音查询完成。

## 尚未闭环与固件遗留

- **待办勾选失败无界面反馈**：固件忽略 SendText 的失败返回值，也没有业务确认，断线/队满仍可能显示本地已勾。需另定回退或待同步方案，纯后端修改不能独自解决。
- **5 秒撤销未闭环**：后端发 ui.confirm，但自建 UI 尚未消费；ack 处理只看 todo-id，不校验撤销期限/是否属于刚创建的确认记录。不能对用户声称现在已经能按键 5 秒撤销。
- **设备控制仍未实现（假成功已修复）**：ADR-016 删除只推 toast 并回复“好”的分支，明确说尚未接通且这次没有执行；真正亮度/音量/切页动作另行交付。
- **真正闹钟/到点提醒**：后端有 alarms 表、版本号与快照；语音建闹钟、设备 NVS 镜像、本地定时响铃、断网响铃还没闭环。
- **夜间电源**：电池供电仍保留上游 300 秒自动关机回调，与 ADR-004 不符；需要负责人批准的上游电源改动。夜间时间契约已有冲突，实施前按 ADR 对齐。
- **PTT 首字/预热、维护/配网、固件 OTA**：语音基础已过验机，首次慢连接仍可能丢首字；这些后续项不等于已完成。
- **部署与资源细节**：音频与开发 HTTP 路由的鉴权尚未同控制通道对齐；正式部署前补齐，不在局域网开发轮直接加完整账号系统。SQLite连接收尾已于2026-11-26修复：初始化/9条旧待办路径先提交或回滚再closing，PRAGMA失败回收；禁GC/保留引用的160次读从160存留降为0、峰值1，15项专项及完整341例通过。见[证据](sqlite-lifecycle.md)/HANDOFF §7.20；这不代表72小时资源曲线已实测。
- **验证欠账**：24/25 条容量边界、多次断线 heap/stack、PTT 慢连接/60 秒真机专项；完整主机测试的 Windows/旧 GCC 环境错误仍存在。

## 建议顺序与预算

第一批、第二批均已按批准范围完成软件修复，第二批已部署并有天气发送日志，KEY/屏幕验收仍待负责人执行。后续候选为首句等待优化、闹钟/提醒、电源与勾选确认，需分别确定范围。两批均不改设备协议/分区/控件、不增加设备 RAM，不引入消息队列或新的模型调用；未闭环项不能因回归通过而标记完成。
