# ADR-003 · PTT 按键归属与按下时序

> 状态：**已确认**（2026-11-18）
> 2026-11-21 修订：当前本板交付范围与 BOOT 短按行为以 [ADR-011](ADR-011-manual-ptt-policy.md) 为准：KEY 手动录音、取消迟到建连、60 秒上限；BOOT 只停止/取消、禁用唤醒词。下文预热/维护/兜底等未实现项仍为后续规划，不作为本轮完成项。
> 2026-11-26负责人明确选择“先保持按键现状，只用屏幕返回”：本批设置/主题不补KEY短按/双击；下文双击回主页不可当作当前可用操作。BOOT长按现按ADR-021直接配网，未交付完整维护菜单。
> 修订：v2（2026-11-18）——初版因上游无 Key3 代码把 PTT 暂绑 BOOT；厂商官方资料确认 **GPIO18 按键真实存在**后，PTT 改回 **Key3 主键、BOOT 兜底**。
> 取代：`01-product-design.md` §6.3 初版按键表、`03-tech-plan.md` §3.6 按键表；PWR 关机时长仍以实测为准
> 影响：固件 `app/keys.c`（`PttController`）、板级 `InitializeButtons`（新增 Key3 注册）、T8、维护模式入口

## 1. 问题

产品把 **Key3(GPIO18) 长按**定为唯一的日常交互方式（PTT），并给了 F-09 验收："长按 300ms 判定准确率 ≥98%"。

但 xiaozhi v2.5.2 的板级代码只初始化了 BOOT，没有任何 GPIO18 代码。于是有两个相反的风险：照抄产品设计会写出一颗不存在的键；照抄上游又会让 PTT 挤在 BOOT 上，和"开/关对话""配网"抢同一个键。

## 2. 事实

| 事实 | 来源 |
|---|---|
| xiaozhi 板级只构造了 `Button boot_button_(BOOT_BUTTON_GPIO)`，无任何 GPIO18 代码 | `boards/.../esp32-s3-touch-amoled-2.16.cc` `InitializeButtons` |
| **厂商官方板载资源写明："GPIO 18 按键，支持自定义功能"** | [docs.waveshare.net 板载资源](https://docs.waveshare.net/ESP32-S3-Touch-AMOLED-2.16/) |
| 第三方实机笔记描述上边三颗键：左 BOOT(GPIO0)、中 PWR(AXP PWRON)、右 GPIO18 | [AgentTouch 硬件文档](https://github.com/wentong2022-arch/agenttouch/blob/b2537b6b015a6970b4f57627bac3a83a0ca36f76/doc/01-hardware.zh-CN.md) |
| PWR 接 AXP2101 PWRON，硬件关机；时长：上游注释 4s（`0x27=0x10`）、实机笔记 6s | 同上两处，**冲突待实测** |
| `Button` 类提供 `OnPressDown/OnPressUp/OnLongPress/OnClick/OnDoubleClick` | `boards/common/button.h` |
| 上游已有 `Application::StartListening()/StopListening()`，manual 模式对应 `kListeningModeManualStop`；通道需先 `OpenAudioChannel` | `application.h/.cc` |

结论：**键存在、代码缺**。所以不是"放弃 Key3"，而是补一段按键初始化；BOOT 继续承担它原本的职责，并在极端情况下兜底。

## 3. 选项

| 方案 | 做法 | 代价 |
|---|---|---|
| A. 全部押 Key3 | 新增 Key3 初始化，PTT 只用它 | 若某批次改版删了这颗键，设备直接没有语音入口 |
| B. 全部押 BOOT | 沿用上游唯一已初始化键 | 与单击"开/关对话"、长按配网/维护抢键；产品设计被改写 |
| **C. Key3 主 + BOOT 兜底（采用）** | 默认 `ptt/source=key3`；BOOT 仅在兜底模式或 Key3 自检失败时承担 PTT | 多一个可配置项；维护入口时长随模式变化 |
| D. 触摸长按 PTT | 屏幕任意处长按 | 与列表滚动/长按操作条抢手势，盲操差 |

## 4. 决定

### 4.1 按键映射

**正常模式（`ptt/source=key3`，出厂默认）**

| 输入 | 行为 |
|---|---|
| **Key3 按下（t0）** | 异步**预热音频通道**（TCP+TLS+hello），不开麦 |
| Key3 按住 ≥300ms | `StartListening()`（manual）→ 聆听浮层 + 红点计时 |
| Key3 松开（≥300ms） | `StopListening()` → 发送 `listen stop` |
| Key3 松开（<300ms） | 单击：按覆盖层状态执行（确认卡=撤销 / 横幅=关闭 / 否则=下一页） |
| Key3 双击 | 回主界面 |
| **BOOT 短按** | 开/关对话（上游语义）；覆盖层可见时优先关闭/撤销 |
| BOOT 双击 | 切 AEC（仅调试版） |
| **BOOT 长按 ≥3s** | 进**维护菜单**（含配网 / 恢复出厂 / 硬件自检，见 02-ui-spec §3.9） |
| PWR 短按 | 熄屏 / 亮屏（读 AXP2101 PWRON 中断） |
| PWR 长按 | 硬件关机（AXP2101，**4–6s，待实测**；固件不介入） |

**兜底模式（`ptt/source=boot`）**

- BOOT 按住 ≥300ms = PTT；按下 ≥8s = 维护菜单（避开 PTT 判定）。
- Key3 若仍可用，也同时注册到同一个 `PttController`（不冲突，谁先按下算谁）。

**切换方式**：NVS `ptt/source`，维护菜单里可直接改并写回；H1 实测确认 GPIO18 不可用后，出厂默认改 `boot`（一行配置，不改代码）。

### 4.2 为什么"按下就预热通道"

`OpenAudioChannel()` 要完成 TCP+TLS+hello/hello-ack，通常 300–800ms。等 300ms 判定后再建连，用户已说出一两个字，**首字必丢**。

预热把这段延迟藏在"用户还按着但还没到 300ms"的窗口里；到 300ms 时通道大概率就绪，`listen start` 立即可发。

代价：每次短按也消耗一次握手。缓解：短按后立即关通道；并设 **"上次交互后 60s 内复用已开通道"**，连续说话时第二次按下不再握手。

### 4.3 实现要点

- 板级只加一处：`Button key3_button_(GPIO_NUM_18);` + 注册回调（复用上游 `Button` 类，`iot_button` 默认低有效、带去抖）。
- 抽 `PttController`：`OnDown()/OnUp()/Tick()`，状态 `IDLE → PREHEAT → LISTENING → SENDING`；Key3 与 BOOT 都只调它，**PTT 逻辑不随键变化**。
- 用 `OnPressDown` + `OnPressUp` 自己算时长，不要只依赖 `OnLongPress`：后者跨阈值回调一次，抬起没有对应取消信号，容易与覆盖层操作错乱。
- 录音最长 60s，到点自动 `StopListening` 并发送。
- 聆听期间上滑 >40px 且松手 → `abort` + 丢弃本地缓冲。
- 开机后 **3s 内不响应 Key3/BOOT 长按**：避免"按住 BOOT 上电进下载模式"被当成 PTT。
- SLEEP（熄屏）状态下，按键第一下只亮屏，第二下才进 PTT/覆盖层操作。

## 5. 后果

- **产品文档**：§6.3 按键表按 4.1 重写；F-09 验收对象改为 Key3（BOOT 兜底）；PWR 时长标"4–6s 待实测"。
- **UI**：聆听浮层"松开结束"、确认卡"按键撤销"、横幅"按键关闭"都指 **Key3**；短按 <300ms 不得闪出聆听界面。
- **维护入口**：BOOT 长按 3s（兜底模式下 8s）→ 维护菜单，配置项 `ptt/source` 放在这里。
- **风险**：Key3 与 GPIO18 若被其他外设复用（需看原理图），会影响该键；H1 实测时一并确认。
- **不再有"PTT 无入口"的阻塞风险**：即使 Key3 失效，BOOT 兜底仍可说话。

## 6. 待实测（H1）

| 项 | 怎么测 | 判定 |
|---|---|---|
| GPIO18 按键电气特性 | 万用表/维护页按键测试：静态电平、按下电平 | 低有效、静态高；按下稳定低 |
| 300ms 判定准确率 | 20 次长按 + 20 次单击，串口打 t0/t1 | ≥98%（F-09） |
| 通道预热耗时 | 串口打 `open_begin`/`open_done`，取 20 次 P95 | P95 ≤700ms |
| 首字丢失 | 说"明天下午三点交作业"，看 ASR 是否稳定识别"明天" | 丢首字则加预录缓冲（v0.4） |
| PWR 关机时长 | 秒表，按住到断电 | 记录真实值，回填文档 |

## 7. 验收

- 按住 Key3 300ms：进入聆听 + 红点；松开 1s 内发完 `listen stop`。
- Key3 短按：按覆盖层状态执行，不进入聆听。
- 连续两次 PTT 间隔 <60s：第二次无 TLS 握手日志。
- 把 `ptt/source` 改成 `boot` 后重启：BOOT 长按 300ms 可正常 PTT，Key3 不再触发。
- 上滑取消：后端收不到该段音频。
