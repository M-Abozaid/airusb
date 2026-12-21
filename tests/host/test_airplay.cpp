// Host-side unit tests for the pure parts of the AirPlay code (no ESP-IDF needed):
//   see tests/host/run.sh
#include <cassert>
#include <cstdio>
#include <vector>
#include "esp_heap_caps.h"
#include "pcm_ring.h"
#include "uac_parse.h"

using namespace esphome::usbip::airplay;
typedef std::vector<uint8_t> V;

static void add(V &v, std::initializer_list<uint8_t> b) { v.insert(v.end(), b); }

// Builds a config descriptor: audio control interface + streaming interface with alt 0 (idle) and alt 1.
static V make_cfg(uint8_t channels, uint8_t bytes, uint8_t bits, std::vector<uint32_t> rates, uint8_t ep_attr = 0x09,
                  uint16_t mps = 192, uint8_t as_protocol = 0, bool freq_ctl = true) {
  V c;
  add(c, {9, 2, 0, 0, 2, 1, 0, 0x80, 50});                      // config (length patched below)
  add(c, {9, 4, 0, 0, 0, 1, 1, 0, 0});                           // AudioControl
  add(c, {9, 4, 1, 0, 0, 1, 2, as_protocol, 0});                 // AudioStreaming alt 0
  add(c, {9, 4, 1, 1, 1, 1, 2, as_protocol, 0});                 // AudioStreaming alt 1
  add(c, {7, 0x24, 1, 1, 1, 1, 0});                              // AS_GENERAL (PCM)
  V ft = {(uint8_t)(8 + 3 * rates.size()), 0x24, 2, 1, channels, bytes, bits, (uint8_t) rates.size()};
  for (uint32_t r : rates) { ft.push_back(r & 0xFF); ft.push_back((r >> 8) & 0xFF); ft.push_back(r >> 16); }
  c.insert(c.end(), ft.begin(), ft.end());
  add(c, {9, 5, 0x01, ep_attr, (uint8_t)(mps & 0xFF), (uint8_t)(mps >> 8), 1, 0, 0});  // iso OUT
  add(c, {7, 0x25, 1, (uint8_t)(freq_ctl ? 1 : 0), 0, 0, 0});                          // CS endpoint
  c[2] = c.size() & 0xFF; c[3] = c.size() >> 8;
  return c;
}

static bool parse(const V &c, UacStream *s, char *why) { return uac_parse_config(c.data(), c.size(), s, why, 80); }

int main() {
  char why[80];
  UacStream s;
  // typical USB DAC: 44.1 + 48 kHz stereo 16-bit
  assert(parse(make_cfg(2, 2, 16, {44100, 48000}), &s, why));
  assert(s.iface == 1 && s.alt == 1 && s.ep == 0x01 && s.mps == 192 && s.freq_ctl && s.rate == 44100);
  assert(parse(make_cfg(2, 2, 16, {48000, 44100}), &s, why) && s.rate == 44100);
  // AB13X: 48 kHz playback with max packet 384, fixed 1 ms interval.
  assert(parse(make_cfg(2, 2, 16, {48000}, 0x09, 384), &s, why) && s.rate == 48000);
  assert(parse(make_cfg(2, 2, 16, {48000}, 0x09, 192, 0, false), &s, why) && !s.freq_ctl);
  assert(!parse(make_cfg(2, 2, 16, {48000}, 0x09, 191), &s, why));
  assert(!parse(make_cfg(2, 2, 16, {32000}), &s, why));
  // A continuous USB Audio 1 range stores its bounds in the first two rate fields.
  for (uint32_t low : {32000u, 48000u, 88200u}) {
    V range = make_cfg(2, 2, 16, {low, 96000});
    range[43 + 7] = 0;  // bSamFreqType = 0
    if (low == 88200) {
      assert(!parse(range, &s, why));
    } else {
      assert(parse(range, &s, why) && s.rate == (low == 32000 ? 44100 : 48000));
    }
  }
  V unsupported = make_cfg(2, 2, 16, {48000});
  unsupported[36 + 5] = 3;  // IEEE float instead of signed PCM
  assert(!parse(unsupported, &s, why));
  unsupported[36 + 5] = 1;
  unsupported[54 + 6] = 2;  // OUT interval longer than 1 ms
  assert(!parse(unsupported, &s, why));
  // A later native alternate setting should win over an earlier resampled one.
  V dual = make_cfg(2, 2, 16, {48000});
  V native = make_cfg(2, 2, 16, {44100});
  native[30] = 2;   // second playback alternate
  dual.insert(dual.end(), native.begin() + 27, native.end());
  dual[2] = dual.size() & 0xff; dual[3] = dual.size() >> 8;
  assert(parse(dual, &s, why) && s.alt == 2 && s.rate == 44100);
  // mono only
  assert(!parse(make_cfg(1, 2, 16, {44100}), &s, why));
  printf("mono        -> %s\n", why);
  // 24-bit only
  assert(!parse(make_cfg(2, 3, 24, {44100}), &s, why));
  printf("24-bit      -> %s\n", why);
  // packet too small for 45 frames x 4 bytes
  assert(!parse(make_cfg(2, 2, 16, {44100}, 0x09, 100), &s, why));
  // UAC2 (protocol 0x20) is not supported
  assert(!parse(make_cfg(2, 2, 16, {44100}, 0x09, 192, 0x20), &s, why));
  printf("uac2        -> %s\n", why);
  // fixed-rate device: no sampling-frequency control
  assert(parse(make_cfg(2, 2, 16, {44100}, 0x09, 192, 0, false), &s, why) && !s.freq_ctl);
  // not audio at all (a printer)
  V pr; add(pr, {9, 2, 25, 0, 1, 1, 0, 0x80, 50}); add(pr, {9, 4, 0, 0, 2, 7, 1, 2, 0});
  add(pr, {7, 5, 0x01, 2, 64, 0, 0}); add(pr, {7, 5, 0x81, 2, 64, 0, 0});
  assert(!parse(pr, &s, why));
  printf("printer     -> %s\n", why);
  // truncated / garbage must not crash
  V g = make_cfg(2, 2, 16, {44100});
  for (size_t n = 0; n < g.size(); n++) uac_parse_config(g.data(), n, &s, why, 80);

  // PcmRing: wrap-around, volume, underrun, flush
  PcmRing r;
  assert(r.init(1024));
  uint8_t in[400], out[400];
  for (int i = 0; i < 400; i++) in[i] = i;
  assert(r.write(in, 400) == 400 && r.write(in, 400) == 400 && r.write(in, 400) == 224);  // 1024 total, rest refused
  r.set_playing(true);
  r.read_mix(out, 400); assert(!memcmp(out, in, 400));
  assert(r.write(in, 400) == 400);  // wraps
  r.read_mix(out, 400); assert(!memcmp(out, in, 400));  // second chunk of the first burst starts at byte 400 % 256
  r.set_gain_q15(16384);  // -6 dB
  int16_t *o = (int16_t *) out; int16_t src[2] = {1000, -1000};
  PcmRing r2; r2.init(64); r2.set_gain_q15(16384); r2.write((uint8_t *) src, 4); r2.set_playing(true);
  r2.read_mix(out, 4); assert(o[0] == 500 && o[1] == -500);
  r2.read_mix(out, 4); assert(o[0] == 0 && r2.underruns() == 1 && !r2.playing());  // ran dry: silence, stop, count
  r2.write((uint8_t *) src, 4); r2.flush(); r2.set_playing(true); r2.read_mix(out, 4);
  assert(o[0] == 0);  // flushed data is discarded
  r.deinit();
  r2.deinit();

  // 441 frames in, 480 out, exact positions across two 10 ms USB transfers.
  PcmRing rate;
  assert(rate.init(4096));
  int16_t ramp[882 * 2], block[480 * 2 + 1];
  for (int i = 0; i < 882; ++i) {
    ramp[i * 2] = i * 32;
    ramp[i * 2 + 1] = -i * 32;
  }
  block[960] = 1234;
  assert(rate.write((uint8_t *) ramp, sizeof(ramp)) == sizeof(ramp));
  rate.set_playing(true);
  for (int k = 0; k < 2; ++k) {
    rate.read_48k_10ms((uint8_t *) block);
    for (int j = 0; j < 480; ++j) {
      int x = (k * 480 + j) * 147 - 160;
      int expected = x <= 0 ? 0 : (x * 32 + 80) / 160;
      assert(block[2*j] == expected && block[2*j + 1] == -expected);
    }
    assert(block[960] == 1234 && rate.fill() == size_t(1 - k) * 441 * 4);
  }
  rate.flush();
  for (int i = 0; i < 441; ++i) {
    ramp[2*i] = 32767;
    ramp[2*i + 1] = -32768;
  }
  assert(rate.write((uint8_t *) ramp, 441 * 4) == 441 * 4);
  rate.set_playing(true);
  rate.read_48k_10ms((uint8_t *) block);
  for (int j = 0; j < 480; ++j) assert(block[2*j] == 32767 && block[2*j+1] == -32768);
  rate.read_48k_10ms((uint8_t *) block);
  for (int j = 0; j < 960; ++j) assert(block[j] == 0);
  assert(block[960] == 1234 && rate.underruns() == 1);
  // No sample from the old play position may survive a mute or rebuffer.
  rate.set_gain_q15(0);
  assert(rate.write((uint8_t *) ramp, 441 * 4) == 441 * 4);
  rate.set_playing(true);
  rate.read_48k_10ms((uint8_t *) block);
  for (int j = 0; j < 960; ++j) assert(block[j] == 0);
  assert(block[960] == 1234 && rate.underruns() == 1);
  rate.deinit();
  printf("ALL OK\n");
  return 0;
}
