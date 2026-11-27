"""Validate committed firmware sources, then restore and rebuild the user's worktree.

Only the three remaining modified UI sources are temporarily overlaid; byte-exact
backups and guarded restoration protect the earlier calendar/todo work.
"""
from pathlib import Path
import hashlib
import subprocess

ROOT = Path(__file__).resolve().parents[1]
FW = ROOT / "firmware"
FILES = ("main/ui/dafeiyu_ui.cc", "main/ui/dafeiyu_ui.h", "main/ui/ctrl_binding.cc")


def build(log):
    import os
    temporary = ROOT / "tools" / "alarm-build-temp"
    temporary.mkdir(exist_ok=True)
    environment = {**os.environ, "TEMP": str(temporary), "TMP": str(temporary)}
    command = "$ErrorActionPreference='Continue'; $setup=Get-Content -Encoding UTF8 -Raw tools\\idf-env.ps1; Invoke-Expression $setup; Set-Location firmware; & $script:IdfPy scripts\\build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16; exit $LASTEXITCODE"
    with (ROOT / "tools" / log).open("wb") as output:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], cwd=ROOT, env=environment, stdout=output, stderr=subprocess.STDOUT, timeout=600).returncode


def main():
    originals = {name: (FW / name).read_bytes() for name in FILES}
    committed = {name: subprocess.check_output(["git", "-C", str(FW), "show", "HEAD:" + name]) for name in FILES}
    backup = ROOT / "tools" / "alarm-head-source-backup"
    for name, content in originals.items():
        destination = backup / name
        destination.parent.mkdir(exist_ok=True, parents=True)
        destination.write_bytes(content)
    head_status = None
    try:
        for name, content in committed.items():
            (FW / name).write_bytes(content)
        assert not subprocess.check_output(["git", "-C", str(FW), "diff", "--name-only", "--", "main"]).strip()
        head_status = build("codex-alarms-head-firmware.log")
        print("Committed firmware source build exit:", head_status, flush=True)
    finally:
        for name, content in originals.items():
            path = FW / name
            if path.read_bytes() != committed[name]:
                raise RuntimeError("Concurrent edit retained; original backup at " + str(backup / name))
            path.write_bytes(content)
    assert all((FW / name).read_bytes() == content for name, content in originals.items())
    print("Original calendar/todo UI sources restored byte-for-byte", flush=True)
    final_status = build("codex-alarms-firmware-final.log")
    print("Full worktree build exit:", final_status, flush=True)
    print("UI source SHA256:", {name: hashlib.sha256(content).hexdigest() for name, content in originals.items()}, flush=True)
    return head_status or final_status


if __name__ == "__main__":
    raise SystemExit(main())
