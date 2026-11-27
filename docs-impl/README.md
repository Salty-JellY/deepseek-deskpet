# docs-impl · 实现侧文档索引

契约文档（产品/UI/技术/ADR）在 `../dafeiyu-deskpet-docs-v1/`；这里是**实现与交接**相关材料。

| 文件 | 用途 | 什么时候看 |
|---|---|---|
| `../AGENTS.md` | agent 入口：目录分工、命令、硬规则、踩坑清单 | **第一份**，每次开工前扫一眼 |
| `HANDOFF.md` | 交接文档：完成度、模块地图、接口契约、验收清单、待办、排错 | 接手/换人/换 agent |
| `backend-architecture.md` | 后端提供哪些功能（给非开发者解释，含三条连接与消息表） | 讨论"后端该做什么"时 |
| `manage-ui.md` | 局域网助手管理页：登录、人设/声音/能力、API 与回归方法 | 用户自定义助手或修改管理功能时 |
| `voice-latency.md` | 技术方案 §6 的耗时观测实现、日志口径、合成基线与验证 | 排查松键到首句等待时 |
| `tts-streaming-proposal.md` | 同一 TTS 请求边生成边播方案，负责人已选择暂缓 | 后续重新提出优化时审阅，未实施 |
| `agent-tools-proposal.md` | 完整待办与板级 MCP 的需求分析、能力矩阵与已批准方案 | 理解本批范围和后续缺口 |
| `agent-tools.md` | 实际语音工具、确认/撤销/权限/设备回执与真机验收 | 日常使用或排查不能执行时 |
| `fork-patches.md` | 对上游固件的全部改动（8 条）+ 生效命令 + 回退方式 | **改上游之前必看** |
| `emoji-prompts.md` | 鲸鱼娘表情生成 prompt（v3：局部编辑补帧） | 补表情/眨眼/张嘴时 |
| `emoji-prompts-codex.md` | 给 Codex 的整段画图任务书（可直接粘贴） | 生成素材时 |

## 常用脚本（在 `../tools/`）

| 脚本 | 用途 |
|---|---|
| `idf-env.ps1` | 加载 ESP-IDF v6.1.1 环境（每次构建前 `Invoke-Expression`） |
| `serial_log.py` | 抓串口到 `tools/boot.log`，不占终端（`--reset` 会复位设备） |
| `emoji_pipeline.py` | PNG → 去背/归一化 → QOI → SD 包 + assets 兜底 |
| `gen_fonts.py` | 生成字库（数字 C 数组进 app，中文 bin 进 assets） |
| `check_flash_brain.py` | 真实 Flash 的分类、推理、追问冒烟；4 次付费模型请求，公开合成题目，不碰业务库/设备，勿与无网络单测混淆 |
| `check_real_queries.py` | 6 次真实 Flash 分类 + 一次天气源读取；公开合成查询，不写业务库或连接设备，见 ADR-016 |
| `check_agent_tools.py` | 16句公开合成输入的真实Flash选工具；只分类、不执行工具或修改真实业务/硬件 |
| `measure_voice_latency.py` | 临时库/假设备测真实语音链路首包；公开合成输入，最多 9 次 API 调用，不把结果当真机出声或 P95 |

## 文档维护约定

- UI 行为变化 → 同步 `dafeiyu-deskpet-docs-v1/docs/02-ui-spec.md`，并在文件顶部加一行版本变更说明
- 技术/架构决策 → 新建或更新 `docs/adr/ADR-xxx`，不要在对话里"口头定"
- 改上游固件 → 更新 `fork-patches.md`（编号 + 原因 + 回退方式）
- 每次交付 → 在 `dafeiyu-deskpet-docs-v1/README.md` 的状态清单里勾掉/新增
