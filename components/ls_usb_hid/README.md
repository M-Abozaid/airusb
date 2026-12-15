# ls_usb_hid: bit-banged Low-Speed USB host

**Experimental.** A bit-banged **Low-Speed (1.5 Mbit/s) USB host** for the ESP32-S3, driven entirely from two GPIOs. It enumerates a Low-Speed device and does control transfers and interrupt-IN polling, with no USB PHY involved. Header-only, one file: [`ls_usb.h`](ls_usb.h).

Why it exists: the ESP32-S3's built-in USB controller is Full-Speed only and does not reliably handle Low-Speed devices directly (they need a hub with a transaction translator). This driver was written to talk to USB UPS units (Low-Speed HID) from the S3's own D+/D- pins. It is a standalone component: it is not part of the AirUSB firmware build and does not run alongside the `usbip` component (both want GPIO19/20).

## Wiring

| Signal | ESP32-S3 pin | Notes |
|---|---|---|
| D-  | GPIO19 | override with `-DLS_DM=<n>` (must be < 32) |
| D+  | GPIO20 | override with `-DLS_DP=<n>` (must be < 32) |
| VBUS | 5 V | power the device from a proper 5 V source, not from a GPIO |
| GND | GND | common ground |

GPIO19/20 are the S3's native USB pins, so a USB-A socket wired to them works. A Low-Speed device pulls **D- up** (1.5 kohm to 3.3 V) itself. The host side needs 15 kohm pull-downs on both lines per the USB spec; the driver enables the ESP32's internal pull-downs (about 45 kohm) instead (`ls_gpio_init_()`). That is what the code does; it is not a spec-compliant host termination. The code stops using the internal USB-Serial-JTAG pad (`ls_gpio_init_()` clears `USB_PAD_ENABLE`), so the USB serial console is gone once the driver starts. Use UART0 for logs.

## API (all functions are `static`; include the header from exactly one `.cpp`)

```
ls_gpio_init_();                                  // take over the pins
ls_enumerate(dev18, &dev_len, cfg255, &cfg_len);  // reset, descriptors, SET_ADDRESS(1), SET_CONFIGURATION
ls_control_in(setup8, buf, maxlen);               // control IN on addr 1 (e.g. HID report descriptor)
ls_control_out(setup8);                           // control OUT without data stage (SET_IDLE ...)
ls_interrupt_in(ep, buf, maxlen);                 // poll interrupt IN; returns 0 on NAK/timeout
```

Everything works on addr 0 / addr 1 only, one device, no hub.

## Example

[`examples/esphome-hid-poll`](../../examples/esphome-hid-poll) is an ESPHome external component (`ls_usb_hid`) that enumerates one HID device, reads its configuration descriptor to find the interrupt-IN endpoint, sends SET_IDLE, and logs every report as hex. Build with `esphome compile hid-poll.yaml`, flash, then open the UART0 log. For plain ESP-IDF, copy `ls_usb.h` into your project and port the loop in `ls_usb_hid.cpp` (no ESPHome API is used in the driver itself). An ESP-IDF example project is not provided.

## Limitations

- **Low-Speed only.** Full-Speed cannot be done by this approach.
- **Burns CPU, needs exact timing.** Bits are sent and sampled by cycle-counting loops (`esp_cpu_get_cycle_count`); timing is computed from the CPU frequency but was only tuned and tested at **240 MHz**. ESPHome defaults to a lower frequency, so set `cpu_frequency: 240MHz` (the example does).
- **Interrupts are disabled during packets** (`portDISABLE_INTERRUPTS`, a few ms at most per transaction). Wi-Fi and other interrupt-driven peripherals will be delayed. The example leaves Wi-Fi off.
- **Receive is by edge capture and offline decode, not a hardware peripheral.** Bit errors happen. The driver compensates with CRC16 checks and by retrying and compositing per-packet results; expect retries in the log.
- **Some devices do not enumerate.** A Low-Speed keyboard (1a2c:6004) returned only 0xFF noise in testing, and the hardware host was used for it instead.
- One device, no hub, no hot-plug handling in the driver (the example just retries), no remote wakeup, no OUT data stage (`ls_control_out` has no data phase), interrupt-IN only on EP0/EP1 token tables.
- Pins and ESP32-S3 only: `LS_GPIO_IN_REG` is hard-coded for the S3.
- The token tables are pre-computed constants; the generator script is not in this repo.

## Tested devices

Only what the code and development history record. Nothing here was re-tested after extraction beyond a clean compile.

| Device | Result |
|---|---|
| Generic HID UPS (VID 0x0001) | enumerated and read (HID report descriptor, GET_REPORT); battery status verified against a direct connection (project roadmap notes) |
| Logitech M105 mouse | enumerates; NAKs the first descriptor IN every time, handled by the re-poll loop (code comment) |
| 1a2c:6004 keyboard | **fails** (0xFF noise) |

## Status

Experimental. Worked for the devices above in development; not robust, not hardened, API may change. Interrupt-IN polling was added late; the example here is new and not yet tested on hardware.

## Notes on the source

Pure decoupling of `ls_usb.h`; the timing-critical code is byte-for-byte unchanged: header comment rewritten (it said "include only from usbip_component.cpp"), `LS_DM` / `LS_DP` wrapped in `#ifndef` so pins can be overridden, two comments reworded. The ESPHome component and example are new. The older `ups_logic` / `software_usb.h` / `sandbox.h` prototype is not included.

## Credit

Developed alongside AirUSB's USB-over-IP bridge. Also published standalone.

## License

GPL-3.0, same as AirUSB. See [LICENSE](../../LICENSE).
