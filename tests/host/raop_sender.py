#!/usr/bin/env python3
"""Minimal RAOP (AirPlay 1) sender used to test the receiver on the host or on a real board.

  raop_sender.py HOST [--public-key FILE] [--enc rsa|none] [--drop N] [--reorder] [--seconds S] [--out ref.pcm]

Sends a 440 Hz stereo sine as L16 (PipeWire-style) over UDP, optionally AES-encrypted
with an RSA-OAEP wrapped key (iPhone/Mac style), drops every Nth packet (the receiver must
ask for a retransmit on the control port and we answer), and writes the reference PCM.
"""
import argparse, base64, math, os, random, re, socket, struct, time
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ap = argparse.ArgumentParser()
ap.add_argument("host")
ap.add_argument("--port", type=int, default=5000)  # the harness uses 5099
ap.add_argument("--enc", choices=["rsa", "none"], default="none")
ap.add_argument("--drop", type=int, default=0)
ap.add_argument("--reorder", action="store_true")
ap.add_argument("--seconds", type=float, default=4)
signal = ap.add_mutually_exclusive_group()
signal.add_argument("--alac-fixture", type=Path, help="Test directory containing a 352-frame ffmpeg ALAC packet")
signal.add_argument("--chime", action="store_true", help="Play three quiet rising notes, then silence for receiver checks")
signal.add_argument("--silence", action="store_true", help="Exercise USB playback without audible tones")
ap.add_argument("--gap-ms", type=int, default=0, help="Delay delivery once after two seconds, then catch up at 2x")
ap.add_argument("--out", default="/tmp/raop_ref.pcm")
ap.add_argument("--public-key", help="Public PEM for an RSA receiver")
ap.add_argument("--tail-ms", type=int, default=0, help="Append silence to drain the playout buffer")
a = ap.parse_args()
if a.enc == "rsa" and not a.public_key:
    ap.error("RSA mode needs --public-key")
if a.gap_ms < 0 or a.gap_ms > 1500 or (a.gap_ms and a.seconds <= 2 + 2 * a.gap_ms / 1000):
    ap.error("use a gap between 0 and 1500 ms and enough time for delivery to catch up")

FRAMES = 352
cseq = 0
s = socket.create_connection((a.host, a.port))
s.settimeout(5)


def rtsp(method, headers=None, body=b"", uri="rtsp://x/1"):
    global cseq
    cseq += 1
    h = {"CSeq": str(cseq), "User-Agent": "raop_sender.py"}
    h.update(headers or {})
    if body:
        h["Content-Length"] = str(len(body))
    req = f"{method} {uri} RTSP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
    s.sendall(req.encode() + body)
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = s.recv(4096)
        if not d:
            raise SystemExit(f"{method}: connection closed")
        buf += d
    head, _, rest = buf.partition(b"\r\n\r\n")
    m = re.search(rb"Content-Length: *(\d+)", head, re.I)
    n = int(m.group(1)) if m else 0
    while len(rest) < n:
        rest += s.recv(4096)
    lines = head.decode().split("\r\n")
    print(f"<- {method}: {lines[0]}")
    hd = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
    return lines[0], hd, rest


if a.public_key:
    with open(a.public_key, "rb") as pem:
        pub = serialization.load_pem_public_key(pem.read())

    challenge = base64.b64encode(os.urandom(16)).decode().rstrip("=")
    st, h, _ = rtsp("OPTIONS", {"Apple-Challenge": challenge})
    assert "200" in st and "apple-response" in h, "no Apple-Response"
    # verify the signature: raw RSA "public decrypt" must yield challenge|ip|mac|pad
    sig = base64.b64decode(h["apple-response"] + "=" * (-len(h["apple-response"]) % 4))
    n = pub.public_numbers()
    m = pow(int.from_bytes(sig, "big"), n.e, n.n).to_bytes(256, "big")
    assert m[:2] == b"\x00\x01", "bad PKCS#1 type 1 padding"
    payload = m[m.index(b"\x00", 2) + 1:]
    assert payload[:16] == base64.b64decode(challenge + "=="), "Apple-Response does not contain our challenge"
    print("   Receiver signature verified")
else:
    st, h, _ = rtsp("OPTIONS")
    assert "200" in st and "apple-response" not in h

aeskey = os.urandom(16)
aesiv = os.urandom(16)
sdp = ["v=0", "o=iTunes 1 0 IN IP4 127.0.0.1", "s=iTunes", "c=IN IP4 127.0.0.1", "t=0 0", "m=audio 0 RTP/AVP 96"]
if a.alac_fixture:
    packet = (a.alac_fixture / "raop_packet.alac").read_bytes()
    decoded = (a.alac_fixture / "raop_packet.pcm").read_bytes()
    fmtp = (a.alac_fixture / "t_fmtp.txt").read_text().split()
    assert len(decoded) == FRAMES * 4
    fmtp[1] = str(FRAMES)
    sdp += ["a=rtpmap:96 AppleLossless", "a=fmtp:" + " ".join(fmtp)]
else:
    sdp.append("a=rtpmap:96 L16/44100/2")
if a.enc == "rsa":
    wrapped = pub.encrypt(aeskey, padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None))
    sdp += ["a=rsaaeskey:" + base64.b64encode(wrapped).decode().rstrip("="), "a=aesiv:" + base64.b64encode(aesiv).decode().rstrip("=")]
rtsp("ANNOUNCE", {"Content-Type": "application/sdp"}, ("\r\n".join(sdp) + "\r\n").encode())

audio = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
ctrl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
tim = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
for x in (audio, ctrl, tim):
    x.bind((s.getsockname()[0], 0))
st, h, _ = rtsp("SETUP", {"Transport": f"RTP/AVP/UDP;unicast;interleaved=0-1;mode=record;control_port={ctrl.getsockname()[1]};timing_port={tim.getsockname()[1]}"})
tr = h["transport"]
sp = int(re.search(r"server_port=(\d+)", tr).group(1))
cp = int(re.search(r"control_port=(\d+)", tr).group(1))
print("   server ports", sp, cp)
seq0, ts0 = random.randrange(0, 60000), random.randrange(0, 2**31)
rtsp("RECORD", {"Range": "npt=0-", "RTP-Info": f"seq={seq0};rtptime={ts0}"})
rtsp("SET_PARAMETER", {"Content-Type": "text/parameters"}, b"volume: 0.000000\r\n")

ref = open(a.out, "wb")
sent = {}
npk = int(a.seconds * 44100 / FRAMES)
resent = 0
ctrl.setblocking(False)


def chime_sample(frame):
    # Low level even when a DAC ignores AirPlay volume. Fade each edge to avoid clicks.
    t = frame / 44100.0 - 0.5
    if not 0 <= t < 2.4:
        return 0
    note = min(2, int(t / 0.8))
    dt = t - note * 0.8
    envelope = max(0.0, min(1.0, dt / 0.025, (0.58 - dt) / 0.1))
    return int(1300 * envelope * math.sin(2 * math.pi * (440, 554.37, 659.25)[note] * dt))


def mk(i):
    if a.alac_fixture:
        pcm = packet
    elif a.silence or i >= npk:
        pcm = bytes(FRAMES * 4)
    elif a.chime:
        samples = (chime_sample(i * FRAMES + f) for f in range(FRAMES))
        pcm = b"".join(struct.pack(">hh", v, v) for v in samples)
    else:
        pcm = b"".join(struct.pack(">hh", int(12000 * math.sin(2 * math.pi * 440 * (i * FRAMES + f) / 44100)),
                                   int(12000 * math.sin(2 * math.pi * 660 * (i * FRAMES + f) / 44100))) for f in range(FRAMES))
    if i < npk:
        ref.write(decoded if a.alac_fixture else b"".join(struct.pack("<hh", *v) for v in struct.iter_unpack(">hh", pcm)))
    enc = pcm
    if a.enc == "rsa":
        n16 = len(pcm) & ~15
        c = Cipher(algorithms.AES(aeskey), modes.CBC(aesiv)).encryptor()
        enc = c.update(pcm[:n16]) + c.finalize() + pcm[n16:]
    seq = (seq0 + i) & 0xFFFF
    hdr = struct.pack(">BBHII", 0x80, 0xE0 if i == 0 else 0x60, seq, (ts0 + i * FRAMES) & 0xFFFFFFFF, 0x1234)
    return seq, hdr + enc


t0 = time.monotonic()
held = None
packets = npk + math.ceil(a.tail_ms * 44.1 / FRAMES)
for i in range(packets):
    seq, pkt = mk(i)
    sent[seq] = pkt
    drop = a.drop and i % a.drop == a.drop - 1
    if not drop:
        if a.reorder and i % 7 == 3:
            held = pkt
        else:
            audio.sendto(pkt, (a.host, sp))
            if held:
                audio.sendto(held, (a.host, sp)); held = None
    # answer retransmit requests
    try:
        while True:
            d, _ = ctrl.recvfrom(2048)
            if len(d) >= 8 and d[1] == 0xD5:
                first, cnt = struct.unpack(">HH", d[4:8])
                for k in range(cnt):
                    sq = (first + k) & 0xFFFF
                    if sq in sent:
                        audio.sendto(b"\x80\xd6" + struct.pack(">H", 1) + sent[sq], (a.host, cp))
                        resent += 1
    except BlockingIOError:
        pass
    # real time pacing
    elapsed = (i + 1) * FRAMES / 44100
    delay = max(0.0, a.gap_ms / 1000 - (elapsed - 2) / 2) if elapsed >= 2 else 0.0
    time.sleep(max(0.0, t0 + elapsed + delay - time.monotonic()))
print(f"sent {packets} packets, answered {resent} retransmit requests")
if a.drop:
    assert resent > 0, "no lost packets recovered"
rtsp("TEARDOWN")
s.close()
ref.close()
