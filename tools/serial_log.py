"""读串口日志（等价于 idf.py monitor，但不抢占终端、可落盘）。

用法：
  python tools\\serial_log.py                 # COM3, 115200, 读 15 秒
  python tools\\serial_log.py -s 60           # 读 60 秒
  python tools\\serial_log.py -p COM5 -s 30
  python tools\\serial_log.py --reset         # 先驱动 DTR/RTS 复位再读（抓 boot 日志）

输出：实时打印 + 追加写入 tools/boot.log（UTF-8）。
Ctrl+C 可提前结束。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "tools" / "boot.log"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-p", "--port", default="COM3")
    ap.add_argument("-b", "--baud", type=int, default=115200)
    ap.add_argument("-s", "--seconds", type=float, default=15.0)
    ap.add_argument("--reset", action="store_true", help="先拉 DTR/RTS 复位再读")
    args = ap.parse_args()

    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        port = serial.Serial(args.port, args.baud, timeout=0.2)
    except serial.SerialException as exc:
        print(f"打开 {args.port} 失败: {exc}", file=sys.stderr)
        print("提示：端口被 idf.py monitor / 其他程序占用时会这样", file=sys.stderr)
        return 2

    if args.reset:
        # esptool 的经典复位时序：DTR 拉低 → 释放 → RTS 拉低
        port.setDTR(False)
        port.setRTS(True)
        time.sleep(0.1)
        port.setRTS(False)
        time.sleep(0.1)

    print(f"# 读取 {args.port} @ {args.baud}，{args.seconds:.0f}s，同时写入 {LOG}")
    deadline = time.time() + args.seconds
    lines = 0
    try:
        with LOG.open("a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"\n===== capture {time.strftime('%Y-%m-%d %H:%M:%S')} ({args.port}) =====\n")
            while time.time() < deadline:
                data = port.read(4096)
                if not data:
                    continue
                text = data.decode("utf-8", "replace")
                sys.stdout.write(text)
                sys.stdout.flush()
                fh.write(text)
                lines += text.count("\n")
    except KeyboardInterrupt:
        print("\n# 手动结束")
    finally:
        port.close()
    print(f"\n# 结束，共 {lines} 行；日志已追加到 {LOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
