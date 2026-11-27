// 后端指向（T-A 第一步）：让设备不再连小智官方服务器，而是连我们自建后端。
//
// 原理：上游 `Ota::GetCheckVersionUrl()` 会先读 NVS `wifi/ota_url`，为空才用
// 编译期 CONFIG_OTA_URL。所以只要在启动早期写入这个键，设备的"服务发现"
// 就会打到我们这边，我们从响应里把 `websocket.url` 指回自己。
//
// 复用现有配网页的自定义 OTA 地址，不改上游；保存后重启生效。
// DESKPET_USE_OFFICIAL=1 仅保留调试路径，并停用自建控制通道。
#ifndef DAFEIYU_BACKEND_CONFIG_H
#define DAFEIYU_BACKEND_CONFIG_H

#include <string>
#include <string_view>

// 1 = 继续用官方服务器（调试对通用助手有用）；0 = 用我们自建后端
#ifndef DESKPET_USE_OFFICIAL
#define DESKPET_USE_OFFICIAL 0
#endif

// 首次引导缺省值；配网页 wifi/ota_url 优先，保存后重启生效。
#ifndef DESKPET_BACKEND_HOST
#define DESKPET_BACKEND_HOST "192.168.6.191"  // 本机 WLAN IP（设备与 PC 同一网段）
#endif
#ifndef DESKPET_BACKEND_PORT
#define DESKPET_BACKEND_PORT 8000
#endif

namespace backend_config {
// 仅启动早期调用；此后配置缓存只读，配网页保存后需重启。
void Ensure();
// 当前选用的 ota_url（诊断用，超长无效值不保留于缓存）。
const char* CurrentOtaUrl();
// 与引导地址同源；配置无效/官方调试模式/非法设备ID返回空，禁止回退旧IP。
std::string ControlUri(std::string_view device_id);
}  // namespace backend_config

#endif  // DAFEIYU_BACKEND_CONFIG_H
