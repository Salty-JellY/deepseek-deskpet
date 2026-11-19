"""T4 验收：Opus 编解码参数、WAV 封装、DeepSeek 客户端（mock 传输）。"""
import json

import httpx
import pytest

from app import audio_ops, asr, tts
from app.config import AUDIO_DOWN_FRAME_MS, AUDIO_DOWN_RATE, AUDIO_UP_RATE
from app.protocol import ErrorCode

SINE = bytes(
    b"".join(
        int(9000 * ((i % 64) - 32) / 32).to_bytes(2, "little", signed=True)
        for i in range(AUDIO_UP_RATE)  # 1 秒 16k 的三角波近似
    )
)


def test_params_match_decision_a():
    assert AUDIO_UP_RATE == 16000
    assert AUDIO_DOWN_RATE == 24000
    assert AUDIO_DOWN_FRAME_MS == 20


def test_wav_roundtrip():
    wav = audio_ops.pcm_to_wav(SINE, AUDIO_UP_RATE)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    pcm, rate, channels = audio_ops.wav_to_pcm(wav)
    assert rate == AUDIO_UP_RATE
    assert channels == 1
    assert pcm == SINE


def test_opus_downlink_20ms_packets():
    """下行：24k PCM → 20ms 包，包数/码率落在 ADR-001 的目标区间。

    1 秒音频会得到 50 个包 + flush 补的 1 个尾帧（libopus lookahead），
    保留 flush 是为了不切掉尾音；多出的 ≤20ms 是静音，设备侧无感。
    """
    pcm = bytes(AUDIO_DOWN_RATE * 2)  # 1 秒 24k 静音（只关心长度与包结构）
    packets = audio_ops.encode_opus_packets(pcm, rate=AUDIO_DOWN_RATE)
    assert len(packets) in (50, 51), f"expected ~50 x 20ms packets, got {len(packets)}"
    avg = sum(len(p) for p in packets) / len(packets)
    kbps = sum(len(p) for p in packets) * 8 / 1000
    # 静音包会被 DTX 压得很小，只做上界约束
    assert avg <= 200, f"avg packet size {avg}"
    assert kbps <= 64, f"bitrate {kbps:.1f} kbps"


def test_opus_uplink_roundtrip_length():
    """上行：编 3 秒 16k → 解回 16k，长度误差 < 40ms（ADR-001 §6 待实测项）。"""
    pcm = SINE * 3
    packets = audio_ops.encode_opus_packets(
        pcm, rate=AUDIO_UP_RATE, frame_ms=20, bit_rate=24000
    )
    decoded = audio_ops.decode_opus_packets(packets, rate=AUDIO_UP_RATE)
    ms_in = len(pcm) // 2 / AUDIO_UP_RATE * 1000
    ms_out = len(decoded) // 2 / AUDIO_UP_RATE * 1000
    assert abs(ms_out - ms_in) < 40, f"in {ms_in} ms -> out {ms_out} ms"


def test_opus_frame_ms_guard():
    with pytest.raises(ValueError):
        audio_ops.encode_opus_packets(SINE, rate=AUDIO_DOWN_RATE, frame_ms=60)


# ---------------- DeepSeek 客户端（mock） ----------------


@pytest.fixture()
def fake_key(monkeypatch):
    """给客户端注入一个假 key（settings 是普通 dataclass，可直接改属性）。"""
    monkeypatch.setattr(asr.settings, "deepseek_api_key", "test-key")
    monkeypatch.setattr(tts.settings, "deepseek_api_key", "test-key")
    yield
    monkeypatch.setattr(asr.settings, "deepseek_api_key", "")
    monkeypatch.setattr(tts.settings, "deepseek_api_key", "")


def _patch_asr(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(asr.httpx, "AsyncClient", factory)


def _patch_tts(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(tts.httpx, "AsyncClient", factory)


@pytest.mark.asyncio
async def test_asr_extracts_text(fake_key, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v1/tools/asr")
        assert b"speech.wav" in request.content
        return httpx.Response(200, json={"text": "明天下午三点开会"})

    _patch_asr(monkeypatch, handler)
    text = await asr.transcribe_wav(audio_ops.pcm_to_wav(SINE, AUDIO_UP_RATE))
    assert text == "明天下午三点开会"


@pytest.mark.asyncio
async def test_asr_empty_raises(fake_key, monkeypatch):
    _patch_asr(monkeypatch, lambda request: httpx.Response(200, json={"text": ""}))
    with pytest.raises(asr.AsrError) as err:
        await asr.transcribe_wav(b"\x00\x00")
    assert err.value.code is ErrorCode.ASR_EMPTY


@pytest.mark.asyncio
async def test_asr_rate_limited(fake_key, monkeypatch):
    _patch_asr(monkeypatch, lambda request: httpx.Response(429, text="slow down"))
    with pytest.raises(asr.AsrError) as err:
        await asr.transcribe_wav(b"\x00\x00")
    assert err.value.code is ErrorCode.RATE_LIMITED


@pytest.mark.asyncio
async def test_tts_streams_pcm(fake_key, monkeypatch):
    payload = b"\x00\x01" * 2400  # 100ms 24k mono

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["format"] == "pcm"
        assert body["voice_id"] == "stella"
        return httpx.Response(200, content=payload, headers={"content-type": "audio/pcm"})

    _patch_tts(monkeypatch, handler)
    audio = await tts.synthesize_pcm("你好")
    assert audio == payload


@pytest.mark.asyncio
async def test_tts_json_rejected(fake_key, monkeypatch):
    _patch_tts(
        monkeypatch,
        lambda request: httpx.Response(
            200, json={"audio": "AAAA"}, headers={"content-type": "application/json"}
        ),
    )
    with pytest.raises(tts.TtsError):
        await tts.synthesize_pcm("你好")


@pytest.mark.asyncio
async def test_missing_key_errors(monkeypatch):
    monkeypatch.setattr(asr.settings, "deepseek_api_key", "")
    with pytest.raises(asr.AsrError) as err:
        await asr.transcribe_wav(b"\x00\x00")
    assert err.value.code is ErrorCode.AUTH_FAILED
