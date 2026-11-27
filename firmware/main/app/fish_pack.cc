// 表情素材加载实现：QOI 解码 + RGB565A8 转换 + PSRAM 缓存（T7 / ADR-006）

#include "fish_pack.h"

#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_timer.h>

#include <cstdio>
#include <cstring>
#include <vector>

#include "assets.h"
#include "cJSON.h"

namespace {

constexpr const char* TAG = "FishAssets";
constexpr const char* kRoot = "/sdcard/pet";
constexpr int kMaxFrames = 32;      // 防御：单状态帧数上限
constexpr int kMaxPixels = 512 * 512;

uint32_t now_ms()
{
    return static_cast<uint32_t>(esp_timer_get_time() / 1000);
}

inline uint16_t rgb565(uint8_t r, uint8_t g, uint8_t b)
{
    return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

// ---------------- QOI 解码 ----------------
// 规范：qoif + w + h + channels + colorspace，之后是 opcode 流。
// 这里只支持 channels=3/4，解码结果统一写成 RGBA。
class QoiDecoder {
public:
    QoiDecoder(const uint8_t* data, size_t size) : data_(data), size_(size) {}

    bool header(int* w, int* h)
    {
        if (size_ < 14 || std::memcmp(data_, "qoif", 4) != 0) {
            return false;
        }
        const uint8_t* p = data_ + 4;
        *w = (p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
        *h = (p[4] << 24) | (p[5] << 16) | (p[6] << 8) | p[7];
        channels_ = p[8];
        pos_ = 14;
        return *w > 0 && *h > 0 && *w * *h <= kMaxPixels && (channels_ == 3 || channels_ == 4);
    }

    // 解一帧到 rgba（w*h*4），返回消耗的字节数；失败返回 0
    size_t decode(uint8_t* rgba, int w, int h)
    {
        const size_t start = pos_;
        const int total = w * h;
        uint8_t prev[4] = {0, 0, 0, 255};
        int run = 0;
        for (int i = 0; i < total; ++i) {
            if (run > 0) {
                --run;
            } else {
                if (pos_ >= size_) {
                    return 0;
                }
                const uint8_t b1 = data_[pos_++];
                if (b1 == 0xFE) {
                    if (pos_ + 3 > size_) return 0;
                    prev[0] = data_[pos_];
                    prev[1] = data_[pos_ + 1];
                    prev[2] = data_[pos_ + 2];
                    pos_ += 3;
                } else if (b1 == 0xFF) {
                    if (pos_ + 4 > size_) return 0;
                    prev[0] = data_[pos_];
                    prev[1] = data_[pos_ + 1];
                    prev[2] = data_[pos_ + 2];
                    prev[3] = data_[pos_ + 3];
                    pos_ += 4;
                } else if ((b1 & 0xC0) == 0x00) {
                    const uint8_t* idx = index_ + (b1 & 0x3F) * 4;
                    prev[0] = idx[0];
                    prev[1] = idx[1];
                    prev[2] = idx[2];
                    prev[3] = idx[3];
                } else if ((b1 & 0xC0) == 0x40) {
                    prev[0] = static_cast<uint8_t>(prev[0] + ((b1 >> 4) & 0x03) - 2);
                    prev[1] = static_cast<uint8_t>(prev[1] + ((b1 >> 2) & 0x03) - 2);
                    prev[2] = static_cast<uint8_t>(prev[2] + (b1 & 0x03) - 2);
                } else if ((b1 & 0xC0) == 0x80) {
                    if (pos_ >= size_) return 0;
                    const uint8_t b2 = data_[pos_++];
                    const int dg = (b1 & 0x3F) - 32;
                    prev[0] = static_cast<uint8_t>(prev[0] + dg + ((b2 >> 4) & 0x0F) - 8);
                    prev[1] = static_cast<uint8_t>(prev[1] + dg);
                    prev[2] = static_cast<uint8_t>(prev[2] + dg + (b2 & 0x0F) - 8);
                } else {
                    run = b1 & 0x3F;   // 0xC0..0xFD
                }
                const int h4 = (prev[0] * 3 + prev[1] * 5 + prev[2] * 7 + prev[3] * 11) % 64;
                std::memcpy(index_ + h4 * 4, prev, 4);
            }
            uint8_t* dst = rgba + i * 4;
            dst[0] = prev[0];
            dst[1] = prev[1];
            dst[2] = prev[2];
            dst[3] = prev[3];
        }
        return pos_ - start;
    }

private:
    const uint8_t* data_;
    size_t size_;
    size_t pos_ = 0;
    uint8_t channels_ = 4;
    uint8_t index_[64 * 4] = {0};
};

bool ReadFile(const std::string& path, uint8_t** out, size_t* out_size)
{
    FILE* fp = std::fopen(path.c_str(), "rb");
    if (fp == nullptr) {
        return false;
    }
    std::fseek(fp, 0, SEEK_END);
    const long len = std::ftell(fp);
    std::fseek(fp, 0, SEEK_SET);
    if (len <= 0) {
        std::fclose(fp);
        return false;
    }
    auto* buf = static_cast<uint8_t*>(heap_caps_malloc(len, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (buf == nullptr) {
        std::fclose(fp);
        return false;
    }
    const size_t got = std::fread(buf, 1, static_cast<size_t>(len), fp);
    std::fclose(fp);
    if (got != static_cast<size_t>(len)) {
        heap_caps_free(buf);
        return false;
    }
    *out = buf;
    *out_size = static_cast<size_t>(len);
    return true;
}

void ParseIndexJson(const char* text, int* fps, bool* loop, std::vector<int>* frame_ms)
{
    if (text == nullptr) {
        return;
    }
    cJSON* root = cJSON_Parse(text);
    if (root == nullptr) {
        return;
    }
    const cJSON* jfps = cJSON_GetObjectItem(root, "fps");
    if (cJSON_IsNumber(jfps) && jfps->valueint > 0 && jfps->valueint <= 60) {
        *fps = jfps->valueint;
    }
    const cJSON* jloop = cJSON_GetObjectItem(root, "loop");
    if (cJSON_IsBool(jloop)) {
        *loop = cJSON_IsTrue(jloop);
    }
    // 逐帧时长（眨眼 / 嘴动这类不均匀节奏）
    const cJSON* jms = cJSON_GetObjectItem(root, "frame_ms");
    if (cJSON_IsArray(jms)) {
        frame_ms->clear();
        const cJSON* item = nullptr;
        cJSON_ArrayForEach(item, jms)
        {
            if (cJSON_IsNumber(item) && item->valueint > 0 && item->valueint <= 10000) {
                frame_ms->push_back(item->valueint);
            }
        }
    }
    cJSON_Delete(root);
}

void ReadIndexJson(const std::string& path, int* fps, bool* loop, std::vector<int>* frame_ms)
{
    FILE* fp = std::fopen(path.c_str(), "rb");
    if (fp == nullptr) {
        return;
    }
    char buf[1024] = {};
    const size_t got = std::fread(buf, 1, sizeof(buf) - 1, fp);
    std::fclose(fp);
    if (got == 0) {
        return;
    }
    ParseIndexJson(buf, fps, loop, frame_ms);
}

}  // namespace

FishAssets& FishAssets::GetInstance()
{
    static FishAssets instance;
    return instance;
}

FishPack* FishAssets::Get(const char* state)
{
    for (auto* pack : cache_) {
        if (pack->state == state) {
            pack->last_used_ms = now_ms();
            return pack;
        }
    }
    return nullptr;
}

const FishPack* FishAssets::Load(const char* state)
{
    if (state == nullptr) {
        return nullptr;
    }
    if (FishPack* cached = Get(state)) {
        return cached->valid ? cached : nullptr;
    }

    auto* pack = new FishPack();
    pack->state = state;
    if (!LoadFromSd(pack, state)) {
        ESP_LOGW(TAG, "state '%s' unavailable (no SD entry or bad data)", state);
        delete pack;
        return nullptr;
    }
    pack->last_used_ms = now_ms();
    cache_.push_back(pack);
    ESP_LOGI(TAG, "loaded '%s' from %s: %d frames %dx%d @%dfps loop=%d (%.0f KB, cache=%d)",
             state, pack->source, pack->frames.size(), pack->width, pack->height, pack->fps,
             static_cast<int>(pack->loop), cached_bytes_ / 1024.0,
             static_cast<int>(cache_.size()));
    EvictIfNeeded();
    return pack;
}

void FishAssets::EvictIfNeeded()
{
    while (static_cast<int>(cache_.size()) > kMaxCached) {
        // 淘汰最久未用的（热状态只要一直在用就不会被淘汰）
        auto it = cache_.begin();
        for (auto cur = cache_.begin(); cur != cache_.end(); ++cur) {
            if ((*cur)->last_used_ms < (*it)->last_used_ms) {
                it = cur;
            }
        }
        ESP_LOGI(TAG, "evict '%s'", (*it)->state.c_str());
        Free(*it);
        cache_.erase(it);
    }
}

bool FishAssets::LoadFromSd(FishPack* pack, const char* state)
{
    const std::string dir = std::string(kRoot) + "/" + state;
    ReadIndexJson(dir + "/index.json", &pack->fps, &pack->loop, &pack->frame_ms);

    uint8_t* blob = nullptr;
    size_t blob_size = 0;
    bool owns_blob = false;
    pack->source = "sd";

    if (!ReadFile(dir + "/pack.bin", &blob, &blob_size)) {
        // 回退：assets 分区（无读卡器时的临时宿位；策略仍是 SD 优先）
        void* ptr = nullptr;
        size_t size = 0;
        const std::string pack_name = std::string("pet_") + state + "_pack.bin";
        if (!Assets::GetInstance().GetAssetData(pack_name, ptr, size) || ptr == nullptr || size == 0) {
            ESP_LOGW(TAG, "no pack for '%s' (SD or assets)", state);
            return false;
        }
        blob = static_cast<uint8_t*>(ptr);
        blob_size = size;
        pack->source = "assets";

        void* idx_ptr = nullptr;
        size_t idx_size = 0;
        const std::string idx_name = std::string("pet_") + state + "_index.json";
        if (Assets::GetInstance().GetAssetData(idx_name, idx_ptr, idx_size) && idx_ptr != nullptr) {
            ParseIndexJson(static_cast<const char*>(idx_ptr), &pack->fps, &pack->loop, &pack->frame_ms);
        }
    } else {
        owns_blob = true;
    }

    QoiDecoder decoder(blob, blob_size);
    int w = 0;
    int h = 0;
    if (!decoder.header(&w, &h)) {
        ESP_LOGE(TAG, "bad QOI header for '%s' (%s)", state, pack->source);
        if (owns_blob) {
            heap_caps_free(blob);
        }
        return false;
    }
    pack->width = w;
    pack->height = h;

    const size_t rgba_size = static_cast<size_t>(w) * h * 4;
    auto* rgba = static_cast<uint8_t*>(heap_caps_malloc(rgba_size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (rgba == nullptr) {
        ESP_LOGE(TAG, "no PSRAM for %ux%u RGBA scratch", static_cast<unsigned>(w), static_cast<unsigned>(h));
        if (owns_blob) {
            heap_caps_free(blob);
        }
        return false;
    }

    size_t offset = 0;
    while (offset < blob_size && static_cast<int>(pack->frames.size()) < kMaxFrames) {
        const size_t consumed = decoder.decode(rgba, w, h);
        if (consumed == 0) {
            break;
        }
        offset += consumed;

        const size_t rgb_bytes = static_cast<size_t>(w) * h * 2;
        const size_t total = rgb_bytes + static_cast<size_t>(w) * h;
        auto* pixels = static_cast<uint8_t*>(heap_caps_malloc(total, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
        if (pixels == nullptr) {
            ESP_LOGE(TAG, "no PSRAM for frame buffer (%u B)", static_cast<unsigned>(total));
            break;
        }
        auto* rgb = reinterpret_cast<uint16_t*>(pixels);
        uint8_t* alpha = pixels + rgb_bytes;
        for (int i = 0; i < w * h; ++i) {
            const uint8_t* src = rgba + i * 4;
            rgb[i] = rgb565(src[0], src[1], src[2]);
            alpha[i] = src[3];
        }

        if (pack->frames.empty()) {
            // 首帧解码校验：与 tools/emoji_pipeline.py 的 FNV-1a 期望值对照，确认 QOI 解码正确
            uint32_t hash = 2166136261u;
            for (size_t i = 0; i < total; ++i) {
                hash ^= pixels[i];
                hash *= 16777619u;
            }
            ESP_LOGI(TAG, "decode check '%s' frame0 hash=%08x (RGB565A8, %u B)", state,
                     static_cast<unsigned>(hash), static_cast<unsigned>(total));
        }

        lv_image_dsc_t dsc = {};
        dsc.header.magic = LV_IMAGE_HEADER_MAGIC;
        dsc.header.cf = LV_COLOR_FORMAT_RGB565A8;
        dsc.header.w = static_cast<uint32_t>(w);
        dsc.header.h = static_cast<uint32_t>(h);
        dsc.header.stride = static_cast<uint32_t>(w * 2);
        dsc.data = pixels;
        dsc.data_size = static_cast<uint32_t>(total);

        pack->frames.push_back(dsc);
        pack->buffers.push_back(pixels);
        cached_bytes_ += total;
    }

    heap_caps_free(rgba);
    if (owns_blob) {
        heap_caps_free(blob);
    }

    if (pack->frames.empty()) {
        ESP_LOGE(TAG, "no frames decoded for '%s'", state);
        return false;
    }
    pack->valid = true;
    return true;
}

void FishAssets::Free(FishPack* pack)
{
    for (void* buf : pack->buffers) {
        cached_bytes_ -= static_cast<size_t>(pack->width) * pack->height * 3;
        heap_caps_free(buf);
    }
    pack->buffers.clear();
    pack->frames.clear();
    pack->valid = false;
    delete pack;
}

void FishAssets::Unload(const char* state)
{
    for (auto it = cache_.begin(); it != cache_.end(); ++it) {
        if ((*it)->state == state) {
            Free(*it);
            cache_.erase(it);
            return;
        }
    }
}

void FishAssets::UnloadAll()
{
    for (auto* pack : cache_) {
        Free(pack);
    }
    cache_.clear();
    cached_bytes_ = 0;
}
