// 表情素材加载（T7 / ADR-006）
//
// SD 上格式（由 tools/emoji_pipeline.py 生成）：
//   /pet/<state>/index.json   {state, frames, width, height, fps, loop, bytes[]}
//   /pet/<state>/pack.bin     若干 QOI(RGBA) 帧首尾相接
//
// 固件侧：QOI 解码 → 转 LVGL RGB565A8 → PSRAM 缓存；热状态常驻，冷状态按需加载。
// 无卡 / 文件缺失 / 解码失败时返回 nullptr，由 FishView 走占位兜底（ADR-006 §4.3）。
#ifndef DAFEIYU_FISH_PACK_H
#define DAFEIYU_FISH_PACK_H

#include <lvgl.h>

#include <string>
#include <vector>

struct FishPack {
    std::string state;
    int width = 0;
    int height = 0;
    int fps = 15;
    bool loop = true;
    bool valid = false;
    std::vector<int> frame_ms;   // 逐帧停留时长（可空，空则用 1000/fps）
    const char* source = "sd";   // "sd" 或 "assets"（无读卡器时的临时宿位）

    std::vector<lv_image_dsc_t> frames;   // 每帧一个 dsc（指向 PSRAM）
    std::vector<void*> buffers;           // 每帧像素缓冲（RGB565A8）
    uint32_t last_used_ms = 0;
};

class FishAssets {
public:
    static FishAssets& GetInstance();

    // 加载（或取缓存）某个状态；失败返回 nullptr。max_cached 控制 PSRAM 占用。
    const FishPack* Load(const char* state);
    void Unload(const char* state);
    void UnloadAll();

    // 诊断：已缓存的状态数 / 占用字节
    int cached_count() const { return static_cast<int>(cache_.size()); }
    size_t cached_bytes() const { return cached_bytes_; }

private:
    FishAssets() = default;
    FishAssets(const FishAssets&) = delete;
    FishAssets& operator=(const FishAssets&) = delete;

    FishPack* Get(const char* state);
    bool LoadFromSd(FishPack* pack, const char* state);
    void Free(FishPack* pack);
    void EvictIfNeeded();

    std::vector<FishPack*> cache_;
    size_t cached_bytes_ = 0;
    static constexpr int kMaxCached = 4;   // idle/listen/speak + 1 个冷状态
};

#endif  // DAFEIYU_FISH_PACK_H
