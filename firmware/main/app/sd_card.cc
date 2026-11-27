// microSD 挂载实现（T-SD）。只新增模块，不改上游。

#include "sd_card.h"
#include "backend_config.h"
#include "offline_cache.h"
#include "system_info.h"

#include <dirent.h>
#include <driver/gpio.h>
#include <driver/spi_master.h>
#include <esp_err.h>
#include <esp_log.h>
#include <esp_vfs_fat.h>
#include <sdmmc_cmd.h>
#include <driver/sdspi_host.h>


namespace {

constexpr const char* TAG = "SdCard";
constexpr const char* kMountPoint = "/sdcard";

constexpr gpio_num_t kPinCmd = GPIO_NUM_1;   // MOSI
constexpr gpio_num_t kPinClk = GPIO_NUM_2;   // SCK
constexpr gpio_num_t kPinD0 = GPIO_NUM_3;    // MISO
constexpr gpio_num_t kPinCs = GPIO_NUM_41;   // CS

}  // namespace

SdCard& SdCard::GetInstance()
{
    static SdCard instance;
    return instance;
}

bool SdCard::Start()
{
    if (mounted_) {
        return true;
    }

    esp_err_t err = ESP_OK;

    // SPI 总线：SPI2 已被 LCD 占用，这里固定用 SPI3
    spi_bus_config_t bus_cfg = {};
    bus_cfg.mosi_io_num = kPinCmd;
    bus_cfg.miso_io_num = kPinD0;
    bus_cfg.sclk_io_num = kPinClk;
    bus_cfg.quadwp_io_num = -1;
    bus_cfg.quadhd_io_num = -1;
    bus_cfg.max_transfer_sz = 4000;

    err = spi_bus_initialize(SPI3_HOST, &bus_cfg, SDSPI_DEFAULT_DMA);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {  // 已初始化也当成功
        ESP_LOGE(TAG, "spi_bus_initialize failed: %s", esp_err_to_name(err));
        return false;
    }

    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    host.slot = SPI3_HOST;

    sdspi_device_config_t slot_cfg = SDSPI_DEVICE_CONFIG_DEFAULT();
    slot_cfg.host_id = SPI3_HOST;
    slot_cfg.gpio_cs = kPinCs;

    esp_vfs_fat_mount_config_t mount_cfg = {};
    mount_cfg.format_if_mount_failed = false;  // 绝不自动格式化用户的卡
    mount_cfg.max_files = 4;
    mount_cfg.allocation_unit_size = 16 * 1024;

    sdmmc_card_t* card = nullptr;
    err = esp_vfs_fat_sdspi_mount(kMountPoint, &host, &slot_cfg, &mount_cfg, &card);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "mount %s failed: %s (card inserted? FAT32?)", kMountPoint,
                 esp_err_to_name(err));
        if (err == ESP_FAIL) {
            ESP_LOGE(TAG, "  hint: 卡需为 FAT32(MBR)，或用 sdmmc_card_print_info 看详情");
        }
        spi_bus_free(SPI3_HOST);
        return false;
    }

    card_ = card;
    mounted_ = true;
    capacity_bytes_ = static_cast<uint64_t>(card->csd.capacity) * card->csd.sector_size;
    ESP_LOGI(TAG, "mounted at %s, %.1f MB (%s)", kMountPoint,
             static_cast<double>(capacity_bytes_) / (1024.0 * 1024.0),
             card->is_mmc ? "MMC" : "SD");
    sdmmc_card_print_info(stdout, card);

    // 列一下根目录，确认卡里有什么（也验证 VFS 读取通路）
    DIR* dir = opendir(kMountPoint);
    if (dir != nullptr) {
        int count = 0;
        struct dirent* entry = nullptr;
        while ((entry = readdir(dir)) != nullptr) {
            if (entry->d_name[0] == '.') {
                continue;
            }
            if (count < 8) {
                ESP_LOGI(TAG, "  /%s", entry->d_name);
            }
            ++count;
        }
        closedir(dir);
        ESP_LOGI(TAG, "root entries: %d", count);
    } else {
        ESP_LOGW(TAG, "opendir(%s) failed", kMountPoint);
    }
    const auto device_id = SystemInfo::GetMacAddress();
    const bool restored = !backend_config::ControlUri(device_id).empty() &&
        dafeiyu::OfflineCache::Get().Init(kMountPoint, device_id.c_str(), backend_config::CurrentOtaUrl());
    ESP_LOGI(TAG, "display cache: %s", restored ? "valid slot loaded" : "no matching valid slot");
    return true;
}

void SdCard::Stop()
{
    if (!mounted_) {
        return;
    }
    esp_vfs_fat_sdcard_unmount(kMountPoint, static_cast<sdmmc_card_t*>(card_));
    spi_bus_free(SPI3_HOST);
    mounted_ = false;
    card_ = nullptr;
    capacity_bytes_ = 0;
}
