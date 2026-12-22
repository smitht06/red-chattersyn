"""Derive packaging/icon.icns (macOS) and icon.ico (Windows) from packaging/icon.png,
which replace_logo.py renders from icon.svg. Pillow only, so it needs no Qt; CI and
scripts/build.py run it before PyInstaller.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packaging"
MASTER = OUT / "icon.png"
SIZES = [16, 32, 64, 128, 256, 512, 1024]


def main() -> int:
    """Command-line entry point; returns the exit code."""
    argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    with Image.open(MASTER) as opened:
        base = opened.convert("RGBA")
    if base.width != base.height:
        print(f"error: {MASTER} must be square, got {base.width}x{base.height}", file=sys.stderr)
        return 1
    if base.width < SIZES[-1]:
        print(
            f"warning: {MASTER} is {base.width}px; the large macOS sizes get upscaled "
            f"(use {SIZES[-1]}x{SIZES[-1]})",
            file=sys.stderr,
        )

    sized = [base.resize((s, s), Image.Resampling.LANCZOS) for s in SIZES]
    base.save(OUT / "icon.icns", format="ICNS", append_images=sized)
    base.save(OUT / "icon.ico", format="ICO", sizes=[(s, s) for s in SIZES])
    print(f"wrote {OUT / 'icon.icns'} and {OUT / 'icon.ico'} from {MASTER}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
