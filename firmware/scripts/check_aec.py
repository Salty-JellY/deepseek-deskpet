"""构建门禁：断言设备侧 AEC 真的生效（ADR-005 §4.2）。

背景：`sdkconfig_append` 里的 `CONFIG_USE_DEVICE_AEC=y` 曾因 Kconfig depends
白名单缺本板而被**静默丢弃**（sdkconfig 里既无 =y 也无 is not set）。
以后同类问题必须在构建后立刻失败，而不是靠人眼看 sdkconfig。

用法（在 firmware/ 目录、build 之后执行）：
    python scripts/check_aec.py                 # 默认读 build/../sdkconfig
    python scripts/check_aec.py path/to/sdkconfig

注意：本脚本只**读** sdkconfig，不修改任何生成产物（AGENTS.md 禁止手改）。
ADR-005 原文写的是 check_aec.sh；这里用 .py 以便在 Windows 与 Linux 上一致运行，
行为等价（同样的断言与退出码）。
"""
from __future__ import annotations

import sys
from pathlib import Path

EXPECTED = {
    "CONFIG_USE_DEVICE_AEC": "y",
    "CONFIG_USE_AUDIO_PROCESSOR": "y",
    "CONFIG_USE_SERVER_AEC": "n",
}


def parse_assignments(text: str) -> dict[str, str]:
    """把 sdkconfig 解析成 {symbol: value}；`# X is not set` 记为 'n'。"""
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# ") and line.endswith(" is not set"):
            result[line[2:-len(" is not set")].strip()] = "n"
            continue
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        result[key.strip()] = value.strip().strip('"')
    return result


def check(path: Path) -> list[str]:
    if not path.exists():
        return [f"sdkconfig not found: {path} (build first)"]
    assignments = parse_assignments(path.read_text(encoding="utf-8", errors="replace"))
    problems: list[str] = []
    for symbol, expected in EXPECTED.items():
        actual = assignments.get(symbol)
        if actual is None:
            problems.append(f"{symbol} is absent from sdkconfig (dependency silently dropped?)")
        elif actual != expected:
            problems.append(f"{symbol}={actual}, expected {expected}")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        path = Path(argv[1])
    else:
        path = Path(__file__).resolve().parent.parent / "sdkconfig"
    problems = check(path)
    if problems:
        print("[check_aec] FAILED", file=sys.stderr)
        for item in problems:
            print(f"  - {item}", file=sys.stderr)
        print(
            "  hint: ensure BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16 is in the "
            "USE_DEVICE_AEC depends list (see ADR-005)",
            file=sys.stderr,
        )
        return 1
    print("[check_aec] OK: device AEC on, server AEC off, AFE present")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
