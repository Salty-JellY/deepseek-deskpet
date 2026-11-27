# ADR-002 · 设备↔服务端通道划分与协议真源

> 状态：**已确认**（2026-11-18，经项目负责人确认）
> 取代：`03-tech-plan.md` §4.1 心跳/重连、§4.2 消息表、§4.3"以源码为准"的悬空状态
> 影响：固件 `protocols/`（只加不改）+ 新增 `app/ctrl_channel.cc`、后端 `ws.py`/`ctrl.py`、配网页字段、T3/T5/T9

## 1. 问题

原方案假设"设备与后端是一条常连 WSS：15s 心跳、30s 无 pong 重连、服务端随时下发 `ui.*`、提醒".。核对源码后，这个假设不成立：

- 上游 WS 是**按需连接**：`Start()` 不建连，`OpenAudioChannel()` 才建；对话结束/断线后回到 idle 并关闭（F6）。
- **没有客户端心跳**，也没有重连逻辑；反而有 `IsTimeout()`：**120 秒收不到任何帧就当超时**。
- 通道存在期间电源策略被钉在 `PERFORMANCE`，只有关闭时才回 `LOW_POWER`（F7）。
- 服务端下行类型是固定的 `tts/stt/llm/iot/mcp/notify/alert/custom`（F9），没有 `ui.*`。

同时 §4.2 的消息表里 `hello{fw,board,caps}`、`audio.start/end`、`state`、`toast` 等**全都不存在**；音频帧头也不是 `[1B type][2B seq]`（F5）。§4.3 又写"以源码为准，不要臆造"——协议因此处于既不能实现也不能验收的状态。

## 2. 事实

| 事实 | 位置 |
|---|---|
| `hello` 是**设备→服务端**：`{type,version,features{aec,mcp,glyph_push},transport,audio_params}`；服务端回 `hello{transport,session_id,audio_params}`，10s 内等不到即失败 | `websocket_protocol.cc` |
| 设备上行 JSON：`listen{state:start\|stop\|detect,mode:auto\|manual\|realtime}`、`abort{reason}`、`mcp{payload}`，均带 `session_id` | `protocol.cc` |
| 二进制帧 version 2：8 字节头（`version/type/reserved/timestamp/payload_size`，大端）；version 3：4 字节头（`type/reserved/payload_size`）；`version` 取自 NVS `websocket/version`，为 0 时走裸 Opus | `protocol.h`、`websocket_protocol.cc` |
| 无消息 120 秒 → `IsTimeout()` 为真 → 视为通道不可用 | `protocol.h` `Protocol::IsTimeout` |
| 服务端可发：`tts{state:start\|stop\|sentence_start,text}`、`stt`、`llm{emotion,text}`、`iot`、`mcp`、`notify{audio_url,subtitles[]}`、`alert`、`custom` | `application.cc` `OnIncomingJson` |
| 设备端已有 `StartListening()/StopListening()` 公开接口，PTT 可直接用（manual 模式） | `application.h`、`application.cc` |
| 上游还支持 MQTT 协议（由 OTA 配置决定），本项目不用 | `application.cc` `InitializeProtocol` |

## 3. 选项

| 方案 | 做法 | 风险 |
|---|---|---|
| A. 把音频通道改成常连 | 不关连接、加心跳、手动把 PERFORMANCE 降回 LOW_POWER、JSON 分发加 `ui.*` 分支 | 改上游状态机与电源语义；120s 超时与 PERFORMANCE 是两个必须改的点；上游升级易冲突 |
| **B. 双通道（采用）** | 音频通道完全沿用上游；另开一条常连控制通道跑业务 | 多一条 TLS（内部 RAM 约 35–45KB/条，需实测） |
| C. 控制走 MQTT | 复用上游 MQTT 协议 | 需要 broker；上游 MQTT 协议绑定小智服务端，改造量更大 |

选 B。核心理由：**把"音频会话"和"业务推送"解耦**。音频通道的生命周期、电源模式、超时语义都归上游；业务推送的可靠性归我们自己。两者互不牵连，出问题好定位。

## 4. 决定

### 4.1 两条连接

| 通道 | 端点 | 生命周期 | 载荷 |
|---|---|---|---|
| 音频通道 | `wss://<host>/ws?device_id=<id>` | PTT 按下开启、对话结束关闭（上游语义不变） | 上游 JSON + 二进制 Opus |
| **控制通道** | `wss://<host>/api/v1/device/ctrl?device_id=<id>` | 开机连上后**常连**，指数退避重连 | 仅 JSON，业务消息 |

两条都用 `Authorization: Bearer <device_token>`；控制通道额外带 `Device-Id: <mac>`、`Protocol-Version: 1`。

### 4.2 控制通道协议（本项目自定义，与上游无关）

**设备 → 服务端**

| type | 字段 | 说明 |
|---|---|---|
| `hello` | `fw`, `board`, `caps[]`, `tz` | 连接后第一条；`caps` 如 `["ui","ptt","alarm"]` |
| `ping` | `ts` | 每 **20s** 一次 |
| `state` | `battery`, `charging`, `rssi`, `screen` | 每 60s 或变化时 |
| `ack` | `id`, `ok`, `detail?` | 确认已执行（提醒已播/待办已勾/闹钟已响） |
| `event` | `name`, `value` | 按键、切页、勾选等交互埋点 |

**服务端 → 设备**

| type | 字段 | 说明 |
|---|---|---|
| `pong` | `ts` | 回 ping |
| `ui.todo` | `date`, `items[]`, `total?`, `open_count?` | 完整替换显示窗口，最多 24 条 + 全部计数；见 ADR-009 |
| `ui.calendar` | `month`, `events[]`, `days[]` | 月视图 + 当日摘要 |
| `ui.weather` | `now`, `today`, `days[]`, `stale` | 天气 + 是否过期 |
| `ui.prompt` | `text` | 主界面提示行 |
| `ui.mode` | `screen` | 强制切页（收到提醒时） |
| `ui.confirm` | `id`, `when`, `what`, `ttl_ms` | 待办确认卡；设备回 `ack` |
| `reminder` | `id`, `kind`, `title`, `at`, `lead_s` | 到点提醒；设备本地响铃 + 横幅 |
| `alarm.sync` | `version`, `items[]` | 全量闹钟表（≤20 条），设备写 NVS |
| `toast` | `level`, `text` | 错误/提示，3s 自动消失 |
| `ota.offer` | `version`, `url`, `sha256`, `size` | 有新版时下发；设备走 `esp_https_ota` |
| `error` | `code`, `msg` | 业务错误，见 §4.4 |

**`alarm.sync` 的 version**：按设备单调递增，与 alarms 变更在同一事务内 +1；设备以「收到的 version ≠ 本地 ver」为写入条件（不是只认大于），重连后服务端无条件补发全量快照。完整语义见 [ADR-004](ADR-004-alarm-and-power-ownership.md) §4.1。

**`ui.todo` 的容量（2026-11-21 补充）**：设备最多显示 24 条，后端保留全部；`total/open_count` 为完整计数。重连完整替换显示窗口及计数，不传入无界列表；兼容性与详细字段见 [ADR-009](ADR-009-bounded-todo-display.md)。

**重连**：指数退避 1→2→4→8→15→30s（上限 30s）。重连成功后服务端必须重发**全量快照**（`ui.todo`/`ui.calendar`/`ui.weather`/`ui.prompt`/`alarm.sync`），不做增量补偿。

**心跳**：设备 20s 发 `ping`，30s 未收 `pong` 即主动断开重连。控制通道**不设**上游那种 120s 静默超时（服务端可以主动发消息）。

**连接执行与资源上限（2026-11-21 补充）**：使用一个固定 4 KiB 栈任务与 4×256 B 非阻塞发送队列；所有者统一回收连接，断线不重放旧操作。hello 在 Connect 成功返回后发送，匹配的 pong 才刷新超时。停止、代次隔离与实际预算见 [ADR-010](ADR-010-control-channel-owner.md)。

### 4.3 音频通道（照抄上游，不新增字段）

- 连接后设备发 `hello`，服务端 10s 内必须回 `hello`，否则设备判失败。
- 设备发 `listen{state:"start",mode:"manual"}` 开始，`listen{state:"stop"}` 结束。
- 服务端发 `tts{state:"start"}` → 二进制 Opus 包 → `tts{state:"stop"}`。
- 二进制帧统一用 **version 3**（4 字节头，`type=0` 表示 Opus），在配网页把 `websocket/version` 写 3。选 3 的理由：头更短、无 32 位时间戳（本项目用不到服务端 AEC）。

音频轮次与取消语义补充见 [ADR-012](ADR-012-audio-round-ownership.md)：同一轮 stop 只消费一次，start/abort/断线取消并等待旧任务，各轮数据与取消位独立；不增加线上字段。

### 4.4 错误码（控制通道 `error.code`）

| code | 含义 | 设备表现 |
|---|---|---|
| `auth_failed` | token 无效 | 显示"设备未授权"，进配网页 |
| `rate_limited` | 触发限流 | toast + 下次退避 |
| `upstream_timeout` | ASR/LLM/TTS 超时 | toast"没听清/网络慢"，回 idle |
| `asr_empty` | 识别为空 | 播"没听清"，不猜 |
| `intent_low_conf` | 意图置信度低 | 播"再说一次"，不写库 |
| `storage_error` | 落库失败 | toast"稍后再试"，不谎报成功 |

### 4.5 为什么业务消息不塞进音频通道

- 音频通道在闲置时是**关闭**的，塞进去等于做不了推送。
- `notify` 虽能播服务器音频，但它依赖音频通道打开，且要先下载音频 URL，延迟不可控；提醒要的是"立即响"。
- 业务消息混进上游 JSON 分发，会让 `audio/`、`protocols/` 的改造边界失控（违反 PROMPT 第 3 条）。

## 5. 后果

- **固件**：`net_task` 管两条连接；控制通道实现放新增的 `app/ctrl_channel.cc`，不改 `protocols/` 原有逻辑（只在 `main.cc` 启动时注册）。
- **后端**：两个 WSS 端点、两套路由；`ws.py`（音频）+ `ctrl.py`（控制）。业务数据只走控制通道，音频端点只做语音链路。
- **配网页**：需填控制通道地址与 token（默认预置，允许改）。
- **电源**：控制通道常连不改变上游 PERFORMANCE 语义（它只在音频通道打开时生效）。
- **内存**：两条 TLS 同时存在只发生在"对话进行中"。`待实测 H4`：若内部 RAM 余量 <40KB，退回方案 A（单通道常连），并把改动限制在 `OnAudioChannelClosed`、`IsTimeout`、电源回落三处。

## 6. 待实测

| 项 | 怎么测 |
|---|---|
| 双 TLS 内部 RAM | 对话中打印 `heap_caps_get_free_size(MALLOC_CAP_INTERNAL)`，要求 ≥60KB |
| 控制通道在 light sleep 下的推送延迟 | 服务端每 5s 发 ping，设备记录接收间隔；目标 <1.5s |
| 上游 `IsTimeout` 是否影响控制通道 | 不涉及（不同连接），但需确认 WiFi 断线回调不误关控制通道 |
| `websocket/version=3` 是否被服务端正确解析 | 用 Python 假服务端回环验证 |

## 7. 验收

- 设备 idle 时服务端下发 `ui.prompt`，3 秒内屏上更新。
- 拔网 30 秒再恢复：控制通道 30s 内重连并收到全量快照；音频通道在下次 PTT 时正常建立。
- 音频链路行为与上游一致：`listen start/stop`、`tts start/stop`、二进制帧解析无 warning。
- 协议附录（本文 §4）与后端代码逐字段一致；`03-tech-plan.md` §4 整节替换为"见 ADR-002"。
