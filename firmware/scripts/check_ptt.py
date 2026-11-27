"""Assert the approved DaFeiYu PTT-only build configuration (read-only)."""
from pathlib import Path
import sys


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("sdkconfig")
    lines = set(path.read_text(encoding="utf-8").splitlines())
    required = (
        "CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_2_16=y",
        "CONFIG_WAKE_WORD_DISABLED=y",
        "CONFIG_USE_DEVICE_AEC=y",
    )
    forbidden = (
        "CONFIG_USE_AFE_WAKE_WORD=y", "CONFIG_USE_ESP_WAKE_WORD=y",
        "CONFIG_USE_CUSTOM_WAKE_WORD=y", "CONFIG_SEND_WAKE_WORD_DATA=y",
    )
    errors = ["missing " + line for line in required if line not in lines]
    errors += ["unexpected " + line for line in forbidden if line in lines]
    if errors:
        raise SystemExit("[check_ptt] FAILED: " + "; ".join(errors))
    print("[check_ptt] OK: KEY manual PTT, wake word off, device AEC retained")


if __name__ == "__main__":
    main()
