"""Opus 编解码 + WAV 封装（PyAV / libopus）。

参数按 ADR-001 与负责人 2026-11-18 决策 (a)：
  - 上行解码：设备发 16k/mono 裸 Opus 包（60ms/包）→ 解成 16k/mono PCM16
  - 下行编码：TTS 的 24k/mono PCM16 → 切成 20ms 帧编 Opus（hello 回 frame_duration=20）

三个必须遵守的 PyAV 细节（2026-11-18 实测，否则会得到 18 倍长度或静音）：
  1. 解码器必须给 OpusHead extradata；不给时 libopus 按 48k/6ch 解 → 3×6=18 倍。
  2. 解码输出恒为 48k，需显式用 AudioResampler 降到目标采样率。
  3. `bytes(frame.planes[0])` 是超额分配缓冲区（6 声道大小），
     必须用 `frame.to_ndarray().tobytes()`，否则又是 6 倍。
"""
from __future__ import annotations

import io
import struct
import wave

import av

from .config import AUDIO_DOWN_FRAME_MS, AUDIO_DOWN_RATE, AUDIO_UP_RATE

OPUS_DECODE_RATE = 48000  # libopus 解码固定输出率
PRESKIP_48K = 312         # 6.5ms @48k，RFC 7845 建议值


def opus_head(channels: int = 1, preskip: int = PRESKIP_48K, input_rate: int = AUDIO_UP_RATE) -> bytes:
    """最小 OpusHead（mapping family 0）。"""
    return (
        b"OpusHead"
        + bytes([1, channels])
        + struct.pack("<H", preskip)
        + struct.pack("<I", input_rate)
        + struct.pack("<h", 0)
        + bytes([0])
    )


def pcm_to_wav(pcm: bytes, rate: int, channels: int = 1, sample_width: int = 2) -> bytes:
    """PCM16 → WAV 容器（DeepSeek ASR 收 16bit PCM WAV）。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def wav_to_pcm(data: bytes) -> tuple[bytes, int, int]:
    """WAV → (pcm, rate, channels)。TTS 返回 wav 时用。"""
    with wave.open(io.BytesIO(data), "rb") as wf:
        return wf.readframes(wf.getnframes()), wf.getframerate(), wf.getnchannels()


def resample_pcm(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """PCM16 mono 任意采样率互转（单次重采样，避免逐帧抖动）。"""
    if src_rate == dst_rate or not pcm:
        return pcm
    samples = len(pcm) // 2
    frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
    frame.sample_rate = src_rate
    frame.planes[0].update(pcm)
    rs = av.AudioResampler(format="s16", layout="mono", rate=dst_rate)
    out = bytearray()
    for fr in rs.resample(frame):
        out += fr.to_ndarray().tobytes()
    for fr in rs.resample(None):
        out += fr.to_ndarray().tobytes()
    return bytes(out)


def _resample(pcm48: bytes, out_rate: int) -> bytes:
    """48k mono PCM16 → out_rate mono PCM16（解码后固定走这条）。"""
    return resample_pcm(pcm48, OPUS_DECODE_RATE, out_rate)


def decode_opus_packets(packets: list[bytes], rate: int = AUDIO_UP_RATE) -> bytes:
    """解码一串裸 Opus 包 → PCM16（mono, rate）。"""
    dec = av.CodecContext.create("libopus", "r")
    dec.extradata = opus_head(input_rate=rate)
    raw = bytearray()
    for payload in packets:
        if not payload:
            continue
        for frame in dec.decode(av.Packet(payload)):
            raw += frame.to_ndarray().tobytes()
    for frame in dec.decode(None):
        raw += frame.to_ndarray().tobytes()
    return _resample(bytes(raw), rate)


def encode_opus_packets(
    pcm: bytes, rate: int = AUDIO_DOWN_RATE, frame_ms: int = AUDIO_DOWN_FRAME_MS,
    bit_rate: int = 32000,
) -> list[bytes]:
    """PCM16（mono）→ 一串裸 Opus 包，每包 frame_ms 毫秒。

    注意：PyAV 的 libopus 只出 20ms 包；frame_ms 保持 20（决策 a）。
    末尾不足一帧时补静音凑整帧（ADC 采样不会正好整除）。
    """
    if frame_ms != 20:
        raise ValueError("PyAV libopus only emits 20 ms packets; keep frame_ms=20 (decision a)")
    frame_samples = rate * frame_ms // 1000
    frame_bytes = frame_samples * 2

    enc = av.CodecContext.create("libopus", "w")
    enc.sample_rate = rate
    enc.format = "s16"
    enc.layout = "mono"
    enc.bit_rate = bit_rate

    total = len(pcm)
    if total % frame_bytes:
        pcm = pcm + b"\x00" * (frame_bytes - total % frame_bytes)

    packets: list[bytes] = []
    for offset in range(0, len(pcm), frame_bytes):
        chunk = pcm[offset:offset + frame_bytes]
        frame = av.AudioFrame(format="s16", layout="mono", samples=frame_samples)
        frame.sample_rate = rate
        frame.pts = offset // 2
        frame.planes[0].update(chunk)
        for packet in enc.encode(frame):
            packets.append(bytes(packet))
    for packet in enc.encode(None):
        packets.append(bytes(packet))
    return packets
