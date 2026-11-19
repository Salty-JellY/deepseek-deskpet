"""DeepSeek ASR 客户端（已与真实 API 对齐，2026-11-18 实测）。

端点：POST {base}/v1/tools/asr（multipart，字段名 file）
输入：16bit PCM WAV 或 Ogg Opus，采样率支持 8k/16k/22.05k/24k/32k/44.1k/48k
限制：≤8MiB、≤120s、整段非流式（PTT 天然契合）

实测响应（HTTP 200, application/json）：
    {"request_id":"936976bc-...","text":"明天下午三点开会。","duration_ms":2560}
即文本在顶层 `text`；`duration_ms` 可用于日志/计时。空文本要转 asr_empty 而不是猜。
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import settings
from .protocol import ErrorCode

logger = logging.getLogger(__name__)

ASR_PATH = "/v1/tools/asr"
MAX_BYTES = 8 * 1024 * 1024


class AsrError(Exception):
    """ASR 失败；code 用 ADR-002 §4.4 的错误码。"""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _extract_text(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if not isinstance(payload, dict):
        return ""
    for key in ("text", "transcript", "result"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = _extract_text(value)
            if nested:
                return nested
    data = payload.get("data")
    if isinstance(data, (dict, str)):
        return _extract_text(data)
    segments = payload.get("segments")
    if isinstance(segments, list):
        joined = "".join(
            str(seg.get("text", "")) for seg in segments if isinstance(seg, dict)
        ).strip()
        if joined:
            return joined
    return ""


def _require_key() -> str:
    if not settings.deepseek_api_key:
        raise AsrError(ErrorCode.AUTH_FAILED, "DESKPET_DEEPSEEK_KEY is not set")
    return settings.deepseek_api_key


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_require_key()}"}


async def transcribe_wav(wav: bytes, *, filename: str = "speech.wav") -> str:
    """把一段 WAV 交给 DeepSeek ASR，返回识别文本（可能为空，调用方转 asr_empty）。"""
    if len(wav) > MAX_BYTES:
        raise AsrError(ErrorCode.RATE_LIMITED, f"audio too large: {len(wav)} B > {MAX_BYTES} B")

    url = settings.deepseek_base_url + ASR_PATH
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            resp = await client.post(
                url,
                headers=_headers(),
                files={"file": (filename, wav, "audio/wav")},
            )
    except httpx.TimeoutException as exc:
        raise AsrError(ErrorCode.UPSTREAM_TIMEOUT, f"asr timeout: {exc}") from exc
    except httpx.HTTPError as exc:
        raise AsrError(ErrorCode.UPSTREAM_TIMEOUT, f"asr transport error: {exc}") from exc

    if resp.status_code == 429:
        raise AsrError(ErrorCode.RATE_LIMITED, "asr rate limited")
    if resp.status_code in (401, 403):
        raise AsrError(ErrorCode.AUTH_FAILED, f"asr auth failed: HTTP {resp.status_code}")
    if resp.status_code >= 400:
        raise AsrError(
            ErrorCode.UPSTREAM_TIMEOUT, f"asr HTTP {resp.status_code}: {resp.text[:200]}"
        )

    try:
        payload = resp.json()
    except ValueError:
        payload = resp.text

    text = _extract_text(payload)
    if not text:
        raise AsrError(ErrorCode.ASR_EMPTY, "asr returned empty text")
    duration_ms = payload.get("duration_ms") if isinstance(payload, dict) else None
    logger.info("asr ok: %d chars, duration_ms=%s", len(text), duration_ms)
    return text
