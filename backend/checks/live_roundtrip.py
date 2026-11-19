"""T4 真联调：TTS → Opus(24k/20ms) → 解码 → WAV(16k/24k) → ASR，全链路回环。

不用控制台打印中文（Windows 控制台是 GBK 会乱码），结果写到
backend/checks/last_roundtrip.json（UTF-8），用编辑器/read 工具看。

用法：backend\\.venv\\Scripts\\python.exe checks\\live_roundtrip.py
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import asr, audio_ops, tts  # noqa: E402
from app.config import AUDIO_DOWN_FRAME_MS, AUDIO_DOWN_RATE, settings  # noqa: E402

OUT = Path(__file__).resolve().parent
SENTENCE = "明天下午三点开会"


def ascii_safe(value: str) -> str:
    return value.encode("ascii", "backslashreplace").decode("ascii")


async def main() -> int:
    result: dict = {"sentence": SENTENCE}
    if not settings.deepseek_api_key:
        print("no API key (backend/.env missing?)")
        return 2

    # 1) TTS → 24k PCM
    pcm = await tts.synthesize_pcm(SENTENCE, voice_id="stella")
    result["tts_pcm_bytes"] = len(pcm)
    result["tts_pcm_ms"] = round(len(pcm) / 2 / AUDIO_DOWN_RATE * 1000)
    print(f"tts: {len(pcm)} B pcm = {result['tts_pcm_ms']} ms @24k")

    # 2) 按 20ms 编 Opus（下行实际路径）
    packets = audio_ops.encode_opus_packets(pcm, rate=AUDIO_DOWN_RATE, frame_ms=AUDIO_DOWN_FRAME_MS)
    result["opus_packets"] = len(packets)
    result["opus_avg_bytes"] = round(sum(len(p) for p in packets) / max(len(packets), 1), 1)
    result["opus_kbps"] = round(sum(len(p) for p in packets) * 8 / (len(pcm) / 2 / AUDIO_DOWN_RATE) / 1000, 1)
    print(f"opus: {len(packets)} packets, avg {result['opus_avg_bytes']} B, {result['opus_kbps']} kbps")

    # 3) 模拟设备侧解码（下行 24k）→ 16k 给 ASR 也试一遍
    decoded_24 = audio_ops.decode_opus_packets(packets, rate=AUDIO_DOWN_RATE)
    wav_24 = audio_ops.pcm_to_wav(decoded_24, AUDIO_DOWN_RATE)
    decoded_16 = audio_ops.decode_opus_packets(packets, rate=16000)
    wav_16 = audio_ops.pcm_to_wav(decoded_16, 16000)
    (OUT / "roundtrip_24k.wav").write_bytes(wav_24)
    (OUT / "roundtrip_16k.wav").write_bytes(wav_16)
    result["decoded_24_ms"] = round(len(decoded_24) / 2 / AUDIO_DOWN_RATE * 1000)
    print(f"decode: 24k {result['decoded_24_ms']} ms, 16k {len(decoded_16)//32000*1000} ms")

    # 4) ASR 两条都测：24k wav（TTS 原采样率）与 16k wav（文档 §5.4 推荐口径）
    for label, wav in (("24k", wav_24), ("16k", wav_16)):
        try:
            text = await asr.transcribe_wav(wav, filename=f"roundtrip_{label}.wav")
            result[f"asr_{label}_text"] = text
            result[f"asr_{label}_match"] = SENTENCE in text
            print(f"asr[{label}]: {ascii_safe(text)} match={result[f'asr_{label}_match']}")
        except asr.AsrError as exc:
            result[f"asr_{label}_error"] = f"{exc.code}: {exc.message}"
            print(f"asr[{label}] error: {exc.code} {ascii_safe(exc.message)}")

    (OUT / "last_roundtrip.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ok = result.get("asr_24k_match") or result.get("asr_16k_match")
    print("RESULT:", "PASS" if ok else "FAIL", "(detail: backend/checks/last_roundtrip.json)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
