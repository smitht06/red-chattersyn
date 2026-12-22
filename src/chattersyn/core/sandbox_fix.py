"""Dev-only fix: clear macOS UF_HIDDEN on the venv's .pth files and Qt plugins, which a
sandboxed shell hides (Python then skips the .pth, Qt the plugins). Runs only after a dev
launcher calls enable_lazy_heal(); installed builds never do."""

import glob
import os
import shutil
import subprocess
import sys

_lazy_heal = False


def enable_lazy_heal() -> None:
    """Dev launchers opt in to healing again before each lazy image decode."""
    global _lazy_heal
    _lazy_heal = True


def heal_before_decode() -> None:
    if _lazy_heal:
        unhide_venv_files()


def unhide_venv_files() -> None:
    prefix = sys.prefix
    if not prefix or not os.path.isdir(prefix):
        return
    targets: list[str] = []
    for site in glob.glob(os.path.join(prefix, "lib", "python*", "site-packages")):
        targets += glob.glob(os.path.join(site, "*.pth"))
        plugins = os.path.join(site, "PySide6", "Qt", "plugins")
        if os.path.isdir(plugins):
            targets.append(plugins)
    if targets and shutil.which("chflags"):
        subprocess.run(["chflags", "-R", "nohidden", *targets], check=False)
