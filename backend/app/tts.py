"""DeepSeek TTS 客户端（已与真实 API 对齐，2026-11-18 实测）。

端点：POST {base}/v1/tools/tts，body {text, voice_id, format}
输出：format=pcm 时是 **24kHz / 16bit / mono**，与 ADR-001 的下行 24k 完全对齐
      —— 服务端不做降采样，直接按 24k 切 20ms 帧编 Opus。

实测响应（HTTP 200）：
  format=pcm → Content-Type: `audio/pcm; rate=24000; encoding=signed-integer; bits=16; channels=1`
  format=wav → Content-Type: `audio/wav`
  两种都是**原始二进制流**（不是 JSON）。`parse_pcm_content_type()` 会解析这些参数，
  便于断言"服务端以为的采样率"与"hello 回的采样率"一致（ADR-001 §5 的变速风险）。
"""
from __future__ import annotations

import base64
import logging
from collections.abc import AsyncIterator

import httpx

from .config import AUDIO_DOWN_RATE, settings
from . import latency
from .protocol import ErrorCode

logger = logging.getLogger(__name__)

TTS_PATH = "/v1/tools/tts"
DEFAULT_VOICE = "stella"   # 女声；tide 为男声
CHUNK = 8192


def parse_pcm_content_type(value: str) -> dict[str, str]:
    """解析 `audio/pcm; rate=24000; bits=16; channels=1` → {rate, bits, channels, ...}。"""
    parts = [p.strip() for p in value.split(";")]
    params: dict[str, str] = {"mime": parts[0]} if parts and parts[0] else {}
    for item in parts[1:]:
        key, _, val = item.partition("=")
        if key.strip():
            params[key.strip().lower()] = val.strip()
    return params


class TtsError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _headers() -> dict[str, str]:
    if not settings.deepseek_api_key:
        raise TtsError(ErrorCode.AUTH_FAILED, "DESKPET_DEEPSEEK_KEY is not set")
    return {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Accept": "audio/pcm, application/octet-stream",
    }


def _payload(text: str, voice_id: str, fmt: str) -> dict[str, str]:
    return {"text": text, "voice_id": voice_id, "format": fmt}


def _map_status(status: int, body: str) -> TtsError:
    if status == 429:
        return TtsError(ErrorCode.RATE_LIMITED, "tts rate limited")
    if status in (401, 403):
        return TtsError(ErrorCode.AUTH_FAILED, f"tts auth failed: HTTP {status}")
    return TtsError(ErrorCode.UPSTREAM_TIMEOUT, f"tts HTTP {status}: {body[:200]}")


async def synthesize_pcm(
    text: str, *, voice_id: str = DEFAULT_VOICE, fmt: str = "pcm"
) -> bytes:
    """一次性取回整段音频（测试/短句用）。"""
    chunks = [chunk async for chunk in stream_pcm(text, voice_id=voice_id, fmt=fmt)]
    return b"".join(chunks)


async def stream_pcm(
    text: str, *, voice_id: str = DEFAULT_VOICE, fmt: str = "pcm"
) -> AsyncIterator[bytes]:
    """流式取回音频块。fmt=pcm 时是 24kHz/16bit/mono。"""
    if not text.strip():
        raise TtsError(ErrorCode.ASR_EMPTY, "empty text")
    url = settings.deepseek_base_url + TTS_PATH
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
            async with client.stream(
                "POST", url, headers=_headers(), json=_payload(text, voice_id, fmt)
            ) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "replace")
                    raise _map_status(resp.status_code, body)
                content_type = resp.headers.get("content-type", "")
                if content_type.startswith("application/json"):
                    body = await resp.aread()
                    raise TtsError(
                        ErrorCode.UPSTREAM_TIMEOUT,
                        "tts returned JSON instead of audio stream: %r" % body[:200],
                    )
                params = parse_pcm_content_type(content_type)
                if params.get("rate") and params["rate"] != str(AUDIO_DOWN_RATE):
                    # ADR-001 §5：hello 回 24k 而实际编码别的采样率 → 设备变速/变调
                    logger.warning(
                        "tts content-type rate=%s but downlink expects %d: %s",
                        params["rate"],
                        AUDIO_DOWN_RATE,
                        content_type,
                    )
                elif params:
                    logger.debug("tts content-type: %s", content_type)
                first_chunk = True
                async for chunk in resp.aiter_bytes(CHUNK):
                    if chunk:
                        if first_chunk:
                            latency.first_tts_chunk()
                            first_chunk = False
                        yield chunk
    except httpx.TimeoutException as exc:
        raise TtsError(ErrorCode.UPSTREAM_TIMEOUT, f"tts timeout: {exc}") from exc
    except httpx.HTTPError as exc:
        raise TtsError(ErrorCode.UPSTREAM_TIMEOUT, f"tts transport error: {exc}") from exc


def decode_json_audio(payload: dict) -> bytes:
    """兜底：某些 API 变体会把音频放在 JSON 里（base64）。"""
    for key in ("audio", "audio_base64", "data"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return base64.b64decode(value)
    raise TtsError(ErrorCode.UPSTREAM_TIMEOUT, f"no audio field in JSON: {list(payload)[:5]}")


def expected_rate() -> int:
    return AUDIO_DOWN_RATE
