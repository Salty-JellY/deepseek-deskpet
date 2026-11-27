// microSD 挂载（T-SD）——新增模块，不改上游。
//
// 硬件（Waveshare 官方文档 + 板背贴纸确认）：
//   SD SPI 模式：CMD/MOSI=GPIO1, CLK=GPIO2, D0/MISO=GPIO3, CS=GPIO41
//   注意：GPIO41 是 MTDI(JTAG)，用作 CS 后 JTAG 不可用（正常启动无影响）
//   SPI 主机必须用 SPI3：SPI2 已被 LCD(CO5300 QSPI) 占用
//
// 挂载点：/sdcard（VFS FAT）
// 验收：启动日志打印卡信息 + 根目录文件数，供真机确认
#ifndef DAFEIYU_SD_CARD_H
#define DAFEIYU_SD_CARD_H

#include <cstdint>

class SdCard {
public:
    static SdCard& GetInstance();

    // 挂载 SD 卡；已挂载则直接返回 true。失败会打带错误码的日志，不阻塞启动。
    bool Start();
    void Stop();

    bool IsMounted() const { return mounted_; }
    const char* RootPath() const { return "/sdcard"; }
    uint64_t CapacityBytes() const { return capacity_bytes_; }

private:
    SdCard() = default;
    SdCard(const SdCard&) = delete;
    SdCard& operator=(const SdCard&) = delete;

    bool mounted_ = false;
    uint64_t capacity_bytes_ = 0;
    void* card_ = nullptr;  // sdmmc_card_t*
};

#endif  // DAFEIYU_SD_CARD_H
