// AirUSB, GPL-3.0. Run the production IPP and raster code against a file sink.
#include "airprint_http.h"
#include "airprint_raster.h"

#include <cassert>
#include <cstdio>
#include <cstring>
#include <utility>

using namespace esphome::usbip::airprint;

class FileSink : public Output {
 public:
  FileSink(Protocol &protocol, const char *path) : protocol_(protocol), path_(path) {}
  bool available(uint32_t generation) const override { return generation == 1; }
  bool start(RequestBody &body, uint32_t generation) override {
    if (!available(generation)) return false;
    auto data = std::move(body.data);
    FILE *fp = fopen(path_, "wb");
    assert(fp);
    const auto write = [](void *file, const uint8_t *buf, size_t n) {
      assert(n && n <= 4096);
      return fwrite(buf, 1, n, static_cast<FILE *>(file)) == n;
    };
    auto result = print_raster(data.get() + body.offset, body.size - body.offset, write, fp);
    fclose(fp);
    protocol_.complete(!result.error);
    return true;
  }

 private:
  Protocol &protocol_;
  const char *path_;
};

int main(int argc, char **argv) {
  assert(argc == 2);
  Port port;
  assert(port.claim(Port::Owner::PRINTER));
  assert(!port.claim(Port::Owner::USBIP));
  port.release(Port::Owner::USBIP);
  assert(!port.available());
  port.release(Port::Owner::PRINTER);
  assert(port.claim(Port::Owner::USBIP));
  assert(!port.claim(Port::Owner::PRINTER));
  port.release(Port::Owner::USBIP);
  assert(port.available());
  const uint8_t mac[6] = {2, 0, 0, 0, 0, 1};
  Printer p;
  assert(!identify("MFG:Other;MDL:X;CMD:ESCPR1;", "airusb", mac, p));
  assert(!identify("MFG:EPSON;MDL:X;CMD:ESCPR2;", "airusb", mac, p));
  assert(!identify("MFG:EPSON;MDL:X;CMD:ESCPR10;", "airusb", mac, p));
  assert(identify("MFG:EPSON;MDL:L3210 Series;CMD:ESCPL2,ESCPR1;", "airusb", mac, p));
  assert(!strcmp(p.description, "EPSON L3210 Series"));
  assert(strlen(p.uuid) == 45);
  p.generation = 1;
  Protocol protocol;
  FileSink sink(protocol, argv[1]);
  Listener listener;
  if (!listener.open(0)) return 1;
  printf("%u\n", listener.port());
  fflush(stdout);
  while (true) {
    int fd = listener.next();
    if (fd >= 0) serve_client(fd, protocol, p, sink);
  }
}
