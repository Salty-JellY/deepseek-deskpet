"""公开合成语音基线：输入 TTS 一次 + 关闭/开启思考各一轮（最多九次 API 调用）。

临时库、假设备、丢弃音频下行；不使用麦克风/串口，不改用户配置或业务数据。
沿用真实 ASR/分类/回答/TTS/Opus/节流代码；结果是服务端首包，不是设备出声。
"""
import asyncio
import gc
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


class Sink:
    def __init__(self):
        self.first_packet_at = None
        self.count = 0

    async def send_json(self, message):
        pass

    async def send_bytes(self, frame):
        if self.first_packet_at is None:
            self.first_packet_at = time.monotonic()
        self.count += 1


async def measure():
    from app import audio_ops, db, pipeline, profiles, tts, ws
    from app.config import settings

    assert settings.deepseek_model == "deepseek-flash", "Only the approved Flash model is allowed"
    db.init_db()
    dispatch = pipeline._dispatch

    async def protected_dispatch(device, intent, result, **kwargs):
        if intent.intent != "chitchat":
            raise RuntimeError("Synthetic question misclassified; business actions are disabled in this probe")
        return await dispatch(device, intent, result, **kwargs)

    pipeline._dispatch = protected_dispatch
    public_question = "天空为什么是蓝色的？请用两句话回答。"
    started = time.monotonic()
    input_pcm = await tts.synthesize_pcm(public_question, voice_id="stella")
    print(f"Synthetic input prepared; tts_ms={round((time.monotonic()-started)*1000)}; audio_ms={round(len(input_pcm)/48)}", flush=True)
    # PyAV 工具产生 20ms 合成输入，与真机 60ms 上行不同；不用于评价 PTT/上传。
    upstream = audio_ops.encode_opus_packets(audio_ops.resample_pcm(input_pcm, 24000, 16000), rate=16000)
    for thinking in (False, True):
        device = "latency-probe-thinking-" + str(thinking).lower()
        profile = profiles.AssistantProfile(thinking=thinking, reply_limit=80)
        profiles.save(device, profile, 0)
        utterance = ws.AudioUtterance(device, "synthetic-only", 3, payloads=upstream, round_id=1,
                                      submitted_at=time.monotonic())
        sink = Sink()
        result = await pipeline.handle_utterance(sink, utterance)
        assert result.intent == "chitchat" and result.error is None
        assert result.packets == sink.count > 0 and len(result.reply) <= 80
        fields = result.extra["timing"]
        assert fields["outcome"] == "ok" and sink.first_packet_at is not None
        assert abs(fields["first_audio_ms"] - (sink.first_packet_at-utterance.submitted_at)*1000) < 3
        print(json.dumps({"thinking": thinking, "reply_chars": len(result.reply), "packets": sink.count,
                          **fields}, ensure_ascii=True, sort_keys=True), flush=True)
        if "tts_first_chunk_ms" in fields:
            print(f"TTS time after first chunk (not a promised streaming improvement): {max(0,fields['tts_ms']-fields['tts_first_chunk_ms'])} ms", flush=True)
    print("PASS: two synthetic server-side rounds; no real device, user audio, profile or business changes", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING)
    with tempfile.TemporaryDirectory(prefix="deskpet-latency-") as directory:
        os.environ["DESKPET_DB_PATH"] = str(Path(directory) / "isolated.db")
        try:
            asyncio.run(measure())
        finally:
            # 旧 db.init_db 使用 SQLite 事务上下文；释放 GC 引用后清理临时文件。
            gc.collect()
