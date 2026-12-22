"""Offline checks for the AirUSB Linux helper. No real commands or USB changes."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import usbip_connect as client

PRINTER, SPEAKER, EMPTY = "192.0.2.10", "192.0.2.11", "192.0.2.12"


def advert(ip, service=client.USBIP, model="AirUSB", host=None):
    host = host or "board-" + ip.split(".")[-1]
    port = 3240 if service == client.USBIP else 5000
    return f'=;eth0;IPv4;Studio;{service};local;{host}.local;{ip};{port};"model={model}"\n'


def reply(text="", code=0):
    return subprocess.CompletedProcess([], code, text, "")


class ConnectorTest(unittest.TestCase):
    def setUp(self):
        self.commands = []
        self.ports = ""
        self.peers = ""
        self.ads = {
            client.USBIP: advert(SPEAKER) + advert(PRINTER) + advert(EMPTY) + advert(PRINTER)
            + advert("192.0.2.13", model="Other"),
            client.AIRPLAY: advert(SPEAKER, client.AIRPLAY) + advert("192.0.2.14", client.AIRPLAY),
        }
        self.exports = {
            PRINTER: "  1-1: Example printer (0001:0002)\n : 0 - Printer (07/01/02)\n",
            SPEAKER: "  1-1: USB DAC (0003:0004)\n : 0 - HID (03/01/00)\n : 1 - Audio (01/02/00)\n",
            EMPTY: "Exportable USB devices\n",
        }
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.usb = Path(root.name)
        self.make_device("10-1", "07", "Office printer")
        self.make_device("10-2", "01", "Studio speaker")
        for obj, name, value in [
            (client, "command", self.fake_command),
            (client, "USB_DEVICES", self.usb),
            (client, "VHCI", self.usb),
            (client.time, "sleep", lambda seconds: None),
        ]:
            p = patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def make_device(self, node, kind, name):
        base = self.usb / node
        interface = base / (node + ":1.0")
        interface.mkdir(parents=True)
        (base / "product").write_text(name)
        (base / "idVendor").write_text("0001")
        (base / "idProduct").write_text("0002")
        (interface / "bInterfaceClass").write_text(kind)

    def fake_command(self, *cmd, **options):
        self.commands.append(cmd)
        if cmd[0] == "avahi-browse":
            return reply(self.ads[cmd[-1]])
        if cmd == ("usbip", "port"):
            return reply(self.ports)
        if cmd[0] == "ss":
            return reply(self.peers)
        if cmd[:3] == ("usbip", "list", "-r"):
            return reply(self.exports[cmd[3]])
        if cmd[:3] == ("usbip", "attach", "-r"):
            ip = cmd[3]
            self.assertIn(ip, (PRINTER, SPEAKER))
            self.assertEqual(cmd[4:], ("-b", "1-1"))
            node = "10-1" if ip == PRINTER else "10-2"
            self.ports += f"      {node} -> usbip://{ip}:3240/1-1\n"
            return reply()
        self.fail(f"Unexpected subprocess {cmd}")

    def invoke(self, *options, expected=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            rc = client.run(client.options(options))
        self.assertEqual(rc, expected, output.getvalue())
        return output.getvalue()

    def attachments(self):
        return [cmd[3] for cmd in self.commands if cmd[:2] == ("usbip", "attach")]

    def test_read_only_discovery(self):
        out = self.invoke("--list")
        self.assertIn("AirPlay speaker", out)
        self.assertIn("No USB device", out)
        self.assertEqual(out.count(PRINTER), 1)
        self.assertNotIn("192.0.2.13", out)
        self.assertNotIn("192.0.2.14", out)
        self.assertNotIn(("usbip", "list", "-r", SPEAKER), self.commands)
        self.assertFalse(self.attachments())

    def test_normal_connection_imports_audio_once(self):
        self.assertIn("Studio speaker", self.invoke())
        self.assertIn("already attached", self.invoke())
        self.assertEqual(self.attachments(), [PRINTER, SPEAKER])
        self.assertNotIn(("usbip", "list", "-r", SPEAKER), self.commands)

    def test_audio_only(self):
        self.invoke("--audio-only")
        self.assertEqual(self.attachments(), [SPEAKER])

    def test_keep_airplay(self):
        self.invoke("--keep-airplay")
        self.assertEqual(self.attachments(), [PRINTER])

    def test_composite_audio_without_raop(self):
        self.ads[client.AIRPLAY] = advert(SPEAKER, client.AIRPLAY, host="different")
        self.invoke("--keep-airplay")
        self.assertEqual(self.attachments(), [PRINTER])
        self.invoke("--audio-only")
        self.assertEqual(self.attachments(), [PRINTER, SPEAKER])

    def test_explicit_host_does_not_browse(self):
        self.invoke("--host", SPEAKER, "--audio-only")
        self.assertEqual(self.attachments(), [SPEAKER])
        self.assertFalse(any(c[0] == "avahi-browse" for c in self.commands))

    def test_private_port_record_on_linux(self):
        self.ports = " 10-2 -> unknown host, remote port and remote busid\n"
        self.peers = f"0 0 192.0.2.1:41000 {SPEAKER}:3240\n"
        self.ads[client.AIRPLAY] = ""
        self.assertIn(f"{SPEAKER}  USB audio  0001:0002 Studio speaker  (already attached)", self.invoke("--list"))
        self.assertNotIn(("usbip", "list", "-r", SPEAKER), self.commands)

    def test_ambiguous_port_records_do_not_swap_devices(self):
        self.ports = " 10-1 -> unknown host\n 10-2 -> unknown host\n"
        self.peers = f"0 0 192.0.2.1:5555 {SPEAKER}:3240\n0 0 192.0.2.1:5556 {PRINTER}:3240\n"
        out = self.invoke("--list")
        self.assertEqual(out.count("Local USB/IP"), 2)
        self.assertEqual(out.count("see local devices"), 2)
        self.assertNotIn(("usbip", "list", "-r", PRINTER), self.commands)

    def test_no_audio(self):
        self.ads[client.USBIP] = advert(PRINTER) + advert(EMPTY)
        self.invoke("--audio-only", expected=1)
        self.assertFalse(self.attachments())

    def test_missing_driver_in_list_mode(self):
        with patch.object(client, "VHCI", self.usb / "missing"):
            self.invoke("--list")
        self.assertNotIn(("modprobe", "vhci-hcd"), self.commands)

    def test_do_not_claim_an_unconfirmed_attachment(self):
        with patch.object(client, "local_device", return_value=None):
            out = self.invoke("--audio-only", expected=1)
            self.assertIn("not confirmed", out)
            self.invoke("--audio-only", expected=1)
        self.assertEqual(self.attachments(), [SPEAKER])

    def test_unavailable_device_does_not_block_other_boards(self):
        with patch.object(client, "exported", return_value=client.Device("Unavailable", "busy")):
            self.invoke(expected=1)
        self.assertEqual(self.attachments(), [SPEAKER])

    def test_nonroot_attach_changes_nothing(self):
        with patch.object(client.os, "geteuid", return_value=1000), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(client.main(["--audio-only"]), 1)
        self.assertFalse(self.commands)


if __name__ == "__main__":
    unittest.main()
