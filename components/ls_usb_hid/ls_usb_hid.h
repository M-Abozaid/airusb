#pragma once
#include "esphome/core/component.h"

namespace esphome {
namespace ls_usb_hid {

// Minimal demo: bit-bang-enumerate one Low-Speed HID device on GPIO19/20 and
// poll its first interrupt-IN endpoint, logging every non-empty report as hex.
class LsUsbHid : public Component {
 public:
  void setup() override;
  float get_setup_priority() const override { return setup_priority::LATE; }
  void set_poll_interval_ms(uint8_t ms) { this->poll_ms_ = ms; }

 protected:
  static void task_(void *arg);
  uint8_t poll_ms_{10};
};

}  // namespace ls_usb_hid
}  // namespace esphome
