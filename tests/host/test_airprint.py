"""Run IPP/CUPS against the firmware's loopback printer and check the Epson stream."""
from http.client import HTTPConnection
from pathlib import Path
import shutil
import socket
from struct import pack, unpack_from
import subprocess
import sys
import tempfile


def attr(tag, name, value):
    name = name.encode("ascii")
    if isinstance(value, str):
        value = value.encode("ascii")
    if isinstance(value, int):
        value = pack(">I", value)
    return bytes([tag]) + pack(">H", len(name)) + name + pack(">H", len(value)) + value


def page(dpi=300, rgb=True):
    """White A4 with one band of solid colour, then a row of literal pixels."""
    width, height = (2480, 3508) if dpi == 300 else (2976, 4209)
    header = bytes([24 if rgb else 8, int(rgb), 1, 4]) + bytes(8)
    header += pack(">III", width, height, dpi) + bytes(8)
    pixel = bytes([13, 45, 210]) if rgb else bytes([91])
    # Skip 100 white lines, draw ten lines, and finish the band with literals.
    rows = bytearray([99, 128, 9, 127]) + pixel + bytes([128, 0, 129]) + pixel * 128 + bytes([128])
    left = height - 111
    while left:
        repeat = min(left, 256)
        rows += bytes([repeat - 1, 128])
        left -= repeat
    return header + rows


def document(*pages, count=None):
    if count is None:
        count = len(pages)
    return b"UNIRAST\0" + pack(">I", count) + b"".join(pages)


def check_output(data, expected):
    assert data.startswith(b"\0\0\0\x1b\x01@EJL 1284.4\n") and b"ESCPR" in data
    assert data.count(b"sttp") == data.count(b"endp") == len(expected)
    assert data.count(b"endj") == 1
    pages = data.split(b"sttp")[1:]
    for i, (printed, (dpi, rgb)) in enumerate(zip(pages, expected)):
        payload, end = printed.split(b"endp", 1)
        assert end[0] == int(i + 1 < len(expected))
        rows = payload.split(b"dsnd")[1:]
        assert len(rows) == (13 if dpi == 300 else 11)
        for row_number, row in enumerate(rows):
            x, y, encoding, size = unpack_from(">HHBH", row)
            assert x == 0 and y == (78 if dpi == 300 else 58) + row_number
            assert encoding == 1
            # Independently unpack Epson RLE and check every scaled pixel.
            line = bytearray()
            pos = 7
            while pos < 7 + size:
                code = row[pos]
                pos += 1
                if code < 128:
                    length = (code + 1) * 3
                    line += row[pos:pos+length]
                    pos += length
                else:
                    line += row[pos:pos+3] * (257 - code)
                    pos += 3
            assert pos == 7 + size
            pixels = 112 if dpi == 300 else 86
            colour = bytes([13, 45, 210]) if rgb else bytes([91, 91, 91])
            assert line == colour * pixels + b"\xff\xff\xff" * (2892 - pixels)


def exercise(port, spool):
    url = f"ipp://127.0.0.1:{port}/ipp/print"
    address = ("127.0.0.1", port)

    def http(method="POST", body=None, chunked=False, path="/ipp/print", status=200):
        conn = HTTPConnection(*address, timeout=5)
        if chunked:
            body = [body[i:i+37] for i in range(0, len(body), 37)]
        conn.request(method, path, body, {"Content-Type": "application/ipp"}, encode_chunked=chunked)
        response = conn.getresponse()
        assert response.status == status, response.status
        content = response.read()
        if method == "POST" and status == 200:
            assert response.getheader("Content-Type") == "application/ipp"
        conn.close()
        return content

    def ipp(op, attrs=b"", doc=b"", status=0, chunked=False):
        body = pack(">HHIB", 0x0200, op, 17, 1)
        body += attr(0x47, "attributes-charset", "utf-8")
        body += attr(0x48, "attributes-natural-language", "en")
        body += attr(0x45, "printer-uri", url) + attrs + b"\x03" + doc
        r = http(body=body, chunked=chunked)
        assert unpack_from(">HHI", r) == (0x0200, status, 17), (op, r[:8])
        assert r[-1] == 3
        return r

    # A client may leave speculative connections parked before sending a job.
    with socket.create_connection(address, timeout=5):
        def attributes(*names):
            return ipp(11, b"".join(attr(0x44, "" if i else "requested-attributes", name)
                                    for i, name in enumerate(names)))

        catalog = b"media-col-database"
        desc = b"printer-name"
        default = b"copies-default"
        for r in (attributes(), attributes("all")):
            assert catalog not in r and desc in r and default in r
        r = attributes("all", "media-col-database")
        assert b"EPSON L3210 Series" in r and b"media-col-database" in r and b"image/urf" in r
        r = attributes("none")
        assert catalog not in r and desc not in r and default not in r
        r = attributes("media-col-database")
        assert catalog in r and b"iso_a4_210x297mm" in r and desc not in r and default not in r
        r = attributes("printer-description")
        assert catalog not in r and desc in r and default not in r
        r = attributes("job-template")
        assert catalog not in r and desc not in r and default in r
        r = ipp(11, attr(0x44, "requested-attributes", "printer-state"), chunked=True)
        assert attr(0x23, "printer-state", 3) in r and b"media-col" not in r
        assert b"Ready" in http("GET")
    http("GET", path="/missing", status=404)
    ipp(4, attr(0x49, "document-format", "application/pdf"), status=0x040a)
    ipp(4, attr(0x21, "copies", 2), status=0x040b)
    ipp(4, attr(0x44, "sides", "two-sided-long-edge"), status=0x040b)
    ipp(4, attr(0x49, "document-format", "image/urf"))
    ipp(2, doc=b"Not URF", status=0x0411)
    assert not spool.exists()

    def job(n):
        return attr(0x21, "job-id", n)

    def state(n):
        return attr(0x23, "job-state", n)

    assert state(3) in ipp(5)
    ipp(5, status=0x0507)
    assert job(1) in ipp(10)
    ipp(8, job(1))
    assert state(7) in ipp(9, job(1))
    assert job(1) not in ipp(10)
    assert job(1) in ipp(10, attr(0x44, "which-jobs", "completed"))
    assert job(2) in ipp(5)
    ipp(6, job(1), status=0x0406)
    ipp(6, job(2) + attr(0x22, "last-document", b"\x00"), status=0x040b)
    sample = document(page(), page(360, False))
    ipp(6, job(2) + attr(0x22, "last-document", b"\x01"), sample, chunked=True)
    assert state(9) in ipp(9, job(2))
    check_output(spool.read_bytes(), [(300, True), (360, False)])
    ipp(2, doc=document(page(360), count=0))
    assert state(9) in ipp(9, attr(0x45, "job-uri", url + "/3"))
    check_output(spool.read_bytes(), [(360, True)])
    # An incomplete second page must never print even the valid first page.
    ipp(2, doc=sample[:-1])
    assert state(8) in ipp(9, job(4)) and spool.read_bytes() == b""
    ipp(2, doc=document(page()[:4] + bytes(28) + page()[32:]))
    assert state(8) in ipp(9, job(5)) and spool.read_bytes() == b""
    print("PASS: IPP jobs, active and idle sockets, grayscale, RGB, A4 scaling and multi-page ESC/P-R")

    if shutil.which("ipptool"):
        fixture = spool.with_suffix(".urf")
        fixture.write_bytes(document(page()))
        for test in ("get-printer-attributes", "validate-job"):
            subprocess.run(["ipptool", "-T", "5", "-t", "-d", "filetype=image/urf",
                            url, test + ".test"], check=True, timeout=15)
        for mode, test in (("-C", "print-job"), ("-L", "print-job-and-wait"), ("-C", "create-job")):
            spool.unlink()
            subprocess.run(["ipptool", mode, "-T", "5", "-t", "-d", "filetype=image/urf",
                            "-f", str(fixture), url, test + ".test"], check=True, timeout=15)
            check_output(spool.read_bytes(), [(300, True)])
    else:
        print("SKIP: optional CUPS ipptool checks")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "printer.out"
        proc = subprocess.Popen([sys.argv[1], str(output)], stdout=subprocess.PIPE, text=True)
        try:
            exercise(int(proc.stdout.readline()), output)
        finally:
            proc.terminate()
            proc.wait(timeout=5)
