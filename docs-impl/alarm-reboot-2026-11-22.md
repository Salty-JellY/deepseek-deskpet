# F-21 · 闹钟任务启动重启排查与修复

> 2026-11-22，负责人反馈烧录闹钟版后循环重启。关联ADR-019、HANDOFF §7.15。不是配网清空或重配方案；修复只在自建闹钟模块，UI/协议/分区/上游补丁数量不变。

## 设备证据

负责人关闭monitor并允许抓COM3后，只监听25秒，未指定`--reset`，未烧录/按键/拔插。日志`tools/codex-alarm-reboot-serial.log`（原始内容也追加在`tools/boot.log`），捕获11次相同断言：

```text
assert failed: xTaskCreateStaticPinnedToCore freertos_tasks_c_additions.h:298
(xPortCheckValidTCBMem(pxTaskBuffer))
```

设备ELF指纹`fac6160c9`与当时本地ELF SHA256 **FAC6160C935D02246D2EF38E9964AC1ADDE67C60C179675C8E7466A0478C3DC5**一致，使用匹配ELF解码：

```text
0x421f1922 xTaskCreateStaticPinnedToCore, freertos_tasks_c_additions.h:298
0x4202c861 dafeiyu::AlarmController::Start(), alarm_controller.cc:508
0x420257cb app_main, main.cc:45
```

完整解码：`tools/codex-alarm-reboot-backtrace.log`。重启原因为新增闹钟任务创建时的内存属性断言，没有清除WiFi凭证的证据。

## 根因

`State`包含镜像、4096 B栈和`StaticTask_t`，目标总大小7024 B。旧实现`new(std::nothrow) State`走普通heap；该板`CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=1024`且开启PSRAM malloc，大于1024 B的普通分配可位于PSRAM。嵌入的任务控制块因此不满足内部RAM要求。

本机ESP-IDF v6.1.1源码`components/freertos/heap_idf.c`的`xPortCheckValidTCBMem`要求`esp_ptr_internal(ptr) && esp_ptr_byte_accessible(ptr)`；允许外部任务栈也不放宽TCB约束。旧主机替身`xTaskCreateStatic`无条件成功，漏掉了这个目标平台约束；构建成功、状态大小断言以及原有业务测试都不能验证指针所在内存区域。

## 修复与回归

提交 **ce9f0d2cbbbbd9298276b19b08d7b512281444ae**：

- 显式`heap_caps_malloc(sizeof(State), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)`，placement new构造；TCB、栈及状态一并内部RAM，状态大小仍7024 B，不增任务/栈/音频缓存。
- 内部RAM不足不创建任务、不发布`alarm.v1`，输出明确错误，其他功能继续启动。铃声无效或任务创建失败时先析构再`heap_caps_free`，不混用普通delete，不泄漏分配。
- 新启动回归直接执行实际`Start()`，跟踪内部cap分配，静态任务替身校验TCB/完整栈的地址范围；覆盖分配失败、铃声错误、创建失败的回收、成功与重复Start。修复前确定性触发与真机相同的TCB断言，见`tools/codex-alarm-internal-repro.log`；修复后自建10项通过，见`tools/codex-alarm-internal-native.log`。这是平台边界模拟，不等于真机已开机。
- 后端326例全绿：`tools/codex-alarm-internal-pytest.log`。标准板级构建、AEC/PTT及体积结果见HANDOFF §7.15。未改后端业务代码、WiFi/NVS格式、板级引脚、音频服务或分区，无需增加上游补丁。

与旧版相比，总状态预算未变，但明确占用约7KiB内部RAM；分配器/库峰值及栈水位仍看真机`ready/after_sync/after_ring`，不能把sizeof当实测heap增量。修复版需负责人重新烧录，验证启动稳定和网络连通后再继续闹钟验收，不擦NVS/重配网络。

## 最终构建交付

标准构建`tools/codex-alarm-internal-firmware.log`成功；AEC/PTT检查通过。app **3,102,080/4,128,768 B（75.133%，+208 B）**，assets **4,009,384/8,388,608 B（47.796%，不变）**。ESP ELF状态仍7024 B、镜像2264 B，新ELF SHA256 **F1F3B5FBFA7CD062D56376362E9E7557E79F923C959DF012A399019E0D9DBC50**。首次重试原因是乐鑫组件索引HTTP连接中断，已保留失败证据，重试同一标准命令成功；没有改生成配置或依赖来绕过构建。

负责人在已加载IDF环境的firmware终端执行`idf.py -p COM3 flash monitor`。先核对ELF指纹`f1f3b5fbf`和`AlarmController: ready`，再确认WiFi/IP/界面与持续运行。COM3抓取已结束释放；修复后的真机启动尚待反馈。
