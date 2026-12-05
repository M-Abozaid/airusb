# How AirUSB works

AirUSB makes a USB device plugged into an ESP32-S3 appear on a PC as if it
were plugged into that PC. No custom driver on the PC side: Windows and Linux
use the printer's (or scanner's, or flash drive's) own normal driver.

## Built on

- **ESP-IDF USB Host library**: drives the ESP32-S3's built-in USB 1.1
  (full-speed, 12 Mbps) host controller.
- **ESPHome**: Wi-Fi, OTA updates, logging, mDNS and the status page, so the
  firmware only has to do the USB part.
- **USB/IP**: the protocol the Linux kernel has used since 2009 to share USB
  over a network. Because the board speaks plain USB/IP, existing clients work
  unchanged: `usbip` on Linux and
  [usbip-win2](https://github.com/vadimgrn/usbip-win2) on Windows.

The USB/IP server (`components/usbip`) started from
[tiehfood/esphome-usbip-printer](https://github.com/tiehfood/esphome-usbip-printer)
(GPL-3.0), an ESPHome USB/IP component for label printers over Ethernet.
We moved it to Wi-Fi, then rebuilt the data path for speed and scanning
(below). The code changes were written with Claude (Anthropic's AI).

## The path of one print job

```
PC: printer driver -> virtual USB controller (vhci) -> TCP :3240
   ~ Wi-Fi ~
ESP32-S3: TCP task -> queue -> USB OUT task -> USB host -> printer
          printer -> USB IN (async) -> response queue -> TCP -> PC
```

1. The PC asks for the device list (`OP_REQ_DEVLIST`) and imports the device
   (`OP_REQ_IMPORT`). From then on, the connection carries **URBs**: USB
   requests wrapped in a small header.
2. Control requests (descriptors, configuration) are passed straight to the
   real device.
3. Bulk data (print data out, scan data in) goes through separate FreeRTOS
   tasks, so one slow USB transfer never blocks the network side, and the
   other way around.

## Making it fast

The first working version printed at **120-130 KB/s** and paused often.
The same hardware now does **400-700 KB/s**, close to what full-speed USB
leaves after protocol overhead. The steps, roughly in order:

| Change | Why it helped |
|---|---|
| **One USB submit per whole URB** instead of 64-byte pieces | Doubled throughput (to about 260 KB/s). |
| **Task pipeline**: network and USB in separate tasks joined by a queue | No more pauses while one side waits for the other. |
| **Asynchronous bulk IN** with in-order replies | The scanner streams while the PC is still sending requests; seqnum ordering keeps replies correct. |
| **Pre-allocated DMA transfer pool** | USB buffers must be in DMA-capable internal RAM. Allocating them during a scan fragmented memory and crashed; a fixed pool doesn't. |
| **PSRAM for everything else** (Wi-Fi, lwIP buffers, large allocations) | Leaves the scarce internal RAM for USB. |
| **Wi-Fi/TCP tuning**: IRAM hot paths, `-O2`, AMPDU, 16 KB TCP window | A bigger window looked faster, but caused Wi-Fi drops and retransmits. 16 KB matched the Wi-Fi receive buffers. |
| **Batched sends + no per-packet logging** | Logging hundreds of lines a second blocked the main loop. |
| **Generous TCP keepalive** (30 s + 6 x 10 s) | The S3's Wi-Fi can go quiet for 10-15 s under heavy USB load; shorter keepalives killed healthy sessions mid-scan. |
| **Stale-session takeover** | If the PC drops the connection without closing it, a new attach from the same PC takes over at once instead of waiting about 90 s. |

## Staying alive

- **Stall recovery**: a printer that reports STALL (buffer full, paper out)
  gets a clear-halt and back-off instead of freezing the USB engine.
- **VBUS replug**: if a device wedges, the firmware can power-cycle the
  USB-A port (with a load switch on `vbus_gpio`).
- **Health log**: every 10 s the log shows free DMA memory, the transfer pool,
  Wi-Fi signal and task stacks, so problems can be seen before they crash.

## Limits

Full-speed USB only (12 Mbps, no low-speed mice or keyboards in this build),
one device and one PC at a time, 2.4 GHz Wi-Fi only.

## USB audio (isochronous transfers)

Audio devices use isochronous URBs: many small packets per URB, each with its own
16-byte descriptor (offset, length, actual length, status) after the data.
What the firmware does:

- **Alternate settings.** Audio endpoints only exist in alt setting 1, so a
  SET_INTERFACE from the PC releases the interface in the ESP-IDF host library
  and claims it again with the new alt.
- **FIFO split** (`usb_audio: true`). The stock split gives periodic OUT only
  128 bytes; a 48 kHz DAC sends up to 384-byte packets. The custom split is
  non-periodic TX 32 lines, periodic TX 96, RX 72 (200 lines total on the S3).
- **Replies.** RET_SUBMIT must echo `number_of_packets`, and `actual_length` must
  equal the sum of the packet lengths, or Linux drops the connection. IN data is
  sent packed, followed by the descriptors.
- **Jitter buffer.** For playback, the firmware confirms an URB early while less
  than 40 ms of audio is queued, so the PC keeps several URBs in flight. Larger
  values made PipeWire restart the stream, so 40 ms is fixed.
- **Unlink.** If the PC cancels an URB that's still playing, the firmware
  answers RET_UNLINK at once and never sends that URB's RET_SUBMIT afterwards.
- **Stopping.** It waits for in-flight transfers to finish instead of halting
  the pipe (halting a running iso pipe crashed the board).

