// Host harness: runs the real RaopServer (RTSP, RTP, AES, ALAC/L16, reorder, retransmit)
// against a Python RAOP sender (raop_sender.py). The "USB side" is a thread that drains
// the PcmRing like the iso callback does and dumps the PCM to a file.
#include <cstdio>
#include <cstdlib>
#include <thread>
#include <atomic>
#include "raop.h"

using namespace esphome::usbip::airplay;

static PcmRing ring;
static std::atomic<bool> stream_on{false}, stop_consumer{false};
static FILE *out;

static void consumer() {
  uint8_t buf[1764];  // 10 ms
  while (!stop_consumer) {
    usleep(10000);
    if (!stream_on) continue;
    ring.read_mix(buf, sizeof(buf));
    fwrite(buf, 1, sizeof(buf), out);
  }
}

int main(int argc, char **argv) {
  int seconds = argc > 1 ? atoi(argv[1]) : 8;
  out = fopen(argc > 2 ? argv[2] : "/tmp/raop_out.pcm", "wb");
  ring.init(262144);
  RaopHooks h{nullptr, [](void *) { printf("HOOK stream_start\n"); stream_on = true; return true; },
              [](void *) { printf("HOOK stream_stop\n"); stream_on = false; }, [](void *) { return true; }};
  uint8_t mac[6] = {0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
  RaopServer s;
  s.set_port(5099);
  if (!s.start("HostTest", mac, &ring, h)) return 1;
  std::thread c(consumer);
  printf("READY\n");
  fflush(stdout);
  sleep(seconds);
  s.stop();
  stop_consumer = true;
  c.join();
  fclose(out);
  return 0;
}
