# fork patch 清单（我方对 `78/xiaozhi-esp32` 的刻意偏离）

> 原则：每条补丁**单独提交**，附 diff 摘要与回退方式，便于跟上游合并时识别。
> 上游基线：`v2.5.2`（本仓库为 tarball 导入 + git 基线提交，`upstream` remote 待补历史）。

| # | 补丁 | 依据 | 状态 | 回退方式 |
|---|---|---|---|---|
| 1 | `main/audio/audio_service.h` 的 `AS_OPUS_ENC_CONFIG` 关掉 DTX（`.enable_dtx = false`） | ADR-001 §4.7：DTX 在静音段不发包，服务端解码会缺帧，时长统计与 ASR 尾音都受影响 | ✅ 已应用（`365bfc4`） | 改回 `true`，代价是静音段丢帧 |
| 2 | `main/Kconfig.projbuild` 的 `USE_DEVICE_AEC` depends 白名单加入 `BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16` | ADR-005：上游漏了本板，`CONFIG_USE_DEVICE_AEC=y` 被静默丢弃 | ✅ 已应用（`744e1a6`） | 删掉该 token；构建门禁会立刻报错 |
| — | 构建门禁 `scripts/check_aec.py`（新增，非上游文件） | ADR-005 §4.2：同类"符号被依赖静默丢弃"必须在构建后失败 | ✅ 已添加（`bf6a00f`） | 删除文件并去掉调用 |
| 3 | 板级 `config.json` 的 `sdkconfig_append` 增加 `CONFIG_LV_USE_FS_MEMFS=y` | 中文字库改成 assets 里的 LVGL bin，需要用 `lv_binfont_create_from_buffer`（依赖 MEMFS） | ✅ 已应用（`df544a0`） | 删掉该行；字库回退为编进固件的 C 数组 |
| 5 | 板级 `esp32-s3-touch-amoled-2.16.cc`：**自建 LVGL indev**，在喂坐标前做软件映射（`TOUCH_SW_MIRROR_X=0`、`TOUCH_SW_MIRROR_Y=1`） | 这颗 CST9217 **不认 `tp_cfg.flags.mirror_x/y`**（改 0/1 行为不变）；实测驱动返回 `y_raw = 479 - y_display`，X 轴已与显示一致。用驱动标志改不动，只能软件翻 Y | ✅ 已应用（`165909a`） | `TOUCH_SW_MIRROR_*` 置 0 即回到"点不准/左右反"，纯坐标映射，不影响显示 |
| 4 | `main/CMakeLists.txt`：给 `lvgl__lvgl` 加编译定义 `LV_FS_MEMFS_LETTER=65`，并把 `DEFAULT_ASSETS_EXTRA_FILES` 指向 `main/assets/extra` | LVGL 的 Kconfig **没有暴露** `LV_FS_MEMFS_LETTER`（默认 `'\0'` 会 `#error "Invalid drive letter"`）；extra files 让字库 bin 进 assets 包 | ✅ 已应用（`df544a0`） | 去掉编译定义则 MEMFS 编译失败；去掉 extra dir 则字库不打包 |

## 验证记录（2026-11-18）

- 打补丁前：`sdkconfig` 里既无 `CONFIG_USE_DEVICE_AEC=y` 也无 `is not set`（符号不可见）。
- 打补丁后：`CONFIG_USE_DEVICE_AEC=y`、`CONFIG_USE_AUDIO_PROCESSOR=y`、`# CONFIG_USE_SERVER_AEC is not set`，
  `python scripts/check_aec.py` 退出码 0。
- 体积（ADR-005 §5 要求记录）：`xiaozhi.bin` = **2,952,736 B**（2.816 MB），
  `merged-binary.bin` = **11,374,505 B**（10.848 MB）；与补丁前两次构建的四舍五入值（2.82 / 10.85 MB）一致，
  即两条补丁带来的增量 **< 10KB**（精确基线需要一次干净重建，待 T1 记录）。


## 说明

- `check_aec.py` 只读 `sdkconfig`，不修改任何生成产物（遵循 `firmware/AGENTS.md`）。
  ADR-005 原文写的是 `check_aec.sh`；本项目在 Windows 上开发，改用 `.py` 保证两个平台行为一致。
- 新增文件（`scripts/check_aec.py`、未来的 `main/ui/`、`main/app/`、`main/power/`）与上游无冲突，
  但**不要**改 `main/boards/**` 既有引脚定义 —— 会破坏 OTA 板型身份（`AGENTS.md`）。
