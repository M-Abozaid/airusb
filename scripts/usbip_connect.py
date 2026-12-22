"""Discover AirUSB boards and import their USB devices on Linux. GPL-3.0."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import subprocess
import sys
import time


BUS_ID = "1-1"
USBIP = "_usbip._tcp"
AIRPLAY = "_raop._tcp"
USB_DEVICES = Path("/sys/bus/usb/devices")
VHCI = Path("/sys/module/vhci_hcd")


@dataclass
class Device:
    kind: str
    label: str
    local: bool = False

    @property
    def audio(self):
        return self.kind in ("AirPlay speaker", "USB audio")


def command(*args, timeout=5):
    # Keep usbip's interface descriptions predictable across Linux locales.
    return subprocess.run(args, capture_output=True, text=True, errors="replace",
                          env=dict(os.environ, LC_ALL="C"), timeout=timeout)


def address(text):
    ip = IPv4Address(text)
    if ip.is_unspecified or ip.is_multicast or ip.is_loopback or ip.is_reserved:
        raise ValueError("Expected a unicast LAN address")
    return str(ip)


def records(text, service):
    for line in text.splitlines():
        fields = line.split(";", 9)
        if len(fields) != 10 or fields[0] != "=" or fields[2] != "IPv4" or fields[4] != service:
            continue
        host, raw, port, txt = fields[6:]
        if service == USBIP and (port != "3240" or '"model=airusb"' not in txt.lower().split()):
            continue
        try:
            yield address(raw), host.lower().rstrip(".")
        except ValueError:
            continue


def browse(service):
    try:
        result = command("avahi-browse", "-rpt", service, timeout=6)
        if result.returncode:
            raise RuntimeError("Avahi discovery failed. Check that avahi-daemon is running.")
        text = result.stdout
    except subprocess.TimeoutExpired as exc:
        # Keep records that resolved even if another advertiser was slow.
        text = (exc.stdout or b"").decode(errors="replace")
    return set(records(text, service))


def discover():
    with ThreadPoolExecutor(max_workers=2) as pool:
        bridges = pool.submit(browse, USBIP)
        receivers = pool.submit(browse, AIRPLAY)
        services = bridges.result()
        speakers = services.intersection(receivers.result())
    # Multiple interfaces can announce the same board. An unrelated AirPlay
    # receiver or a generic USB/IP server must never be selected.
    audio_ips = {ip for ip, _ in speakers}
    return {ip: ip in audio_ips for ip, _ in services}


def classify(classes, label, local=False):
    kind = "USB audio" if "01" in classes else "Printer" if "07" in classes else "USB device"
    return Device(kind, label, local)


def local_device(node):
    path = USB_DEVICES / node
    try:
        ids = ":".join((path / attr).read_text().strip() for attr in ("idVendor", "idProduct"))
        classes = {p.read_text().strip() for p in path.glob("*/bInterfaceClass")}
    except OSError:
        return None
    try:
        product = (path / "product").read_text().strip()
    except OSError:
        product = ""
    return classify(classes, f"{ids} {product}".strip(), local=True)


def imports():
    # usbip port can show the local device but hide the remote address for
    # unprivileged readers. Keep those devices visible in the listing.
    if not VHCI.exists():
        return {}, []
    result = command("usbip", "port")
    known, other = {}, []
    for node, peer in re.findall(r"^\s*(\d+-[\d.]+)\s*->\s*(.*)$", result.stdout, re.M):
        remote = re.match(r"usbip://([0-9.]+):3240/" + re.escape(BUS_ID) + r"\s*$", peer)
        device = local_device(node)
        if remote:
            # A port record can precede the USB descriptors. Don't import
            # the device twice while Linux finishes enumerating it.
            known[remote[1]] = device or Device("Enumerating", node, local=True)
        elif device:
            other.append(device)
    return known, other


def match_local_peers(known, other, targets):
    # Some distributions hide the peer in "usbip port" without root. In
    # read-only mode, an established USB/IP connection lets us avoid asking
    # an already busy bridge for its device list. Never guess between ports.
    try:
        result = command("ss", "-H4nt", "state", "established", "dport", "=", ":3240")
    except (OSError, subprocess.TimeoutExpired):
        return
    peers = set(re.findall(r"\s([0-9.]+):3240\s*$", result.stdout, re.M)) - known.keys()
    if len(peers) == len(other) == 1 and peers.issubset(targets):
        known[peers.pop()] = other.pop()
    else:
        for ip in peers.intersection(targets):
            known[ip] = Device("USB/IP", "see local devices", local=True)


def exported(ip):
    try:
        result = command("usbip", "list", "-r", ip, timeout=4)
    except subprocess.TimeoutExpired:
        return Device("Unavailable", "USB/IP request timed out")
    if result.returncode:
        return Device("Unavailable", "USB/IP busy or offline")
    match = re.search(r"^\s*" + re.escape(BUS_ID) + r":\s*(.*)$", result.stdout, re.M)
    if not match:
        return Device("Empty", "No USB device exported")
    # A composite USB headset can list HID before its audio interfaces.
    classes = re.findall(r"^\s*:\s*\d+\s+-.*\(([0-9A-Fa-f]{2})/[0-9A-Fa-f]{2}/", result.stdout, re.M)
    return classify(classes, match[1].strip())


def inspect(ip, airplay, attached):
    if ip in attached:
        return attached[ip]
    # The firmware advertises RAOP only when a compatible USB speaker is
    # present. Listing or skipping it needs no USB/IP connection at all.
    if airplay:
        return Device("AirPlay speaker", "USB audio")
    return exported(ip)


def attach(ip):
    if not VHCI.exists():
        if command("modprobe", "vhci-hcd").returncode:
            raise RuntimeError("Could not load the Linux vhci-hcd module.")
        time.sleep(2)
    result = command("usbip", "attach", "-r", ip, "-b", BUS_ID, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "USB/IP attach failed")
    # Wait for the kernel to enumerate the device before reporting success.
    for _ in range(24):
        time.sleep(0.25)
        device = imports()[0].get(ip)
        if device and device.kind != "Enumerating":
            return device
    raise RuntimeError("Attachment was not confirmed. Check the Linux USB/IP port list.")


def options(argv):
    parser = argparse.ArgumentParser(prog="usbip-connect.sh", description=(
        "Discover AirUSB bridges over Bonjour. A normal connection imports USB audio and pauses AirPlay."))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="List devices without attaching or loading a driver")
    mode.add_argument("--keep-airplay", action="store_true", help="Skip USB audio devices")
    mode.add_argument("--audio-only", action="store_true", help="Import only USB audio devices")
    mode.add_argument("--include-airplay", action="store_true", help="Include speakers (the default)")
    parser.add_argument("--host", type=address, action="append", metavar="IPv4",
                        help="Use this AirUSB address instead of Bonjour. Repeat for more boards.")
    return parser.parse_args(argv)


def run(args):
    targets = {ip: False for ip in args.host} if args.host else discover()
    attached, other = imports()
    if args.list and other:
        match_local_peers(attached, other, targets)
        for device in other:
            print(f"Local USB/IP    {device.kind}  {device.label}")
    if args.list and not args.host:
        # Show local imports even if a board stops advertising while attached.
        for ip in attached:
            targets.setdefault(ip, False)
    if not targets:
        print("No AirUSB advertisements found. Use --host with the board's IPv4 address.", file=sys.stderr)
        return 1

    selected = failed = 0
    for ip in sorted(targets, key=IPv4Address):
        device = inspect(ip, targets[ip], attached)
        name = f"{ip}  {device.kind}  {device.label}"
        if device.kind in ("Empty", "Unavailable", "Enumerating"):
            print(name)
            if not args.list and device.kind != "Empty":
                failed += 1
            continue
        if device.local:
            print(f"{name}  (already attached)")
        elif args.list:
            print(name)
        if args.list:
            continue
        if (args.keep_airplay and device.audio) or (args.audio_only and not device.audio):
            if not device.local:
                print(f"{name}  (skipped)")
            continue
        selected += 1
        if device.local:
            continue
        if device.audio:
            print(f"{ip}  Importing USB audio pauses AirPlay until the PC detaches.")
        try:
            connected = attach(ip)
        except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
            print(f"{ip}  {exc}", file=sys.stderr)
            failed += 1
            continue
        print(f"{ip}  Attached {connected.kind}  {connected.label}")
    if not args.list and not selected and not failed:
        print("No matching devices available.", file=sys.stderr)
        return 1
    return int(failed > 0)


def main(argv=None):
    args = options(argv)
    if not args.list and os.geteuid() != 0:
        print("Linux USB/IP attachment requires root. Use --list for read-only discovery.", file=sys.stderr)
        return 1
    try:
        return run(args)
    except FileNotFoundError as exc:
        print(f"Missing {exc.filename}. Install Linux USB/IP tools and avahi-utils or avahi-tools.", file=sys.stderr)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
