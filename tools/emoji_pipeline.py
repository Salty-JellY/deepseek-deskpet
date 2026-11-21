"""鲸鱼娘表情素材管线（T7 / ADR-006）。

输入：tools/emoji-src/*.png（洋红背景或已带 alpha）
输出：tools/sd-stage/pet/<state>/pack.bin + index.json
      tools/sd-stage/system/pack.json
      tools/emoji-preview/<state>_<n>.png（人工检查用）

流程：
  1. 洋红去背（色距容差）→ alpha
  2. 按 alpha 包围盒裁切
  3. 等比缩放到 240×240 画布：水平居中、顶部对齐、留 4px 边距
  4. 编码 QOI（RGBA），单帧追加进 pack.bin
  5. 写 index.json（frames / width / height / fps / loop）

用法：
  python tools/emoji_pipeline.py              # 处理 emoji-src
  python tools/emoji_pipeline.py --placeholders  # 生成占位帧并处理（自测用）
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "tools" / "emoji-src"
PREVIEW = ROOT / "tools" / "emoji-preview"
STAGE = ROOT / "tools" / "sd-stage"
ASSETS_EXTRA = ROOT / "firmware" / "main" / "assets" / "extra"   # 无读卡器时的临时宿位

CANVAS = 240
MARGIN = 4
HEAD_TARGET = 130   # 归一化后的头宽（240 画布），留出肩部与留白
MAGENTA = (255, 0, 255)
KEY_TOLERANCE = 60  # 颜色距离阈值（0-441）

STATES = ["idle", "listen", "think", "speak", "happy", "touch", "sleep", "error"]
FPS = 15
LOOP = {
    "idle": True, "listen": True, "think": True, "speak": True,
    "happy": False, "touch": False, "sleep": True, "error": False,
}


# ---------------- 图像处理 ----------------


def chroma_key(img: Image.Image, color=MAGENTA, tol=KEY_TOLERANCE) -> Image.Image:
    """把近似洋红的像素变透明；已有 alpha 的图保持原样。"""
    img = img.convert("RGBA")
    px = img.load()
    w, h = img.size
    tr, tg, tb = color
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            if abs(r - tr) + abs(g - tg) + abs(b - tb) <= tol:
                px[x, y] = (0, 0, 0, 0)
    return img


def trim(img: Image.Image) -> Image.Image:
    bbox = img.getbbox()  # alpha 通道决定
    if bbox is None:
        raise ValueError("empty image after chroma key")
    return img.crop(bbox)


def head_width(img: Image.Image) -> int:
    """头部宽度：取 bbox 上方 15%~35% 高度带里 alpha 的最大水平跨度。

    用头宽而不是整体高度做归一化，是因为不同帧的举手/低头会让 bbox 高度变化很大，
    但观众感知的"大小"主要由头决定；按头宽对齐后换帧不会"忽大忽小"。
    """
    bbox = img.getbbox()
    if bbox is None:
        return 0
    _left, top, _right, bottom = bbox
    height = bottom - top
    y0 = top + int(height * 0.15)
    y1 = top + max(int(height * 0.35), int(height * 0.15) + 1)
    alpha = img.getchannel("A")
    px = alpha.load()
    w, h = img.size
    best = 0
    for y in range(max(0, y0), min(h, y1)):
        row_min, row_max = None, None
        for x in range(w):
            if px[x, y] > 8:
                if row_min is None:
                    row_min = x
                row_max = x
        if row_min is not None:
            best = max(best, row_max - row_min + 1)
    return best


def head_anchor(img: Image.Image) -> tuple[float, int]:
    """返回 (头部中心 x, 顶部 y)，用于跨帧对齐。

    不能按包围盒居中：不同帧的头发/手臂左右不对称（idle_1 头心在 50%，idle_2 在 44%），
    按包围盒居中会让角色在两帧之间左右跳。以头心为准就稳定了。
    """
    bbox = img.getbbox()
    if bbox is None:
        return img.size[0] / 2, 0
    _l, top, _r, bottom = bbox
    height = bottom - top
    y0 = top + int(height * 0.15)
    y1 = top + max(int(height * 0.35), int(height * 0.15) + 1)
    alpha = img.getchannel("A")
    px = alpha.load()
    w, h = img.size
    lo = hi = None
    for y in range(max(0, y0), min(h, y1)):
        for x in range(w):
            if px[x, y] > 8:
                if lo is None or x < lo:
                    lo = x
                if hi is None or x > hi:
                    hi = x
    if lo is None or hi is None:
        return (bbox[0] + bbox[2]) / 2, top
    return (lo + hi) / 2, top


def normalize_frame(img: Image.Image, scale: float,
                    canvas: int = CANVAS, margin: int = MARGIN) -> Image.Image:
    """按给定比例缩放，并用「头部中心 + 头顶」对齐到画布：水平居中、顶部 margin。"""
    cx, _top = head_anchor(img)
    w, h = img.size
    new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
    resized = img.resize(new_size, Image.LANCZOS)
    x = round(canvas / 2 - cx * scale)
    y = margin
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.paste(resized, (x, y), resized)
    return out


def global_scale(images: list[Image.Image], target_head: int = HEAD_TARGET) -> float:
    """用所有帧的头宽中位数算一个全局缩放比，保证 8 个状态大小一致。"""
    widths = [w for w in (head_width(img) for img in images) if w > 0]
    if not widths:
        return 1.0
    median = sorted(widths)[len(widths) // 2]
    return target_head / median


# ---------------- QOI 编码 ----------------


def qoi_encode(img: Image.Image) -> bytes:
    """QOI 编码（RGBA，channels=4）。规范见 https://qoiformat.org/qoi-specification.pdf"""
    w, h = img.size
    px = img.convert("RGBA").load()
    out = bytearray(b"qoif")
    out += struct.pack(">IIBB", w, h, 4, 0)

    index = [(0, 0, 0, 0)] * 64
    prev = (0, 0, 0, 255)
    run = 0

    def hash_of(p):
        return (p[0] * 3 + p[1] * 5 + p[2] * 7 + p[3] * 11) % 64

    for y in range(h):
        for x in range(w):
            cur = px[x, y]
            if cur == prev:
                run += 1
                if run == 62:
                    out.append(0xC0 | (run - 1))
                    run = 0
                continue
            if run > 0:
                out.append(0xC0 | (run - 1))
                run = 0
            idx = hash_of(cur)
            if index[idx] == cur:
                out.append(0x00 | idx)
            else:
                index[idx] = cur
                if cur[3] == prev[3]:
                    dr = cur[0] - prev[0]
                    dg = cur[1] - prev[1]
                    db = cur[2] - prev[2]
                    if -2 <= dr <= 1 and -2 <= dg <= 1 and -2 <= db <= 1:
                        out.append(0x40 | ((dr + 2) << 4) | ((dg + 2) << 2) | (db + 2))
                    else:
                        dr_dg = dr - dg
                        db_dg = db - dg
                        if -32 <= dg <= 31 and -8 <= dr_dg <= 7 and -8 <= db_dg <= 7:
                            out.append(0x80 | (dg + 32))
                            out.append(((dr_dg + 8) << 4) | (db_dg + 8))
                        else:
                            out.append(0xFE)
                            out += bytes(cur[:3])
                else:
                    out.append(0xFF)
                    out += bytes(cur)
            prev = cur
    if run > 0:
        out.append(0xC0 | (run - 1))
    out += b"\x00" * 7 + b"\x01"
    return bytes(out)


def qoi_decode(data: bytes) -> tuple[int, int, bytes]:
    """参考解码器（仅用于自测 round-trip）。返回 (w, h, RGBA bytes)。"""
    assert data[:4] == b"qoif", "bad magic"
    w, h, channels, _ = struct.unpack(">IIBB", data[4:14])
    index = [(0, 0, 0, 0)] * 64
    px = (0, 0, 0, 255)
    out = bytearray()
    p = 14
    run = 0
    for _ in range(w * h):
        if run > 0:
            run -= 1
        else:
            b1 = data[p]
            p += 1
            if b1 == 0xFE:
                px = (data[p], data[p + 1], data[p + 2], px[3])
                p += 3
            elif b1 == 0xFF:
                px = (data[p], data[p + 1], data[p + 2], data[p + 3])
                p += 4
            elif b1 & 0xC0 == 0x00:
                px = index[b1]
            elif b1 & 0xC0 == 0x40:
                px = (
                    (px[0] + ((b1 >> 4) & 0x03) - 2) & 0xFF,
                    (px[1] + ((b1 >> 2) & 0x03) - 2) & 0xFF,
                    (px[2] + (b1 & 0x03) - 2) & 0xFF,
                    px[3],
                )
            elif b1 & 0xC0 == 0x80:
                b2 = data[p]
                p += 1
                dg = (b1 & 0x3F) - 32
                px = (
                    (px[0] + dg + ((b2 >> 4) & 0x0F) - 8) & 0xFF,
                    (px[1] + dg) & 0xFF,
                    (px[2] + dg + (b2 & 0x0F) - 8) & 0xFF,
                    px[3],
                )
            else:  # 0xC0 run
                run = b1 & 0x3F
            index[(px[0] * 3 + px[1] * 5 + px[2] * 7 + px[3] * 11) % 64] = px
        out += bytes(px)
    return w, h, bytes(out)


# ---------------- 占位帧（无素材时自测） ----------------


def make_placeholders() -> None:
    """生成 10 张可区分的占位帧：半身剪影 + 不同表情/配色，用于打通 SD→PSRAM→屏幕链路。"""
    SRC.mkdir(parents=True, exist_ok=True)
    body = (78, 155, 234, 255)
    dark = (22, 50, 92, 255)
    specs = [
        ("idle_1", body, "calm"),
        ("idle_2", body, "calm"),
        ("listen", (92, 170, 245, 255), "wide"),
        ("think", (70, 140, 220, 255), "up"),
        ("speak_1", body, "calm"),
        ("speak_2", body, "open"),
        ("happy", (110, 190, 250, 255), "happy"),
        ("touch", (130, 175, 235, 255), "wide"),
        ("sleep", (60, 120, 190, 255), "closed"),
        ("error", (90, 130, 200, 255), "swirl"),
    ]
    for name, color, mood in specs:
        img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # 头发 + 身体（半身）
        d.ellipse((120, 60, 392, 330), fill=dark)
        d.ellipse((140, 80, 372, 310), fill=color)
        d.rounded_rectangle((170, 300, 342, 470), radius=60, fill=dark)
        d.rounded_rectangle((185, 315, 327, 460), radius=52, fill=(242, 244, 248, 255))
        # 眼睛与表情
        if mood == "calm":
            d.ellipse((185, 180, 225, 225), fill=(255, 255, 255, 255))
            d.ellipse((287, 180, 327, 225), fill=(255, 255, 255, 255))
            d.ellipse((198, 194, 216, 214), fill=dark)
            d.ellipse((300, 194, 318, 214), fill=dark)
            d.arc((230, 240, 290, 275), 20, 160, fill=dark, width=5)
        elif mood == "wide":
            d.ellipse((180, 172, 230, 232), fill=(255, 255, 255, 255))
            d.ellipse((282, 172, 332, 232), fill=(255, 255, 255, 255))
            d.ellipse((196, 190, 218, 216), fill=dark)
            d.ellipse((296, 190, 318, 216), fill=dark)
            d.ellipse((244, 245, 272, 280), fill=dark)
        elif mood == "up":
            d.ellipse((185, 180, 225, 225), fill=(255, 255, 255, 255))
            d.ellipse((287, 180, 327, 225), fill=(255, 255, 255, 255))
            d.ellipse((200, 184, 218, 202), fill=dark)
            d.ellipse((300, 184, 318, 202), fill=dark)
            d.arc((232, 252, 288, 282), 200, 340, fill=dark, width=5)
        elif mood == "open":
            d.ellipse((185, 180, 225, 225), fill=(255, 255, 255, 255))
            d.ellipse((287, 180, 327, 225), fill=(255, 255, 255, 255))
            d.ellipse((198, 194, 216, 214), fill=dark)
            d.ellipse((300, 194, 318, 214), fill=dark)
            d.ellipse((240, 244, 276, 284), fill=dark)
        elif mood == "happy":
            d.arc((180, 180, 230, 230), 200, 340, fill=dark, width=7)
            d.arc((280, 180, 330, 230), 200, 340, fill=dark, width=7)
            d.arc((228, 238, 292, 288), 10, 170, fill=dark, width=7)
        elif mood == "closed":
            d.arc((180, 190, 230, 230), 20, 160, fill=dark, width=6)
            d.arc((280, 190, 330, 230), 20, 160, fill=dark, width=6)
            d.arc((232, 250, 288, 275), 200, 340, fill=dark, width=4)
        elif mood == "swirl":
            for cx in (205, 307):
                d.arc((cx - 25, 165, cx + 25, 215), 0, 300, fill=dark, width=5)
                d.arc((cx - 12, 178, cx + 12, 202), 180, 480, fill=dark, width=4)
            d.arc((232, 252, 288, 282), 200, 340, fill=dark, width=4)
        # 洋红底（走和真实素材一样的去背路径）
        canvas = Image.new("RGBA", (512, 512), MAGENTA + (255,))
        canvas.alpha_composite(img)
        canvas.convert("RGB").save(SRC / f"{name}.png")
    print(f"[placeholders] wrote {len(specs)} frames to {SRC}")


# ---------------- 主流程 ----------------


def frame_durations(state: str, count: int) -> list[int]:
    """逐帧停留时长（ms）：眨眼要"长睁短闭"，说话要快速开合，其余按 fps 平均。"""
    base = max(20, round(1000 / FPS))
    if count <= 1:
        return [base]
    if state == "idle":
        # 最后一帧当眨眼：前面长停留，眨眼一闪而过
        return [1000] * (count - 1) + [140]
    if state == "speak":
        return [90] * count
    return [base] * count


def process_state(state: str, images: list[Image.Image], scale: float) -> dict | None:
    frames: list[bytes] = []
    for i, src in enumerate(images):
        img = normalize_frame(src, scale)
        PREVIEW.mkdir(parents=True, exist_ok=True)
        img.save(PREVIEW / f"{state}_{i + 1:02d}.png")
        frames.append(qoi_encode(img))

    if not frames:
        return None

    out_dir = STAGE / "pet" / state
    out_dir.mkdir(parents=True, exist_ok=True)
    pack = out_dir / "pack.bin"
    with pack.open("wb") as fh:
        for blob in frames:
            fh.write(blob)

    index = {
        "state": state,
        "frames": len(frames),
        "width": CANVAS,
        "height": CANVAS,
        "fps": FPS,
        "loop": LOOP.get(state, True),
        "frame_ms": frame_durations(state, len(frames)),
        "bytes": [len(b) for b in frames],
    }
    (out_dir / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")

    # 同时写一份到 firmware assets（扁平命名：assets 打包不保留子目录）
    ASSETS_EXTRA.mkdir(parents=True, exist_ok=True)
    (ASSETS_EXTRA / f"pet_{state}_pack.bin").write_bytes(pack.read_bytes())
    (ASSETS_EXTRA / f"pet_{state}_index.json").write_text(
        json.dumps(index, indent=2), encoding="utf-8"
    )
    total = sum(len(b) for b in frames)
    print(f"[{state}] {len(frames)} frames, {total / 1024:.1f} KB "
          f"(avg {total / len(frames) / 1024:.1f} KB/frame)")
    return index


def group_sources() -> dict[str, list[Path]]:
    """文件名 → 状态：idle_1/idle_2 → idle；listen → listen；speak_1 → speak…"""
    groups: dict[str, list[Path]] = {s: [] for s in STATES}
    for path in sorted(SRC.glob("*.png")):
        name = path.stem.lower()
        for state in STATES:
            if name == state or name.startswith(state + "_") or name.startswith(state):
                groups[state].append(path)
                break
        else:
            print(f"[warn] unmatched file: {path.name}")
    return {k: v for k, v in groups.items() if v}


def write_system_pack() -> None:
    sys_dir = STAGE / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    pack = {
        "version": 1,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "canvas": CANVAS,
        "fps": FPS,
        "states": {},
    }
    for state_dir in sorted((STAGE / "pet").glob("*")):
        idx = state_dir / "index.json"
        if idx.exists():
            data = json.loads(idx.read_text(encoding="utf-8"))
            pack["states"][data["state"]] = {
                "frames": data["frames"],
                "bytes": sum(data["bytes"]),
            }
    (sys_dir / "pack.json").write_text(json.dumps(pack, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[system] pack.json: {len(pack['states'])} states")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--placeholders", action="store_true", help="生成占位帧后处理")
    parser.add_argument("--roundtrip", action="store_true", help="QOI 编解码自检")
    args = parser.parse_args()

    if args.placeholders:
        make_placeholders()
    if not SRC.exists() or not any(SRC.glob("*.png")):
        print(f"no source images in {SRC}; run with --placeholders first", file=sys.stderr)
        return 1

    groups = group_sources()
    if not groups:
        print("no images matched any state name", file=sys.stderr)
        return 1

    # 先全部裁切，再算全局缩放（8 个状态用同一个 scale，换帧不会忽大忽小）
    prepared: dict[str, list[Image.Image]] = {}
    for state, files in groups.items():
        imgs: list[Image.Image] = []
        for path in sorted(files):
            imgs.append(trim(chroma_key(Image.open(path))))
        prepared[state] = imgs
    scale = global_scale([img for imgs in prepared.values() for img in imgs])
    print(f"[scale] global={scale:.3f} (head target {HEAD_TARGET}px on {CANVAS} canvas)")

    # 重新生成前清掉旧产物，避免残留帧 / 残留状态
    if STAGE.exists():
        shutil.rmtree(STAGE)
    for old_file in ASSETS_EXTRA.glob("pet_*"):
        old_file.unlink()
    write_system_pack_total = 0
    for state, imgs in prepared.items():
        idx = process_state(state, imgs, scale)
        if idx:
            write_system_pack_total += idx["frames"]
    write_system_pack()
    print(f"[done] {write_system_pack_total} frames -> {STAGE}")

    if args.roundtrip:
        sample = Image.new("RGBA", (8, 8), (10, 20, 30, 255))
        blob = qoi_encode(sample)
        w, h, pixels = qoi_decode(blob)
        assert (w, h) == (8, 8) and pixels[:4] == bytes((10, 20, 30, 255)), "QOI roundtrip failed"
        print("[roundtrip] QOI encode/decode OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
