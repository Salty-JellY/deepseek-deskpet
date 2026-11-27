# 单仓库迁移记录

日期：2026-11-27。负责人授权“统一成一个仓库，然后提交”。

## 原因和结果

原根仓库把`firmware`记录为模式160000、提交`d603685ee4c6367aa7610413cf252e09fdc18d25`的gitlink，没有`.gitmodules`或对应个人固件远程仓库；根仓库推送不会上传嵌套仓库源码及其未提交改动。GitHub因而显示不可访问的固件入口。

本次将固件改为普通目录，与后端、文档、工具统一由根仓库管理。保留原有根仓库历史，不强制推送、不改写旧提交；新增提交包含完整当前固件工作区，包括主题、待办确认、离线缓存等此前未提交代码。

## 本地备份

`.repo-backups/20261127-monorepo/`已加入忽略规则，只保留在本机：

- `root-history.bundle`、`firmware-history.bundle`：迁移前两个仓库所有引用的完整历史，已执行`git bundle verify`。
- `root-index`、`firmware-index`：迁移前索引。
- `root-working.patch`、`firmware-working.patch`：迁移前已跟踪文件相对HEAD的变化。
- `firmware-working-tree.zip`、`firmware-files.json`：固件当前源码、未跟踪源码和运行素材快照及文件清单。
- `firmware.git/`：原固件Git元数据，移出源码目录留存。
- `manifest.json`：备份文件大小和SHA256。

需要查看旧固件历史时，可以执行：

```powershell
git --git-dir=.repo-backups/20261127-monorepo/firmware.git log --oneline -10
git bundle verify .repo-backups/20261127-monorepo/firmware-history.bundle
```

旧固件提交仍保存在本地备份中，未将其历史并入根仓库提交链；旧短提交号用于追溯迁移前版本，不能假定能从GitHub根仓库链接访问。不要把备份目录复制回`firmware/.git`继续开发。

## 跟踪范围

纳入固件源码、自建模块与测试、后端及管理页、产品/技术/使用文档、素材源图、运行时字库/表情/铃声和构建工具。固件现有的`*.bin`忽略规则对`main/assets/extra/*.bin`明确放行，避免源码有了但刷入后缺素材。

从当前索引移除浏览器配置、测试临时目录、构建临时文件、原厂完整Flash备份、日志/录音探针、下载的工具程序和重复生成的SD素材包；本地文件保留。密钥、口令和数据库继续不跟踪。

**从当前提交移除不等于从旧历史清除。** 之前提交中的浏览器数据、Flash备份等仍可能通过旧提交访问。如果这些历史已推送，需另行处理已泄露凭据和历史清理；本次不擅自改写历史或强制推送。

以后在根目录执行`git add`、`git commit`和`git push origin master`。部署仍按操作维护手册；本次只整理版本管理，硬件功能和分区不变。

迁移后标准固件构建、AEC/PTT检查与后端361例通过；app 3,121,008 B（75.592%），assets 4,004,068 B（47.732%），两个产物SHA256与迁移前相同。1819项固件工作区备份逐字节比对无变化，运行素材完整；无需为仓库迁移重新刷机。整体导入保留原上游空白格式，不批量重排其源码。
