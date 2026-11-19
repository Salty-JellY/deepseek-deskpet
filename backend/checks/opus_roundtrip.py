"""Opus raw-packet codec check for 大肥鱼桌宠, pinned to ADR-001 parameters.

ADR-001 decides: board stays 24k; **uplink** Opus 16k/mono/60ms VBR;
**downlink** Opus 24k/mono/60ms (TTS is native 24k PCM).

This script closes ADR-001 §6 item 1 ("PyAV 裸 Opus 包解码参数...待实测").

Three findings baked in (measured 2026-11-18, PyAV 19.0.2 / Python 3.12.9):
  * decoder needs an OpusHead extradata, otherwise libopus decodes as 48k/6ch;
  * decoded frames come out at 48k mono with pre-skip already dropped;
  * `bytes(frame.planes[0])` returns an over-allocated buffer -> 6x too long.
    Must use `frame.to_ndarray().tobytes()`.
"""
import importlib.metadata as md
import math
import struct
import sys

import av

UP_RATE, UP_FRAME_MS, UP_FRAMES = 16000, 60, 50      # 3 s of uplink audio
DOWN_RATE, DOWN_FRAME = 24000, 1440                  # 60 ms @ 24k


def pcm(rate, frame, idx, amp=9000):
    return b"".join(
        struct.pack("<h", int(amp * math.sin(2 * math.pi * 440 * (idx * frame + i) / rate)))
        for i in range(frame))


def opus_head(ch=1, preskip=312, rate=16000):
    """Minimal RFC 7845 OpusHead (mapping family 0)."""
    return (b"OpusHead" + bytes([1, ch]) + struct.pack("<H", preskip)
            + struct.pack("<I", rate) + struct.pack("<h", 0) + bytes([0]))


def decode_all(packets, out_rate):
    """Decode raw opus packets (known mono) and resample to out_rate."""
    dec = av.CodecContext.create("libopus", "r")
    dec.extradata = opus_head(ch=1, rate=out_rate)
    raw = bytearray()
    for p in packets:
        for fr in dec.decode(p):
            raw += fr.to_ndarray().tobytes()
    for fr in dec.decode(None):
        raw += fr.to_ndarray().tobytes()

    n48 = len(raw) // 2
    frame = av.AudioFrame(format="s16", layout="mono", samples=n48)
    frame.sample_rate = 48000
    frame.planes[0].update(bytes(raw))
    rs = av.AudioResampler(format="s16", layout="mono", rate=out_rate)
    out = bytearray()
    for fr in rs.resample(frame):
        out += fr.to_ndarray().tobytes()
    for fr in rs.resample(None):
        out += fr.to_ndarray().tobytes()
    return bytes(out), n48


def best_rms(src, out, max_lag_sec=0.12, rate=16000):
    ns, no = len(src) // 2, len(out) // 2
    max_lag = int(max_lag_sec * rate)
    best = (float("inf"), 0)
    for lag in range(-max_lag, max_lag + 1):
        s0, o0 = max(0, -lag), max(0, lag)
        n = min(ns - s0, no - o0)
        if n < 400:
            continue
        step = max(1, n // 1500)
        acc = cnt = 0
        for i in range(0, n, step):
            a = struct.unpack_from("<h", src, (s0 + i) * 2)[0]
            b = struct.unpack_from("<h", out, (o0 + i) * 2)[0]
            acc += (a - b) ** 2
            cnt += 1
        v = math.sqrt(acc / cnt)
        if v < best[0]:
            best = (v, lag)
    return best


def encode(frames, rate, frame_samples, bit_rate):
    enc = av.CodecContext.create("libopus", "w")
    enc.sample_rate, enc.format, enc.layout, enc.bit_rate = rate, "s16", "mono", bit_rate
    packets = []
    for i in range(frames):
        fr = av.AudioFrame(format="s16", layout="mono", samples=frame_samples)
        fr.sample_rate, fr.pts = rate, i * frame_samples
        fr.planes[0].update(pcm(rate, frame_samples, i))
        packets.extend(enc.encode(fr))
    packets.extend(enc.encode(None))
    return packets


def report(name, packets, rate, frame_samples, frames, out_rate):
    total = sum(p.size for p in packets)
    dur = frames * frame_samples / rate
    kbps = total * 8 / dur / 1000
    sizes = sorted(p.size for p in packets)
    print("  packets=%d  total=%d B  avg=%.1f B/pkt  %.1f kbps  min/max=%d/%d B"
          % (len(packets), total, total / len(packets), kbps, sizes[0], sizes[-1]))
    pcm_out, n48 = decode_all(packets, out_rate)
    ms_in = dur * 1000
    ms_out = len(pcm_out) // 2 / out_rate * 1000
    src = b"".join(pcm(rate, frame_samples, i) for i in range(frames))
    v, lag = best_rms(src, pcm_out, rate=rate)
    print("  48k samples=%d | in %.0f ms -> out %.0f ms (%.3fx) | rms=%.1f (amp 9000)"
          % (n48, ms_in, ms_out, ms_out / ms_in, v))
    ok_len = abs(ms_out - ms_in) < 40
    ok_rate = 16 <= kbps <= 60
    ok_fid = v < 2500
    print("  %s: length=%s bitrate=%s fidelity=%s"
          % (name, "OK" if ok_len else "BAD", "OK" if ok_rate else "BAD",
             "OK" if ok_fid else "BAD"))
    return ok_len and ok_rate and ok_fid


print("PyAV %s" % md.version("av"))
print("\n[上行] 16k / mono / 60ms / VBR(auto) @24kbps")
up = encode(UP_FRAMES, UP_RATE, UP_RATE * UP_FRAME_MS // 1000, 24000)
ok_up = report("uplink", up, UP_RATE, UP_RATE * UP_FRAME_MS // 1000, UP_FRAMES, 16000)

print("\n[下行] 24k / mono / 60ms / VBR(auto) @32kbps")
down = encode(50, DOWN_RATE, DOWN_FRAME, 32000)
ok_down = report("downlink", down, DOWN_RATE, DOWN_FRAME, 50, 24000)

print("\nRESULT:", "PASS" if (ok_up and ok_down) else "FAIL")
sys.exit(0 if (ok_up and ok_down) else 2)
