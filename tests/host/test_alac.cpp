// Decodes ALAC packets (extracted from an ffmpeg-made .m4a by test_alac.py) with the firmware's
// wrapper + Apple's decoder and writes raw 16-bit stereo PCM.   usage: test_alac "<fmtp>" packets.bin out.pcm
#include <cstdio>
#include <vector>
#include "alac_wrap.h"
using namespace esphome::usbip::airplay;
int main(int argc, char **argv) {
  void *d = alac_create(argv[1]);
  if (!d) { printf("alac_create failed\n"); return 1; }
  int fpp = alac_frames_per_packet(d);
  FILE *in = fopen(argv[2], "rb"), *out = fopen(argv[3], "wb");
  std::vector<int16_t> pcm(fpp * 2);
  uint32_t len;
  int n = 0;
  while (fread(&len, 4, 1, in) == 1) {
    std::vector<uint8_t> p(len);
    fread(p.data(), 1, len, in);
    int f = alac_decode(d, p.data(), len, pcm.data(), fpp);
    if (f < 0) { printf("decode error %d at packet %d\n", f, n); return 1; }
    fwrite(pcm.data(), 4, f, out);
    n++;
  }
  printf("decoded %d packets\n", n);
  alac_destroy(d);
  return 0;
}
