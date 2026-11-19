"""Download one ffmpeg-static binary (ffmpeg or ffprobe) from npmmirror."""
import gzip
import shutil
import sys
import time
import urllib.request
from pathlib import Path

TOOLS = Path(r"C:\Users\LENOVO\Desktop\deepseek-deskpet\tools")
BIN = TOOLS / "ffmpeg" / "bin"
BASE = "https://registry.npmmirror.com/-/binary/ffmpeg-static/b6.1.1/%s-win32-x64.gz"


def fetch(name):
    url = BASE % name
    gz = TOOLS / ("%s-win32-x64.gz" % name)
    exe = BIN / ("%s.exe" % name)
    BIN.mkdir(parents=True, exist_ok=True)
    print("== %s ==" % name)
    if gz.exists() and gz.stat().st_size < 1024 * 1024:
        gz.unlink()
    if not gz.exists():
        print("  downloading", url)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=60) as resp, open(gz, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if done % (4 * 1024 * 1024) < 256 * 1024:
                    print("    %.1f/%.1f MB  %.0f KB/s"
                          % (done / 1048576, total / 1048576, done / 1024 / max(time.time() - t0, .001)))
    with gzip.open(gz, "rb") as src, open(exe, "wb") as dst:
        shutil.copyfileobj(src, dst)
    gz.unlink()
    print("  -> %s (%.1f MB)" % (exe, exe.stat().st_size / 1048576))
    return exe


if __name__ == "__main__":
    for n in sys.argv[1:] or ["ffmpeg"]:
        fetch(n)
