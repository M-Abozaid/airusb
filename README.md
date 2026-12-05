# AirUSB

ESPHome firmware that turns an ESP32-S3 board into a Wi-Fi USB/IP server.
Plug one USB printer (or multifunction printer/scanner) into the board, and a
Windows or Linux PC on the same network attaches it as if it were plugged in
locally. The PC uses its normal printer and scanner drivers, so printing and
scanning both work.

The firmware speaks the standard USB/IP protocol on TCP port 3240, and
advertises itself over mDNS as `_usbip._tcp`.

## Hardware

- An ESP32-S3 dev board **with octal PSRAM**, for example ESP32-S3-DevKitC-1
  **N16R8** (16 MB flash, 8 MB PSRAM). An N8R8 works too: set
  `flash_size: 8MB` in `airusb.yaml`. Boards without PSRAM, or with quad
  PSRAM (R2), need their own config.
- Or an **ESP32-S3 Super Mini** (4 MB flash, 2 MB PSRAM): use
  `airusb-supermini.yaml` instead. Its single USB-C port is the USB host, so you
  flash it first, then plug the device in through a USB-C OTG adapter and
  power the board from its 5V pin.
- A USB-A female socket (breakout board or salvaged).
- A 5 V supply that can power the board and the device's USB bus (≥1 A
  recommended). Printers have their own mains supply and draw little from VBUS.
- Optional: a USB load switch (SY6280, TPS2051, AP2553…) between 5 V and the
  socket's VBUS. It adds current limiting and lets the firmware power-cycle a
  stuck device.

## Wiring

| USB-A socket | ESP32-S3                                                       |
|--------------|----------------------------------------------------------------|
| VBUS (pin 1) | 5 V, or the load switch output (switch EN → GPIO4)              |
| D− (pin 2)   | GPIO19                                                         |
| D+ (pin 3)   | GPIO20                                                         |
| GND (pin 4)  | GND                                                            |

Keep D+/D− short and twisted together. GPIO19/20 are the S3's native USB
pins, so the board's native "USB" connector can't be used for anything else
while this firmware runs. Use the "UART"/"COM" connector for flashing and
logs. On some DevKitC boards you can skip the socket and plug a USB-OTG
adapter into the native USB connector, but only if the board feeds 5 V to that
connector (on some boards this means bridging a solder jumper).

The VBUS-enable pin is set by the `vbus_gpio` substitution (default `4`). It
is optional: if VBUS is wired straight to 5 V, leave the default or point it
at any unused pin.

## Build and flash

You need [ESPHome](https://esphome.io) 2026.3 or newer (`pip install esphome`).

```sh
cp secrets.example.yaml secrets.yaml   # then edit: Wi-Fi name/password, OTA password
esphome run airusb.yaml                # first time: over USB, on the UART port
```

Later updates can go over Wi-Fi (`esphome run airusb.yaml` and choose the
network target). The first flash has to be over serial, because the
configuration uses QIO flash at 80 MHz, which needs a new bootloader.

When the board is online, it appears as `airusb-XXXXXX.local`, where XXXXXX is
the end of its MAC address. Open `http://airusb-XXXXXX.local/` for the
ESPHome status page (uptime, Wi-Fi signal, restart, USB port power).

## Use it from Windows (usbip-win2)

1. Install [usbip-win2](https://github.com/vadimgrn/usbip-win2) (signed
   installer from its Releases page). It includes a GUI and the `usbip` CLI.
2. List the devices on the board:
   `usbip list -r airusb-XXXXXX.local` (or use the board's IP address).
3. Attach the device (the bus ID is normally `1-1`):
   `usbip attach -r airusb-XXXXXX.local -b 1-1`
4. Windows detects the printer and installs its driver as if it were plugged in.
   Detach with `usbip detach -p <port>` (see `usbip port`).

## Use it from Linux

```sh
sudo modprobe vhci-hcd
usbip list -r airusb-XXXXXX.local
sudo usbip attach -r airusb-XXXXXX.local -b 1-1
# ... print / scan with CUPS and SANE as usual ...
sudo usbip port              # show the attached port
sudo usbip detach -p 0
```

The `usbip` tool is in `linux-tools` / `usbip` / `usbip-utils`, depending on
your distribution.

## USB audio (experimental)

USB DACs and USB headsets/speakers work too (isochronous transfers). Turn it on
in `airusb.yaml`:

```yaml
usbip:
  usb_audio: true
```

This gives the USB controller's periodic FIFO room for audio packets (up to
384 bytes, i.e. 48 kHz stereo 24-bit). It's off by default, so printers and
scanners keep the stock FIFO split.

- Tested: playback through a USB DAC from Linux (PipeWire), no PC-side
  changes needed. The firmware keeps about 40 ms of audio queued to ride out
  Wi-Fi hiccups.
- Not tested yet: microphones (audio in), Windows (usbip-win2).
- A Wi-Fi stall longer than about 40 ms can still cause a short dropout.
- Audio is sensitive to Wi-Fi quality: a good 2.4 GHz signal helps.

## Limitations

- **One device, one PC at a time.** There's a single USB port and no hub
  support. When a second PC tries to attach while the device is in use, it's
  refused. A new attach from the same PC, or after the old session has died,
  takes over the stale session.
- **No low-speed devices** (most mice, keyboards and UPSes). Full-speed USB
  devices only. Printers, scanners and flash drives are full-speed.
- **2.4 GHz Wi-Fi only** (an ESP32-S3 limitation). Expect up to about
  400 KB/s, depending on signal and congestion.
- USB/IP has no authentication or encryption. Use it only on a network you
  trust.

## How it works

See [HOW-IT-WORKS.md](HOW-IT-WORKS.md): the architecture, the speed work, and what it's built on.

## Don't want to build one?

AirUSB is also sold ready-made: a small case with phone-based Wi-Fi setup
(no reflashing to change networks), a one-click Windows app, Epson phone
printing and more. See [airusb.app](https://airusb.app).

## License

GPL-3.0. See [LICENSE](LICENSE).

Based on [tiehfood/esphome-usbip-printer](https://github.com/tiehfood/esphome-usbip-printer) (GPL-3.0). Thanks to its author for the starting point.
