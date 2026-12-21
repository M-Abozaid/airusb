import struct, subprocess, sys
import numpy as np
tmp = sys.argv[1]
# Leave a partial 352-frame packet for the end-to-end RAOP test. ffmpeg's
# normal 4096-frame packets are larger than those sent over AirPlay 1.
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=44100",
                "-af", f"atrim=end_sample={21 * 4096 + 352}",
                "-ac", "2", "-c:a", "alac", "-sample_fmt", "s16p", f"{tmp}/t.m4a"], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f"{tmp}/t.m4a", "-f", "s16le", f"{tmp}/t_ref.pcm"], check=True)
d = open(f"{tmp}/t.m4a", "rb").read()
j = d.find(b"alac", d.find(b"alac") + 4)
c = d[j + 8:j + 8 + 24]  # frameLength .. sampleRate
fl, cv, bd, pb, mb, kb, ch, mr, mfb, abr, sr = struct.unpack(">IBBBBBBHIII", c)
fmtp = f"96 {fl} {cv} {bd} {pb} {mb} {kb} {ch} {mr} {mfb} {abr} {sr}"
k = d.find(b"stsz"); _, _, cnt = struct.unpack(">III", d[k + 4:k + 16]); sizes = struct.unpack(f">{cnt}I", d[k + 16:k + 16 + 4 * cnt])
k = d.find(b"stco"); off = struct.unpack(">I", d[k + 12:k + 16])[0]
with open(f"{tmp}/t_pk.bin", "wb") as f:
    for s in sizes:
        f.write(struct.pack("<I", s) + d[off:off + s]); off += s
print(fmtp)
open(f"{tmp}/t_fmtp.txt", "w").write(fmtp)
assert fl == 4096 and cnt == 22
with open(f"{tmp}/raop_packet.alac", "wb") as f:
    f.write(d[off - sizes[-1]:off])
with open(f"{tmp}/t_ref.pcm", "rb") as ref, open(f"{tmp}/raop_packet.pcm", "wb") as f:
    f.write(ref.read()[-352 * 4:])
