"""生成大肥鱼 UI 需要的字库。

两种产物：
  - 数字档（120 / 96px）：输出 C 数组，直接编进固件（很小）
  - 中文档（44 / 30 / 22px）：输出 LVGL bin，打进 assets 分区，
    运行时 mmap + lv_binfont_create_from_buffer 加载（省 ota 空间，见 ADR-006 思路）

字库分配（docs/02-ui-spec.md §2.2 v2）：
  D1 120  数字       C 数组
  D2 96   数字       C 数组
  C1 44   页头固定词  assets bin（2bpp）
  C2 30   列表标题    assets bin（1bpp，GB2312 一级全字）
  C3 22   正文/meta   assets bin（1bpp，GB2312 一级全字）

用法：python tools\\gen_fonts.py
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_DIR = ROOT / "firmware" / "main" / "assets" / "fonts"      # C 数组
BIN_DIR = ROOT / "firmware" / "main" / "assets" / "extra"       # 进 assets 的 bin
CJK_FONT = Path(r"C:\Windows\Fonts\simhei.ttf")
DIGIT_FONT = Path(r"C:\Windows\Fonts\arialbd.ttf")

DIGITS = "0123456789:°%-+. "
CJK_CORE = (
    "今天明天昨天周一二三四五六日年月时分秒天气象度云阴晴雨雪风"
    "待办日历时钟温湿高中低体感降水提醒主界面已完无有件事人早多少点分前后左右上下"
)
ASCII = "".join(chr(c) for c in range(0x20, 0x7F))
PUNCT = "，。！？、：；“”‘’（）【】《》—…·%°"


def _js_entry() -> str:
    shim = shutil.which("lv_font_conv")
    if not shim:
        raise SystemExit(
            "lv_font_conv not found; run: npm i -g lv_font_conv --registry=https://registry.npmmirror.com"
        )
    candidate = Path(shim).parent / "node_modules" / "lv_font_conv" / "lv_font_conv.js"
    if candidate.exists():
        return str(candidate)
    fallback = Path.home() / "AppData" / "Roaming" / "npm" / "node_modules" / "lv_font_conv" / "lv_font_conv.js"
    if fallback.exists():
        return str(fallback)
    raise SystemExit(f"lv_font_conv entry not found near {shim}")


def gb2312_level1() -> str:
    """GB2312 一级汉字（3755 字）：0xB0-0xD7 区，每区 0xA1-0xFE。"""
    chars = []
    for hi in range(0xB0, 0xD8):
        for lo in range(0xA1, 0xFF):
            try:
                chars.append(bytes([hi, lo]).decode("gb2312"))
            except UnicodeDecodeError:
                continue
    return "".join(chars)


def collect_charset() -> str:
    """基础字符集 + 自动扫描 UI 源码里的中文字符串字面量（避免漏字出现空白方块）。"""
    chars = set(CJK_CORE) | set(ASCII) | set(PUNCT)
    sources = sorted((ROOT / "firmware" / "main" / "ui").glob("*.cc"))
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for literal in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
            chars.update(re.findall(r"[\u4e00-\u9fff]", literal))
    print(f"[charset] ui-scanned set = {len(chars)} chars from {len(sources)} sources")
    return "".join(sorted(chars))


def _run(name: str, font: Path, size: int, bpp: int, chars: str, fmt: str, out: Path) -> None:
    if not font.exists():
        raise SystemExit(f"font not found: {font}")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "node", _js_entry(), "--no-compress", "--format", fmt,
        "--bpp", str(bpp), "--size", str(size), "--font", str(font),
        "--symbols", chars,
    ]
    if fmt == "lvgl":
        cmd += ["--lv-font-name", name, "--lv-include", "lvgl.h"]
    cmd += ["-o", str(out)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stdout[-500:], file=sys.stderr)
        print(result.stderr[-500:], file=sys.stderr)
        raise SystemExit(f"lv_font_conv failed: {name} ({fmt})")
    print(f"[{name}] {fmt} size={size} bpp={bpp} chars={len(chars)} -> {out.name} "
          f"({out.stat().st_size / 1024:.1f} KB)")


def main() -> int:
    cjk_set = collect_charset()
    gb_set = gb2312_level1() + ASCII + PUNCT
    print(f"[charset] GB2312 level-1 = {len(gb_set)} chars")

    # 数字：编进固件（体积很小）
    _run("font_d1_120", DIGIT_FONT, 120, 4, DIGITS, "lvgl", CODE_DIR / "font_d1_120.c")
    _run("font_d2_96", DIGIT_FONT, 96, 4, DIGITS, "lvgl", CODE_DIR / "font_d2_96.c")

    # 中文：进 assets 分区（bin）
    _run("font_c1_44", CJK_FONT, 44, 2, cjk_set, "bin", BIN_DIR / "font_c1_44.bin")
    _run("font_c2_30", CJK_FONT, 30, 1, gb_set, "bin", BIN_DIR / "font_c2_30.bin")
    _run("font_c3_22", CJK_FONT, 22, 1, gb_set, "bin", BIN_DIR / "font_c3_22.bin")

    total = sum(p.stat().st_size for p in BIN_DIR.glob("*.bin"))
    print(f"[assets] font bins total = {total / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
