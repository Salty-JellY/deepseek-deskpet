# 语音首包耗时：实现、基线与验收

> 对应 `03-tech-plan.md` §6 延迟预算、HANDOFF §7.7 整段 TTS 遗留。
> 本批只补耗时观测，不改变业务、会话、模型参数、设备协议或音频发送节奏。

## 实现方式

- `backend/app/ws.py`：服务端接受有效 listen stop 时记录单调时钟，随本轮 AudioUtterance 传递；首个非空 Opus 包的 send_bytes 成功返回后记录首包。
- `backend/app/latency.py`：每轮一个 8 位追踪编号，ContextVar 隔离同时进行的请求。固定数量的阶段计时，finally 中记录成功、错误、取消或异常；取消继续传播，记录后释放上下文。
- `pipeline.py`：观测 prepare/decode/wav/asr/intent/answer（普通聊天）或 action（业务）/tts/encode/downlink。耗时为墙钟时间，网络等待计入所属阶段；没有增加请求、常驻任务或数据库记录。
- `tts.py`：记录现有迭代器首个非空音频块返回耗时，保持现有 8192 B 块大小。它不是网络首字节 TTFB。
- 新日志仅记录编号、设备、轮次、数值与状态；不附加识别文字、回答、人设、音频或凭证。原有业务日志是否包含文字是另一项现状，不将本批描述成日志全量脱敏。

## 读日志

`voice first_audio: {JSON}`：首包成功发送时立即记录。`first_audio_ms` 从服务端收到 stop 到首次成功发送，包含任务排队；不等于设备已经发出声音，不包括设备松键到 stop 到达服务器的网络时间。

`voice timing: {JSON}`：每轮结束/取消/失败时记录。相同 trace 关联首包与最终状态；first_audio_ms 缺失表示没有观察到成功发送首包，不能记作 0ms。outcome=error 的兜底音频即使发出了包也不记成成功轮次。

| 字段 | 含义 |
|---|---|
| queue_ms | stop 接受到处理任务开始 |
| asr_ms / intent_ms | 整次 ASR、分类调用，含网络和解析 |
| answer_ms / action_ms | 普通回答或业务处理，互斥使用 |
| tts_first_chunk_ms | TTS 阶段开始到现有迭代器首个非空音频块返回 |
| tts_ms | 取回整段 PCM 的耗时 |
| encode_ms | 整段 PCM 编 Opus 的耗时 |
| first_audio_ms | stop 接受到首个音频包成功发送 |
| downlink_ms | 音频按节奏发送的耗时，含正常播放时长 |
| total_ms | stop 接受到本轮服务端处理结束；不能当作首句等待 |

根目录查看已部署服务的观测日志（不抓串口）：

```powershell
Select-String -Path tools\codex-latency-backend.err.log -Pattern 'voice first_audio:|voice timing:'
```

## 公开合成基线（2026-11-22）

`tools/measure_voice_latency.py`：一次 TTS 生成公开问题音频，再分别以关闭/开启思考的 80 字配置走真实 ASR→分类→回答→TTS→Opus→节流；临时数据库、假设备、丢弃下行，无硬件/用户音频/业务配置读写。最多九次付费 API 调用，不自动重试。

合成输入约 3.8 秒，使用工具生成的 20ms Opus，与真机 60ms 上行不同，因此不用于评价 PTT、上传、设备缓冲或实际出声。每种配置只有一条样本，回答内容/长度也不同；不是 P95、性能对比实验或速度承诺。

| 样本 | ASR | 分类 | 回答 | TTS 首块 / 全段 | 编码 | 首包等待 | 全轮结束 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 思考关闭，74 字 | 2531ms | 1141ms | 1906ms | 1500 / 3734ms | 110ms | 9422ms | 23969ms |
| 思考开启，62 字 | 2281ms | 1938ms | 2094ms | 2562 / 3843ms | 79ms | 10235ms | 21906ms |

证据：`tools/codex-latency-live.log`。首块返回后仍等待完整 TTS 的部分分别为 2234 / 1281ms；这是流式 TTS 的候选优化空间，不代表实施后一定节省同样时间。ASR、分类与回答也占明显时间，流式 TTS 不能单独保证文档原目标 2.5 秒。

## 验证与交付边界

`tests/test_latency.py` 覆盖时钟精度、首包/总时长区别、发送失败与 0 包不误报、错误兜底不标成功、取消传播、并发上下文隔离、真实 TTS 迭代器首块钩子、stop 时间戳位置。完整后端 239 例通过；构建与 AEC/PTT 检查通过，app/assets 不变。

当前阶段为观测与基线；负责人已选择“先保留耗时观测，暂不改播放”，流式TTS暂缓。ADR-017另行批准工具规划路径；没有据此修改播放或默认思考设置。HTTP连接复用等后续优化仍需单独方案。

观测版已在现有后端启用，`/health` 与 `/manage` HTTP 200。最后核验设备暂未在线，因此真实 KEY/实际出声仍未验收；下次连接后自动记录，无需刷机或抓 COM3。
