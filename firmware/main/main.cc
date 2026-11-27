#include <esp_log.h>
#include <esp_err.h>
#include <nvs.h>
#include <nvs_flash.h>
#include <driver/gpio.h>
#include <esp_event.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include "application.h"
#include "dafeiyu_ui.h"
#include "ptt_controller.h"
#include "sd_card.h"
#include "backend_config.h"
#include "ctrl_client.h"
#include "alarm_controller.h"

#define TAG "main"

extern "C" void app_main(void)
{
    // Initialize NVS flash for WiFi configuration
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_LOGW(TAG, "Erasing NVS flash to fix corruption");
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    // T-A：把设备引导地址指向自建后端（不连小智官方服务器）
    backend_config::Ensure();

    // Initialize and run the application
    auto& app = Application::GetInstance();
    app.Initialize();

    // 大肥鱼自定义 UI（T6）：在上游 UI 之上覆盖四页界面
    DafeiyuUi::GetInstance().Start();

    // T8：KEY(GPIO18) 按住说话
    PttController::GetInstance().Start();

    // 控制通道（ADR-002）：常连后端，接收 ui.* 数据刷新界面
    dafeiyu::AlarmController::GetInstance().Start();
    CtrlClient::GetInstance().SetCallback(&DafeiyuUi::OnCtrlJson);
    CtrlClient::GetInstance().Start();

    // T-SD：挂载 microSD（失败只打日志，不阻塞）
    SdCard::GetInstance().Start();

    app.Run();  // This function runs the main event loop and never returns
}
