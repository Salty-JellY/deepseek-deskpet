"""T5 真组件全链路自测（不接设备，其余全真）。

链路：TTS(生成"用户语音") → 重采样 16k → 编 Opus 16k/20ms（模拟设备上行）
      → pipeline：解码 → ASR → 意图 → 落库 + ui.confirm → TTS 回复 → 20ms 节流下行

只替换了两样东西：WS 连接（FakeWS）、控制通道推送（记录到内存）。
结果写 backend/checks/live_pipeline.json。
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="deskpet-live-"))
os.environ["DESKPET_DB_PATH"] = str(_TMP / "deskpet.db")
os.environ.setdefault("DESKPET_DEVICE_TOKEN", "")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import audio_ops, db, pipeline, todos, tts  # noqa: E402
from app import ws as ws_mod  # noqa: E402
from app.config import AUDIO_DOWN_RATE, AUDIO_UP_RATE  # noqa: E402

OUT = Path(__file__).resolve().parent / "live_pipeline.json"
DEVICE = "dev-live-e2e"
COMMAND = "明天下午三点提醒我交数据库作业"


class FakeWS:
    def __init__(self) -> None:
        self.json_messages: list[dict] = []
        self.frames: list[bytes] = []

    async def send_json(self, message: dict) -> None:
        self.json_messages.append(message)

    async def send_bytes(self, data: bytes) -> None:
        self.frames.append(data)


async def main() -> int:
    db.init_db()
    pushed: list[dict] = []

    async def record_control(device_id: str, message: dict) -> bool:
        pushed.append(message)
        return True

    pipeline.hub.send_control = record_control

    # 1) 用 TTS 生成"用户说的话"，再按设备口径做成 16k Opus 帧
    spoken = await tts.synthesize_pcm(COMMAND)
    pcm16 = audio_ops.resample_pcm(spoken, AUDIO_DOWN_RATE, AUDIO_UP_RATE)
    up_packets = audio_ops.encode_opus_packets(
        pcm16, rate=AUDIO_UP_RATE, frame_ms=20, bit_rate=24000
    )
    print(f"synthetic uplink: {len(spoken)} B@24k -> {len(pcm16)} B@16k -> {len(up_packets)} opus packets")

    session = ws_mod.AudioSession(device_id=DEVICE, session_id="live", protocol_version=3)
    session.payloads = up_packets
    fake_ws = FakeWS()

    result = await pipeline.handle_utterance(fake_ws, session)

    written = todos.list_open(DEVICE)
    summary = {
        "command": COMMAND,
        "asr_text": result.text,
        "intent": result.intent,
        "reply": result.reply,
        "error": str(result.error) if result.error else None,
        "todo_id": result.todo_id,
        "todos_in_db": written,
        "control_pushed": [msg.get("type") for msg in pushed],
        "confirm": next((m for m in pushed if m.get("type") == "ui.confirm"), None),
        "audio_channel_json": [m.get("type") for m in fake_ws.json_messages],
        "downlink_packets": result.packets,
        "downlink_first_frame_bytes": len(fake_ws.frames[0]) if fake_ws.frames else 0,
    }
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    ok = (
        result.error is None
        and result.intent in ("todo_add", "alarm_set")
        and len(written) == 1
        and summary["confirm"] is not None
        and result.packets > 0
        and "数据库" in (written[0]["title"] if written else "")
    )
    print(
        "intent=%s reply_chars=%d todos=%d confirm=%s downlink=%d frames=%d"
        % (result.intent, len(result.reply or ""), len(written), bool(summary["confirm"]),
           result.packets, len(fake_ws.frames))
    )
    print("RESULT:", "PASS" if ok else "FAIL", "-> backend/checks/live_pipeline.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
