#!/bin/bash
# Renders the app icon PNGs from the master SVG with librsvg through PyGObject, which the
# project already needs (Debian and Ubuntu: gir1.2-rsvg-2.0, python3-gi).
# usage: deploy/render-icons.sh [python]
#   python: an interpreter that can import gi with Rsvg 2.0 (default: python3).
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
python=${1:-python3}
name=io.github.andremmfaria.AvellControl
svg=$here/$name.svg
for size in 16 32 48 64 128 256 512; do
    out=$here/icons/${size}x${size}
    mkdir -p "$out"
    "$python" -I - "$svg" "$out/$name.png" "$size" <<'PY'
import re
import sys

import warnings

import gi

gi.require_version("Rsvg", "2.0")
from gi.repository import Rsvg

svg, png, size = sys.argv[1], sys.argv[2], sys.argv[3]
with open(svg, "rb") as f:
    data = f.read()
# The viewBox stays 128x128; setting the root width and height scales the drawing.
data = re.sub(rb'width="128" height="128"', f'width="{size}" height="{size}"'.encode(), data, count=1)
with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)  # get_pixbuf avoids needing gi cairo
    pixbuf = Rsvg.Handle.new_from_data(data).get_pixbuf()
pixbuf.savev(png, "png", [], [])
PY
    echo "rendered $out/$name.png"
done
