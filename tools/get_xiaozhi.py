"""Resumable download of the xiaozhi-esp32 v2.5.2 source tarball (GitHub mirrors)."""
import os
import sys
import time
import urllib.request

DEST = r"C:\Users\LENOVO\Desktop\deepseek-deskpet\tools\xiaozhi-v2.5.2.tar.gz"
URLS = [
    "https://gh-proxy.com/https://github.com/78/xiaozhi-esp32/archive/refs/tags/v2.5.2.tar.gz",
    "https://github.com/78/xiaozhi-esp32/archive/refs/tags/v2.5.2.tar.gz",
    "https://ghproxy.net/https://github.com/78/xiaozhi-esp32/archive/refs/tags/v2.5.2.tar.gz",
]


def total_size(url):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return int(r.headers.get("Content-Length") or 0)


def download(url, tries=40, chunk=256 * 1024):
    have = os.path.getsize(DEST) if os.path.exists(DEST) else 0
    total = total_size(url)
    print("size=%.1f MB, have=%.1f MB" % (total / 1048576, have / 1048576))
    t0 = time.time()
    for attempt in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            if have:
                req.add_header("Range", "bytes=%d-" % have)
            with urllib.request.urlopen(req, timeout=60) as resp:
                mode = "ab" if have and resp.status == 206 else "wb"
                if mode == "wb":
                    have = 0
                with open(DEST, mode) as fh:
                    while True:
                        data = resp.read(chunk)
                        if not data:
                            break
                        fh.write(data)
                        have += len(data)
                        if have % (8 * 1048576) < chunk:
                            rate = have / 1024 / max(time.time() - t0, .001)
                            print("  %.1f/%.1f MB  %.0f KB/s" % (have / 1048576, total / 1048576, rate))
            if total and have >= total:
                print("complete: %.1f MB" % (have / 1048576))
                return True
            print("ended early at %.1f/%.1f MB, resuming" % (have / 1048576, total / 1048576))
        except Exception as exc:  # noqa: BLE001
            print("  attempt %d: %s: %s" % (attempt, type(exc).__name__, str(exc)[:80]))
            have = os.path.getsize(DEST) if os.path.exists(DEST) else 0
            time.sleep(min(2 * attempt, 10))
    return False


for url in URLS:
    print("== %s" % url)
    try:
        if download(url):
            sys.exit(0)
    except Exception as exc:  # noqa: BLE001
        print("  failed: %s" % exc)
    print("  switching mirror")
sys.exit(1)
