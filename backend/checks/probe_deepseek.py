"""探测 DeepSeek ASR/TTS 真实请求/响应结构（一次性，成本极低）。

目的：把 asr.py / tts.py 从"按文档猜"改成"按真实响应实现"。
不打印 API Key；只打印状态码、Content-Type、长度与响应片段。
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import audio_ops  # noqa: E402
from app.config import settings  # noqa: E402

TEXT = "你好，明天下午三点开会"
OUT = Path(__file__).resolve().parent.parent.parent / "tools"
OUT.mkdir(exist_ok=True)


def mask(value: str) -> str:
    return f"{value[:6]}...{value[-4:]}" if len(value) > 12 else "***"


async def probe_tts(client: httpx.AsyncClient, path: str, fmt: str) -> bytes | None:
    url = settings.deepseek_base_url + path
    body = {"text": TEXT, "voice_id": "stella", "format": fmt}
    try:
        resp = await client.post(url, json=body)
    except httpx.HTTPError as exc:
        print(f"  {path} fmt={fmt}: transport error {exc}")
        return None
    ctype = resp.headers.get("content-type", "")
    print(f"  POST {path} fmt={fmt} -> {resp.status_code} {ctype} {len(resp.content)} B")
    if resp.status_code >= 400 or "json" in ctype:
        print("    body:", resp.text[:400].replace("\n", " "))
        return None
    return resp.content


async def probe_asr(client: httpx.AsyncClient, path: str, wav: bytes) -> None:
    url = settings.deepseek_base_url + path
    try:
        resp = await client.post(url, files={"file": ("probe.wav", wav, "audio/wav")})
    except httpx.HTTPError as exc:
        print(f"  {path}: transport error {exc}")
        return
    print(f"  POST {path} -> {resp.status_code} {resp.headers.get('content-type','')} {len(resp.content)} B")
    print("    body:", resp.text[:500].replace("\n", " "))


async def main() -> int:
    if not settings.deepseek_api_key:
        print("no API key")
        return 2
    print(f"base={settings.deepseek_base_url} key={mask(settings.deepseek_api_key)}")
    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}"}

    async with httpx.AsyncClient(timeout=60.0, headers=headers) as client:
        print("\n[TTS]")
        pcm = await probe_tts(client, "/v1/tools/tts", "pcm")
        wav_audio = await probe_tts(client, "/v1/tools/tts", "wav")
        if pcm:
            (OUT / "tts_probe_pcm.bin").write_bytes(pcm)
            print(f"    saved pcm: {len(pcm)} B -> tools/tts_probe_pcm.bin")
        if wav_audio:
            (OUT / "tts_probe.wav").write_bytes(wav_audio)
            print(f"    saved wav: {len(wav_audio)} B -> tools/tts_probe.wav")

        print("\n[ASR]")
        if wav_audio:
            await probe_asr(client, "/v1/tools/asr", wav_audio)
        if pcm:
            # 把 pcm 按 24k 包成 WAV 再试一次（验证"裸 PCM 也能用"）
            wav = audio_ops.pcm_to_wav(pcm, 24000)
            (OUT / "tts_probe_from_pcm.wav").write_bytes(wav)
            await probe_asr(client, "/v1/tools/asr", wav)

        print("\n[兜底：OpenAI 风格端点]")
        for path in ("/v1/audio/speech", "/v1/audio/transcriptions"):
            url = settings.deepseek_base_url + path
            try:
                if path.endswith("speech"):
                    resp = await client.post(url, json={"model": "tts-1", "input": TEXT, "voice": "alloy"})
                else:
                    resp = await client.post(url, files={"file": ("p.wav", b"RIFF", "audio/wav")})
                print(f"  POST {path} -> {resp.status_code} {resp.headers.get('content-type','')}")
            except httpx.HTTPError as exc:
                print(f"  POST {path} -> transport error {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
