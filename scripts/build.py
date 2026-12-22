"""Local packaging, mirroring CI: icons, PyInstaller, then ad hoc codesign on macOS. Makes
dist/chattersyn.app (macOS) or dist/chattersyn/ (plus a .deb on Linux); --app-store makes
the sandboxed App Store test build in dist/appstore/ and uploads nothing.

    uv sync --group build   # once, to install pyinstaller + pillow
    uv run python scripts/build.py
    uv run python scripts/build.py --app-store
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / "scripts"))
import appstore_bundle  # noqa: E402
from _venv_fix import unhide_venv_files  # noqa: E402
from build_deb import main as build_deb_main  # noqa: E402

unhide_venv_files()


def _run(name: str, cmd: list[str], env: dict[str, str]) -> int:
    print(f"== {name}")
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode


def _signing_identity() -> str | None:
    """The user's self-signed code signing certificate, by name: unlike an ad hoc
    signature it keeps the app's identity across rebuilds, so Keychain doesn't ask again."""
    out = subprocess.run(
        ["security", "find-identity", "-p", "codesigning"],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        return None
    for line in out.stdout.splitlines():
        # '  1) 448CC7F0... "ChatterSyn" (CSSMERR_TP_NOT_TRUSTED)'
        match = re.search(r'"([^"]+)"', line)
        if match and "chattersyn" in match.group(1).lower():
            return match.group(1)
    return None


_APP_INSTALL_TIP = (
    "tip: keep the .app out of iCloud-synced folders — the file provider can "
    "strip the bundle signature after the build (Keychain then re-prompts for "
    "passwords). e.g. ditto dist/chattersyn.app /Applications/chattersyn.app"
)


def _build_app_store(env: dict[str, str]) -> int:
    """The Mac App Store test build (app-store spec, local test builds)."""
    env = {**env, "CHATTERSYN_APP_STORE": "1", "CHATTERSYN_BUILD_NUMBER": "0"}
    if _run("icons", ["uv", "run", "python", "scripts/make_icon.py"], env):
        return 1
    if _run("pyinstaller", ["uv", "run", "pyinstaller", "--noconfirm",
                            "--distpath", "dist/appstore", "--workpath", "build/appstore",
                            "chattersyn.spec"], env):
        return 1
    app = ROOT / "dist" / "appstore" / appstore_bundle.APP_NAME
    print("== codesign (ad hoc, sandbox entitlements)")
    try:
        appstore_bundle.sign(app, "-", appstore_bundle.ENTITLEMENTS)
    except subprocess.CalledProcessError as exc:
        print(f"codesign failed: {exc}")
        return 1
    print(f"built {app}")
    print("check it: uv run python scripts/appstore_bundle.py check dist/appstore/ChatterSyn.app")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns the exit code."""
    parser = argparse.ArgumentParser(description="Build ChatterSyn for this OS, as CI does.")
    parser.add_argument("--app-store", action="store_true",
                        help="macOS: build the sandboxed Mac App Store test build in "
                             "dist/appstore (build number 0; uploads nothing)")
    args = parser.parse_args(argv)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    if args.app_store:
        return _build_app_store(env)
    if _run("icons", ["uv", "run", "python", "scripts/make_icon.py"], env):
        return 1
    if _run("pyinstaller", ["uv", "run", "pyinstaller", "--noconfirm", "chattersyn.spec"], env):
        return 1

    if sys.platform == "darwin":
        app = ROOT / "dist" / "chattersyn.app"
        # Sandboxed shells tag copied files with provenance xattrs that block
        # codesign ("resource fork, Finder information, or similar detritus");
        # clear them first (no-op on clean builds).
        subprocess.run(["xattr", "-cr", str(app)], check=False)
        identity = _signing_identity()
        if identity is not None:
            print(f"== codesign (identity: {identity})")
            if not subprocess.run(
                ["codesign", "--force", "--deep", "--sign", identity, str(app)],
                cwd=ROOT, env=env,
            ).returncode:
                # iCloud re-tags files under ~/Documents with provenance xattrs after
                # they are written; strip them again (the signature is unaffected).
                subprocess.run(["xattr", "-cr", str(app)], check=False)
                print(f"built {app}")
                print(_APP_INSTALL_TIP)
                return 0
            print("certificate signing failed — falling back to ad-hoc")
        if _run("codesign (ad-hoc)", ["codesign", "--force", "--deep", "--sign", "-", str(app)], env):
            return 1
        subprocess.run(["xattr", "-cr", str(app)], check=False)
        print(f"built {app}")
        print(_APP_INSTALL_TIP)
    else:
        print(f"built {ROOT / 'dist' / 'chattersyn'}")
        if sys.platform.startswith("linux"):
            return build_deb_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
