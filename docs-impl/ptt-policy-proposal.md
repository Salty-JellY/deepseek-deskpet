# PTT 策略与松键取消方案

> 2026-11-21；状态：**负责人已确认“同意，先做好按键说话”，已实施，待真机**。具体生效决定见 [ADR-011](../dafeiyu-deskpet-docs-v1/docs/adr/ADR-011-manual-ptt-policy.md)，本文保留提案与审计背景。
> 范围依据：HANDOFF §7 下一项、PROMPT 的按键说话/平时不聆听要求；变更前遵守负责人“改机制先拍板”的约定。

## 已核对的事实

- KEY 控制器在 300ms 阈值后调用 Application::StartListening，松手调用 StopListening；该路径明确使用 manual 模式。不能把 KEY 的行为笼统描述成 AEC 一开就 realtime。
- 上游板级 BOOT 单击调用 ToggleChatState；Application 的默认模式在 AEC 开启时为 realtime。当前构建还启用了 AFE 唤醒词，唤醒路径也使用默认模式。
- 后端 `ws.py` 在 listen stop 后才启动识别流水线，没有实现 realtime 的流式识别/静音断句。它目前将音频载荷列表限制为 1000 包，不能据此声称载荷列表无限增长；但该截断也不等于设备 60 秒主动停止录音。
- Application 的事件循环先处理 START、后处理 STOP、最后处理 Schedule。START 可先把设备置为 connecting 并排队 ContinueOpenAudioChannel；STOP 只处理 listening 等状态，不取消 connecting；延后的连接继续设置 manual/listening。
- `python tools/audit_ptt_release.py` 提取并编译实际 Application 方法，用最小状态/网络替身复现上述顺序。结果：`release-during-connect: state=listening stop_messages=0 reproduced=yes`，见 `tools/codex-ptt-release-audit.log`。这是源代码路径复现，尚未在硬件上人为制造慢连接测量；没有改生产代码。

## 建议实施范围

1. 日常只用 KEY：按住 ≥300ms 开始，松开发送；播报中按住按键仍可打断并开始新的手动录音；AEC 保留。
2. 禁用唤醒词；BOOT 正常模式下短按只停止/取消，不再开启自动对话，保留启动阶段进入配网的原有分支。维护菜单和 BOOT 兜底模式本轮不宣称已实现。
3. 用可取消的 PTT 请求标记，在建连前、建连完成后及开始录音前检查按键请求是否仍有效。松键后不得因迟到的建连结果重新聆听；空录音不送识别。
4. 录音最长 60 秒，计时从实际开始聆听算起；到点停止并要求松键后才接受下一次长按，防止同一次长按反复开始。
5. 复用现有 20ms 轮询，只增加少量状态/时间字段，不新增任务、音频缓存、服务端 VAD 或持续流式模型调用。

## 预计改动与边界

- 自建 `main/app/ptt_controller.*`：录音时长与一次按压只能触发一次；应用未能开始录音时记录真实原因。
- 上游 `main/application.{h,cc}`：PTT 请求/取消检查与 BOOT 停止入口；尽量增加接口，保持其他板型默认逻辑。具体落点在批准后细化，不借此重写全局状态机。
- 本板既有板级文件：BOOT 正常模式短按绑定停止入口；本板构建配置禁用唤醒词，使用构建入口提供的语义配置，不手改 sdkconfig。
- 先阅读并追加 `fork-patches.md`，新增/修订 ADR，UI 有变化同步 `02-ui-spec.md`。不改分区、音频参数、显示页数、控制协议。
- 通道预热、首字缓冲、上滑取消、维护页等 ADR-003 尚未实现的条目仍单独列待办，不把本轮 PTT 基础修复说成完整 ADR-003 验收。

## 验证与交付

- 主机回归覆盖短按、300ms 阈值、慢连接期间松键、连接失败、播报打断、60 秒上限、持续按住不会重触发、松键重按恢复。
- 标准固件构建、AEC 检查、后端全套测试，报告 app/assets 和新增静态 RAM。
- 硬件操作由负责人执行；重点检查“按下→松开→手离开后不再开麦”、正常一句话和播报中再次按键。日志必须能区分 requested / connecting / listening / released / timed_out / cancelled。
