# 助手管理页 · 使用与接口

> ADR-015 已获负责人批准。局域网管理页，无额外服务；固件无需重新烧录。

## 打开与登录

后端运行时，本机打开 `http://127.0.0.1:8000/manage`；手机用电脑当前 WLAN 地址，例如 `http://192.168.6.191:8000/manage`（必须可达同一局域网）。

未设置 `DESKPET_ADMIN_TOKEN` 时，首次启动在 `backend/data/manage-token.txt` 自动生成管理口令。项目根目录运行下列命令复制，然后粘贴到登录框：

```powershell
Get-Content -Raw backend\data\manage-token.txt | Set-Clipboard
```

如果改变了 DESKPET_DB_PATH，口令文件位于实际数据库同目录；若设置 DESKPET_ADMIN_TOKEN 则使用该环境变量，不使用自动文件。不要把真实口令贴到对话、日志、URL 或仓库。页面刷新后需要重新输入，浏览器不持久保存口令。

## 设置行为

1. 选择/输入设备 ID 并加载。设备离线也能保存，下次语音请求使用配置。
2. 名称 1–40 字，人设 Prompt≤2000 字符；用于角色、称呼和表达偏好，不取消业务校验。
3. 海星 stella / 暗潮 tide 两种音色。试听使用当前表单选项，不需要保存，在浏览器播放；调用语音服务会产生少量费用。
4. 正式回答可开关深度思考，最多 80–400 字；模型仍为 Flash，分类始终关闭思考。
5. 待办与闹钟各有查询/修改两项开关，分别覆盖相应工具（包括确认删除与撤销），设备触摸勾选照常。关闭闹钟语音权限不会停用已有本地闹钟；需先明确停用并等设备确认。旧配置默认闹钟权限开启；见[工具手册](agent-tools.md)和[闹钟手册](alarms.md)。
6. 保存或恢复默认均清空该设备的近期历史；清空近期对话仅清历史，不改人设/声音。保存从下一轮处理生效，已在 ASR/模型/TTS 中的轮次使用旧配置，结束后不会回写已失效历史。
7. 多个页面同时编辑，版本过期返回冲突；重新加载后再编辑，不静默覆盖。模型 API Key 不提供给页面，也不通过页面修改。

对话仍为最多 6 轮/6000 字、闲置 10 分钟过期；后端最多 16 个设备配置。普通对话联网/代码执行仍未接通；本地闹钟须配套ADR-019固件，不因页面保存自动启停。

## API（全部需独立管理 Bearer 口令）

| 路径 | 行为 |
|---|---|
| GET `/api/manage/overview` | 已知设备/在线状态、默认配置、模型与官方音色；最多 32 个设备选项 |
| GET `/api/manage/profile?device_id=` | `{device_id,revision,profile}`；未配置返回 revision=0 的默认值 |
| PUT `/api/manage/profile?device_id=` | 完整 profile 字段 + revision；成功返回新版本并清历史 |
| POST `/api/manage/profile/reset?device_id=` | `{revision}`，恢复默认并清历史 |
| POST `/api/manage/memory/clear?device_id=` | `{revision}`，保留设置、递增版本、清历史 |
| POST `/api/manage/voice-preview` | `{voice_id,text}`，返回 audio/wav；≤80 字、单并发、20 秒、≤2 MiB |

配置字段：`name/persona/voice_id/thinking/reply_limit/todo_read/todo_write/alarm_read/alarm_write`。严格类型/范围校验，额外字段拒绝。成功配置接口响应 no-store；无口令 401，跨 Origin 403，版本冲突 409，非法字段/容量 422，试听忙 429，上游失败 502、总时限 504。

## 源码与验证

- `backend/app/manage.py`：页面/口令/API/有界试听。
- `backend/app/profiles.py`：不可变配置、SQLite 读写/版本比较；`conversation.clear` 与流水线版本校验防旧任务回填。
- `backend/app/static/manage.{html,css,js}`：无构建步骤的本地网页，无外部依赖；口令只在脚本闭包内存中。
- `tests/test_manage.py`、`test_llm.py`、`test_pipeline.py`：管理契约、Prompt/思考/长度/音色与动态保存边界。
- `tools/manage_ui_qa.py serve/check`：仅在 127.0.0.1:8011 启动隔离库/假音频；已有 Edge 调试端口 9237，独立 profile=`tools/manage-browser-profile`。不得把它当生产服务；QA 结束停止测试服务和浏览器，不占用 8000。
- 浏览器证据：`tools/codex-manage-browser.log`、`tools/manage-desktop.png`、`tools/manage-mobile.png`；涵盖错误口令/登录、加载设备、保存、选择声音试听、清记忆、默认恢复和刷新后重新登录，桌面/390px 手机无横向溢出、JS 异常 0。
- 后端测试 `tools/codex-manage-pytest.log`，标准固件与配置检查 `tools/codex-manage-firmware.log`。正式服务日志 `tools/codex-manage-backend.log` / `.err.log`。
- 2026-11-22 已启用正式管理页，健康检查通过、设备重新上线。真实两种音色 API 与 Edge 音频解码通过，见 `tools/codex-manage-live-preview.log`；实际音频约 2.64 / 2.52 秒。上游流式 WAV 头不提供准确总帧数，验证按实际 PCM 帧数计算时长。AEC/PTT 补验见 `tools/codex-manage-config-check.log`；临时 QA 服务与专用浏览器均已停止。

页面、配置与试听全部在后端，不改变固件 app/assets 和静态 RAM；首句 TTS 流式播放、更多音色/声音克隆仍不在本版范围。

ADR-017 后业务回执为完整播报操作结果/删除确认可超过普通回答的较短长度设置，总计仍≤400字。普通聊天继续服从80–400字设置。清聊天历史不删除待办、不等于待办撤销；修改开关关闭后不能通过确认/撤销绕过权限。
