"""真实 API 契约的单测（不打网络）：用 2026-11-18 实测到的响应形状做断言。

真实响应样本：
  ASR: {"request_id":"936976bc-...","text":"明天下午三点开会。","duration_ms":2560}
  TTS: Content-Type: audio/pcm; rate=24000; encoding=signed-integer; bits=16; channels=1
"""
import httpx
import pytest

from app import asr, tts
from app.protocol import ErrorCode


def test_parse_pcm_content_type_real_header():
    header = "audio/pcm; rate=24000; encoding=signed-integer; bits=16; channels=1"
    params = tts.parse_pcm_content_type(header)
    assert params["mime"] == "audio/pcm"
    assert params["rate"] == "24000"
    assert params["bits"] == "16"
    assert params["channels"] == "1"


def test_parse_content_type_degenerate():
    assert tts.parse_pcm_content_type("audio/wav")["mime"] == "audio/wav"
    assert tts.parse_pcm_content_type("") == {}


@pytest.fixture()
def key(monkeypatch):
    monkeypatch.setattr(asr.settings, "deepseek_api_key", "k")
    monkeypatch.setattr(tts.settings, "deepseek_api_key", "k")


@pytest.mark.asyncio
async def test_asr_real_response_shape(key, monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return httpx.Response(
            200,
            json={
                "request_id": "936976bc-dffc-4265-b79a-7354d195df87",
                "text": "明天下午三点开会。",
                "duration_ms": 2560,
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        asr.httpx,
        "AsyncClient",
        lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}),
    )
    text = await asr.transcribe_wav(b"\x00\x00")
    assert text == "明天下午三点开会。"
    assert captured["path"] == "/v1/tools/asr"


@pytest.mark.asyncio
async def test_tts_real_stream_shape(key, monkeypatch):
    payload = b"\x00\x01" * 24000  # 1 秒 24k

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=payload,
            headers={
                "content-type": "audio/pcm; rate=24000; encoding=signed-integer; bits=16; channels=1"
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        tts.httpx,
        "AsyncClient",
        lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}),
    )
    audio = await tts.synthesize_pcm("你好")
    assert audio == payload
    # 24k * 2B * 1s = 48000 B
    assert len(audio) == 48000


@pytest.mark.asyncio
async def test_asr_requires_key():
    # 不带 fixture：settings.deepseek_api_key 为空（conftest 不设 env）
    original = asr.settings.deepseek_api_key
    asr.settings.deepseek_api_key = ""
    try:
        with pytest.raises(asr.AsrError) as err:
            await asr.transcribe_wav(b"\x00\x00")
        assert err.value.code is ErrorCode.AUTH_FAILED
    finally:
        asr.settings.deepseek_api_key = original
