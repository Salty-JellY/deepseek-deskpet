"""Host build inputs for the real backend config and existing ESP-IDF URL parser."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
WIFI = ROOT / "managed_components/78__esp-wifi-connect"
FIXTURE = Path(__file__).parent / "fixtures/backend"


def backend_inputs(directory):
    parser = Path(os.environ.get("IDF_PATH", "/nonexistent")) / "components/http_parser"
    if not (parser / "http_parser.c").is_file():
        raise unittest.SkipTest("export ESP-IDF to test the real HTTP URL parser")
    compiler = shutil.which("gcc")
    if not compiler:
        raise unittest.SkipTest("native gcc required")
    obj = directory / "http_parser.o"
    subprocess.run([compiler, "-std=c99", "-c", str(parser / "http_parser.c"),
                    "-o", str(obj)], check=True, capture_output=True, timeout=60)
    return [str(ROOT / "main/app/backend_config.cc"), str(WIFI / "ota_url.cc"), str(obj),
            "-I", str(FIXTURE), "-I", str(parser), "-I", str(WIFI / "include")]
