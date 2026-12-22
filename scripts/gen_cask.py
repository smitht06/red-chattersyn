#!/usr/bin/env python3
"""Generate the Homebrew cask and its README for one macOS release from the template.
The sha256 must hash the remote release asset brew downloads, never a local rebuild
(rebuilds aren't byte-identical).

Usage: gen_cask.py <version> <sha256> <out-dir>
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "packaging" / "homebrew"


def generate(version: str, sha256: str, out_dir: Path) -> None:
    """Write Casks/chattersyn.rb and README.md for this version under out_dir."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha256, re.IGNORECASE):
        raise ValueError(f"invalid sha256: {sha256!r}")
    template = (TEMPLATE_DIR / "Casks" / "chattersyn.rb").read_text()
    cask = template.replace("__VERSION__", version).replace("__SHA256__", sha256)
    if "__" in cask:
        raise ValueError("template placeholders remain after substitution")
    casks_dir = out_dir / "Casks"
    casks_dir.mkdir(parents=True, exist_ok=True)
    (casks_dir / "chattersyn.rb").write_text(cask)
    shutil.copy2(TEMPLATE_DIR / "README.md", out_dir / "README.md")


def main() -> int:
    """Command-line entry point; returns the exit code."""
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        generate(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"generated cask {sys.argv[1]} into {sys.argv[3]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
