"""Probe download speed of GitHub mirrors/proxies for the xiaozhi-esp32 tarball."""
import time
import urllib.request

TARBALL = "https://github.com/78/xiaozhi-esp32/archive/refs/tags/v2.5.2.tar.gz"

CANDIDATES = [
    ("direct", TARBALL),
    ("ghproxy.net", "https://ghproxy.net/" + TARBALL),
    ("gh-proxy.com", "https://gh-proxy.com/" + TARBALL),
    ("ghfast.top", "https://ghfast.top/" + TARBALL),
    ("hk.gh-proxy.com", "https://hk.gh-proxy.com/" + TARBALL),
    ("gitclone", "https://gitclone.com/github.com/78/xiaozhi-esp32"),
    ("jsdelivr-file", "https://cdn.jsdelivr.net/gh/78/xiaozhi-esp32@v2.5.2/README.md"),
]


def probe(name, url, nbytes=300000):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(nbytes)
            dt = time.time() - t0
            speed = len(data) / 1024 / max(dt, 0.001)
            print("%-16s OK   %6.0fKB %5.1fs  %6.0f KB/s" % (name, len(data) / 1024, dt, speed))
    except Exception as exc:  # noqa: BLE001
        print("%-16s FAIL %s: %s" % (name, type(exc).__name__, str(exc)[:90]))


for name, url in CANDIDATES:
    probe(name, url)
