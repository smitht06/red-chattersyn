"""Configuration directory resolution (needs a QCoreApplication to exist)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths


def config_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    return Path(base) if base else Path.home() / ".config" / "chattersyn"


def cache_dir() -> Path:
    """Disposable data (downloaded images); safe to delete at any time."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    return Path(base) if base else Path.home() / ".cache" / "chattersyn"


def diagnostics_dir() -> Path:
    """The app's own diagnostic log (core/applog.py). Chat logs are separate,
    under config_dir() / "logs"."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    return (Path(base) if base else Path.home() / ".local" / "share" / "chattersyn") / "diagnostics"


NOTICES_NAME = "THIRD-PARTY-NOTICES.txt"


def notices_path() -> Path | None:
    """The build's licence notices (distribution spec), or None when running
    from source: next to the executable (Windows zip, Linux tarball and .deb),
    in Contents/Resources (macOS app), or in /app/share/licenses (Flatpak)."""
    flatpak = os.environ.get("FLATPAK_ID")
    if flatpak:
        candidate = Path("/app/share/licenses") / flatpak / NOTICES_NAME
    elif getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if sys.platform == "darwin":
            candidate = exe_dir.parent / "Resources" / NOTICES_NAME
        else:
            candidate = exe_dir / NOTICES_NAME
    else:
        return None
    return candidate if candidate.is_file() else None
