"""Isolated management UI QA using the installed Edge browser; no real DB/API calls.

Run `serve` on port 8011, start Edge with debugging port 9237 and a fresh profile,
then run `check`. The token below belongs only to this isolated loopback test.
"""
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
QA_TOKEN = "manage-browser-qa-only"
QA_DEVICE = "qa-deskpet"


def serve():
    directory = ROOT / "tools" / "manage-qa"
    directory.mkdir(exist_ok=True)
    os.environ["DESKPET_DB_PATH"] = str(directory / "qa.db")
    os.environ["DESKPET_DEEPSEEK_KEY"] = ""
    os.environ["DESKPET_ADMIN_TOKEN"] = QA_TOKEN
    sys.path.insert(0, str(ROOT / "backend"))
    from app import db, main, tts
    from contextlib import closing
    import uvicorn

    db.init_db()
    with closing(db.connect()) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO devices(device_id) VALUES(?)", (QA_DEVICE,))
        conn.execute("DELETE FROM assistant_profiles WHERE device_id=?", (QA_DEVICE,))

    async def no_weather(*args, **kwargs):
        return None, True

    async def voice(text, **kwargs):
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(24000)
            audio.writeframes(b"\0\0" * 7200)
        yield output.getvalue()

    main.weather.refresh = no_weather
    tts.stream_pcm = voice
    uvicorn.run(main.app, host="127.0.0.1", port=8011, log_level="warning")


async def check():
    import httpx
    import websockets

    target = httpx.put("http://127.0.0.1:9237/json/new?http://127.0.0.1:8011/manage", timeout=5).json()
    errors = []
    sequence = 0
    async with websockets.connect(target["webSocketDebuggerUrl"], origin="http://127.0.0.1:9237", max_size=15 * 1024 * 1024) as ws:
        async def command(method, params=None):
            nonlocal sequence
            sequence += 1
            current = sequence
            await ws.send(json.dumps({"id": current, "method": method, "params": params or {}}))
            while True:
                event = json.loads(await ws.recv())
                if event.get("method") == "Runtime.exceptionThrown":
                    errors.append(event["params"]["exceptionDetails"].get("text"))
                if event.get("id") == current:
                    if "error" in event:
                        raise RuntimeError(event["error"])
                    return event.get("result", {})

        async def evaluate(expression):
            result = await command("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
            if result.get("exceptionDetails"):
                raise RuntimeError(result["exceptionDetails"])
            return result.get("result", {}).get("value")

        async def until(expression):
            for _ in range(100):
                if await evaluate(expression):
                    return
                await asyncio.sleep(.1)
            raise AssertionError("UI timed out: " + expression)

        async def screenshot(name):
            metrics = await command("Page.getLayoutMetrics")
            size = metrics["cssContentSize"]
            result = await command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "clip": {"x": 0, "y": 0, "width": size["width"], "height": size["height"], "scale": 1}})
            (ROOT / "tools" / name).write_bytes(base64.b64decode(result["data"]))

        await command("Runtime.enable")
        await command("Page.enable")
        await command("Emulation.setDeviceMetricsOverride", {"width": 1200, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
        await until("document.getElementById('login-form') !== null")
        await evaluate("document.getElementById('password').value='wrong'; document.getElementById('login-form').requestSubmit()")
        await until("document.getElementById('login-message').textContent.includes('不正确')")
        await evaluate("document.getElementById('password').value=" + json.dumps(QA_TOKEN) + "; document.getElementById('login-form').requestSubmit()")
        await until("!document.getElementById('settings-panel').hidden && document.getElementById('device-id').value==='qa-deskpet' && !document.getElementById('save-button').disabled")
        assert await evaluate("document.documentElement.scrollWidth <= innerWidth")
        await screenshot("manage-desktop.png")
        await evaluate("""(() => {
            document.getElementById('assistant-name').value='QA 小鲸';
            document.getElementById('assistant-name').dispatchEvent(new Event('input'));
            document.getElementById('reply-limit').value=120;
            document.querySelector('input[name="voice"][value="tide"]').click();
            document.getElementById('thinking').click();
            document.getElementById('alarm-read').click();
            document.getElementById('alarm-write').click();
            document.getElementById('settings-form').requestSubmit();
        })()""")
        await until("document.getElementById('save-status').textContent==='已保存'")
        headers = {"Authorization": "Bearer " + QA_TOKEN}
        state = httpx.get("http://127.0.0.1:8011/api/manage/profile", params={"device_id": QA_DEVICE}, headers=headers).json()
        assert state["profile"]["name"] == "QA 小鲸"
        assert state["profile"]["voice_id"] == "tide" and not state["profile"]["thinking"]
        assert state["profile"]["reply_limit"] == 120
        assert state["profile"]["alarm_read"] is False and state["profile"]["alarm_write"] is False
        await evaluate("document.getElementById('preview-button').click()")
        await until("!document.getElementById('voice-audio').hidden && document.getElementById('voice-audio').readyState>0")
        assert await evaluate("document.getElementById('preview-message').textContent.includes('暗潮')")
        await evaluate("document.getElementById('clear-memory').click()")
        await until("document.getElementById('save-status').textContent==='近期对话已清空'")
        await command("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
        await asyncio.sleep(.2)
        assert await evaluate("document.documentElement.scrollWidth <= innerWidth")
        await screenshot("manage-mobile.png")
        await evaluate("window.confirm=()=>true; document.getElementById('reset-defaults').click()")
        await until("document.getElementById('save-status').textContent==='已恢复默认'")
        assert await evaluate("document.getElementById('assistant-name').value==='大肥鱼' && document.getElementById('thinking').checked")
        assert await evaluate("document.getElementById('alarm-read').checked && document.getElementById('alarm-write').checked")
        await command("Page.reload")
        await until("document.getElementById('login-panel') !== null && !document.getElementById('login-panel').hidden")
        assert await evaluate("document.getElementById('password').value===''")
        assert not errors, errors
        await command("Page.close")
    print("PASS: wrong-token/login, device load, save/reload, selected-voice preview, memory clear, reset, desktop/mobile no overflow; JS exceptions=0")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    serve() if len(sys.argv) > 1 and sys.argv[1] == "serve" else asyncio.run(check())
