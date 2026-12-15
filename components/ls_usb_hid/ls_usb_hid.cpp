#include "ls_usb_hid.h"
#include "esphome/core/log.h"
#include "ls_usb.h"  // header-only bit-bang driver; included in exactly this one TU

namespace esphome {
namespace ls_usb_hid {

static const char *const TAG = "ls_usb_hid";

void LsUsbHid::setup() {
  xTaskCreatePinnedToCore(&LsUsbHid::task_, "ls_usb_hid", 8192, this, 5, nullptr, 1);
}

void LsUsbHid::task_(void *arg) {
  auto *self = static_cast<LsUsbHid *>(arg);
  uint8_t dev[18] = {0}, cfg[256] = {0}, rpt[64];
  int dev_len = 0, cfg_len = 0;

  vTaskDelay(pdMS_TO_TICKS(2000));  // let boot/logging settle; device must already be plugged in
  for (;;) {
    ls_gpio_init_();
    if (!ls_enumerate(dev, &dev_len, cfg, &cfg_len) || dev_len < 18 || cfg_len < 9 || dev[0] != 0x12 || dev[1] != 0x01) {
      ESP_LOGW(TAG, "enumeration failed (dev %d B, cfg %d B); retrying in 3 s", dev_len, cfg_len);
      vTaskDelay(pdMS_TO_TICKS(3000));
      continue;
    }
    ESP_LOGI(TAG, "device VID=%04X PID=%04X", dev[8] | (dev[9] << 8), dev[10] | (dev[11] << 8));

    // Walk the configuration descriptor: remember the HID interface and its first interrupt-IN endpoint.
    int ep = -1, iface = 0;
    for (int off = 0; off + 2 <= cfg_len && cfg[off] >= 2; off += cfg[off]) {
      if (cfg[off + 1] == 0x04 && off + 9 <= cfg_len) {            // interface descriptor
        if (cfg[off + 5] == 0x03) iface = cfg[off + 2];            // class 3 = HID
      } else if (cfg[off + 1] == 0x05 && off + 7 <= cfg_len) {     // endpoint descriptor
        if ((cfg[off + 2] & 0x80) && (cfg[off + 3] & 0x03) == 0x03 && ep < 0) ep = cfg[off + 2] & 0x0F;
      }
    }
    if (ep < 0) {
      ESP_LOGW(TAG, "no interrupt-IN endpoint found in %d-byte config descriptor", cfg_len);
      vTaskDelay(pdMS_TO_TICKS(3000));
      continue;
    }
    ESP_LOGI(TAG, "HID interface %d, polling interrupt IN endpoint %d every %u ms", iface, ep, self->poll_ms_);

    // HID SET_IDLE(0): report only on change (best effort; many devices STALL/ignore it).
    uint8_t set_idle[8] = {0x21, 0x0A, 0x00, 0x00, (uint8_t) iface, 0x00, 0x00, 0x00};
    ls_control_out(set_idle);

    for (;;) {
      int n = ls_interrupt_in((uint8_t) ep, rpt, sizeof(rpt));
      if (n > 0) {
        char hex[3 * 64 + 1];
        int m = n > 64 ? 64 : n;
        for (int i = 0; i < m; i++) sprintf(hex + i * 3, "%02X ", rpt[i]);
        ESP_LOGI(TAG, "report (%d B): %s", n, hex);
      }
      vTaskDelay(pdMS_TO_TICKS(self->poll_ms_));
    }
  }
}

}  // namespace ls_usb_hid
}  // namespace esphome
