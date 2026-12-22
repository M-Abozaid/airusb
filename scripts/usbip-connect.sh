#!/bin/sh
# Linux USB/IP connector for AirUSB. Use --list for read-only discovery.
set -eu
exec python3 -IB "$(dirname -- "$0")/usbip_connect.py" "$@"
