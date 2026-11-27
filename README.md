# 大肥鱼桌宠

基于 Waveshare ESP32-S3-Touch-AMOLED-2.16 的桌面AI时钟，配套FastAPI后端。支持按键对话、待办、闹钟、天气、月历和轻量管理页。

## 使用入口

- [用户使用手册](docs-impl/user-manual.md)：按键、语音例句、人设与音色、配网。
- [操作与维护手册](docs-impl/operations-manual.md)：部署、日志、备份与排错。
- [开发交接](docs-impl/HANDOFF.md)和[开发规则](AGENTS.md)。
- [产品与技术文档](dafeiyu-deskpet-docs-v1/README.md)。

## 仓库结构

本项目使用一个Git仓库；`firmware/`是普通源码目录，不是子模块。直接克隆即可获取固件、后端、文档和自建工具：

```text
firmware/                  ESP-IDF固件及运行所需的字库、表情、铃声素材
backend/                   FastAPI后端、管理页、测试
dafeiyu-deskpet-docs-v1/     产品、UI、技术方案与ADR
docs-impl/                 实现记录与使用维护文档
tools/                     素材生成、构建环境、串口及观测工具
```

不跟踪本机密钥、管理口令、业务数据库、Python虚拟环境、浏览器配置、构建产物和临时日志。它们须按维护手册在本机配置；已有本地文件不会因本次仓库合并被删除。

## 开发与提交

固件使用ESP-IDF v6.1.1。`tools/idf-env.ps1`记录当前Windows工具链路径，换电脑需按实际安装路径调整。中文字体与表情二进制在`firmware/main/assets/extra/`中纳入版本；不需要每次克隆都重新生成。ESP-IDF管理的依赖在构建时获取。

在项目根目录加载环境并构建：

```powershell
$setup = Get-Content -Raw tools\idf-env.ps1
Invoke-Expression $setup
cd firmware
python scripts\build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16
```

在项目根目录统一提交、推送：

```powershell
git status
git add -A
git diff --cached --stat
git commit -m "描述本次修改"
git push origin master
```

不要在`firmware/`里重新执行`git init`或另建嵌套仓库。原固件上游来源及14处补丁见[补丁清单](docs-impl/fork-patches.md)。本地历史备份和迁移说明见[仓库迁移记录](docs-impl/repository-layout.md)。
