"""Measure the real per-packet duration PyAV's libopus emits for 60ms input frames."""
import math
import struct

import av

for rate, ms in ((16000, 60), (24000, 60)):
    n = rate * ms // 1000
    enc = av.CodecContext.create("libopus", "w")
    enc.sample_rate, enc.format, enc.layout, enc.bit_rate = rate, "s16", "mono", 24000
    print("== feed %d samples (%.0f ms) @%d ==" % (n, ms, rate))
    for i in range(3):
        fr = av.AudioFrame(format="s16", layout="mono", samples=n)
        fr.sample_rate, fr.pts = rate, i * n
        fr.planes[0].update(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 440 * (i * n + k) / rate))) for k in range(n)))
        got = enc.encode(fr)
        print("  frame %d -> %d packet(s), sizes=%s, durations=%s"
              % (i, len(got), [p.size for p in got], [p.duration for p in got]))

    dec = av.CodecContext.create("libopus", "r")
    dec.extradata = (b"OpusHead" + bytes([1, 1]) + struct.pack("<H", 312)
                     + struct.pack("<I", rate) + struct.pack("<h", 0) + bytes([0]))
    fr = av.AudioFrame(format="s16", layout="mono", samples=n)
    fr.sample_rate, fr.pts = rate, 0
    fr.planes[0].update(b"\x00" * (n * 2))
    pkt = enc.encode(fr)[0]
    out = dec.decode(pkt)
    for f in out:
        print("  decode 1 pkt -> samples=%d @%d = %.1f ms"
              % (f.samples, f.sample_rate, f.samples / f.sample_rate * 1000))
    print()
