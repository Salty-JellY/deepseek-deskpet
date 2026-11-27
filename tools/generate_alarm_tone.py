"""Offline 3-second 24k/mono/20ms alarm packet pack; no TTS/API request."""
import array
import math
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
os.environ["DESKPET_DEEPSEEK_KEY"] = ""
sys.path.insert(0, str(ROOT / "backend"))
from app.audio_ops import encode_opus_packets, opus_head
import av

rate = 24000
samples = array.array("h")
for i in range(rate * 3):
    t = i / rate
    pulse = t % 0.5
    envelope = max(0, min(pulse / .005, (.22 - pulse) / .020, 1))
    wave = math.sin(2 * math.pi * 880 * t) + .25 * math.sin(2 * math.pi * 1320 * t)
    samples.append(round(4800 * envelope * wave))
if sys.byteorder != "little":
    samples.byteswap()
packets = encode_opus_packets(samples.tobytes(), bit_rate=24000)[:150]
assert len(packets) == 150 and all(0 < len(p) <= 256 for p in packets)
blob = b"ALR1" + struct.pack("<HHH", rate, 20, 150)
blob += b"".join(struct.pack("<H", len(p)) + p for p in packets)
assert len(blob) <= 16384
decoder = av.CodecContext.create("libopus", "r")
decoder.extradata = opus_head(input_rate=rate, preskip=0)
decoded_seconds = sum(frame.samples / frame.sample_rate for packet in packets for frame in decoder.decode(av.Packet(packet)))
assert abs(decoded_seconds - 3.0) < 0.00001
output = ROOT / "firmware/main/assets/extra/alarm_tone.bin"
output.write_bytes(blob)
print(f"{output.name}: {len(blob)} bytes; 150 packets; raw decode {decoded_seconds:.3f} seconds")
