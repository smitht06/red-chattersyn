# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec: onedir bundle, .app on macOS.

Hazards this spec exists to handle (see packaging notes):
- grpcio's TLS roots (grpc/_cython/_credentials/roots.pem) are missed by the
  hooks-contrib grpc hook -> explicit collect_data_files. Without them the
  gRPC secure_channel to youtube.googleapis.com fails to verify TLS.
- OpenSSL's default CA paths are the build machine's (python.org's folder on
  CI's Mac), missing on users' computers: websockets (Twitch chat, EventSub)
  failed every TLS handshake -> packaging/rthook_tls.py points SSL_CERT_FILE
  at certifi's file in every build.
- Lazy imports missed by static analysis: PySide6.QtMultimedia (highlight
  ping), google_auth_oauthlib.flow + google.auth.transport.requests (OAuth).
- keyring discovers backends via entry points, which freezing loses ->
  per-platform backend hiddenimports.
- Runtime data: chattersyn/assets/{ping.wav,emoji.json,icon.png} are
  Path(__file__) relative -> datas entries so they resolve inside the bundle.
"""

import os
import re
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH)
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
BUNDLE_VERSION = re.match(r"\d+(?:\.\d+)*", VERSION).group(0)
SRC = ROOT / "src"

# chattersyn.exe's version data (product, company, version): Windows shows it in the
# file's Properties, and SignPath requires it for signing.
VERSION_FILE = None
if sys.platform == "win32":
    sys.path.insert(0, str(ROOT / "scripts"))
    from windows_signing import version_resource

    VERSION_FILE = ROOT / "build" / "version_info.txt"
    VERSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    VERSION_FILE.write_text(version_resource(VERSION), encoding="utf-8")

# Mac App Store build (scripts/build.py --app-store; CI job app-store): the sandboxed
# ChatterSyn.app with its own name, bundle ID and Info.plist (scripts/appstore_bundle.py),
# and the runtime hook that turns on the App Store edition. Every other build ignores it.
APP_STORE = os.environ.get("CHATTERSYN_APP_STORE") == "1"
if APP_STORE:
    if sys.platform != "darwin":
        raise SystemExit("the App Store build (CHATTERSYN_APP_STORE=1) is macOS-only")
    BUILD_NUMBER = os.environ.get("CHATTERSYN_BUILD_NUMBER", "")
    if not BUILD_NUMBER:
        raise SystemExit(
            "CHATTERSYN_BUILD_NUMBER isn't set: the App Store build needs a build number "
            "(scripts/build.py --app-store uses 0; CI uses <run number>.<run attempt>)"
        )
    sys.path.insert(0, str(ROOT / "scripts"))
    import appstore_bundle  # noqa: E402

datas = [
    (str(SRC / "chattersyn" / "assets" / "ping.wav"), "chattersyn/assets"),
    (str(SRC / "chattersyn" / "assets" / "emoji.json"), "chattersyn/assets"),
    (str(SRC / "chattersyn" / "assets" / "icon.png"), "chattersyn/assets"),
    # The OBS browser source page (services/overlay.py).
    (str(SRC / "chattersyn" / "assets" / "overlay" / "chat.html"), "chattersyn/assets/overlay"),
]
# TLS roots for grpc secure_channel (hooks-contrib does not bundle them).
datas += collect_data_files("grpc", includes=["**/roots.pem"])

hiddenimports = [
    "PySide6.QtMultimedia",
    "google_auth_oauthlib.flow",
    "google.auth.transport.requests",
    "keyring.backends.chainer",
]
if sys.platform == "darwin":
    hiddenimports.append("keyring.backends.macOS")
    icon = str(ROOT / "packaging" / "icon.icns")
elif sys.platform.startswith("win"):
    hiddenimports.append("keyring.backends.Windows")
    icon = str(ROOT / "packaging" / "icon.ico")
else:
    hiddenimports.append("keyring.backends.SecretService")
    icon = str(ROOT / "packaging" / "icon.png")

# Modules to exclude from the frozen bundle. tkinter is unused; the rest are
# pulled in transitively but never used at runtime, and dropping them keeps the
# Linux .deb under GitHub's 100 MB per-file git limit so it can be committed to
# the Pages apt repo:
#   - grpc_tools: stub *generation* only; grpc/__init__.py imports it inside a
#     try/except, and grpc/_runtime_protos.py guards on ImportError, so runtime
#     gRPC works without it.
#   - PIL: not imported anywhere in src/ (emotes render through Qt image
#     plugins, not Pillow).
#   - the Qt* modules below are link-time / hook pulls from QtMultimedia or
#     QtWidgets, none of which the app imports (it uses only QtCore, QtGui,
#     QtWidgets, QtNetwork, QtMultimedia, and QtSvg for the platform logos). Excluding the Python bindings stops
#     their hooks (plugins/translations) from running; the corresponding Qt
#     shared libraries are dropped wherever they are only reachable via the
#     module rather than a hard link-time dependency.
excludes = [
    "tkinter",
    "grpc_tools",
    "PIL",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPdfQuick",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtQmlModels",
    "PySide6.QtQmlMeta",
    "PySide6.QtQmlWorkerScript",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtVirtualKeyboardQml",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtConcurrent",
]

# Every frozen build trusts certifi's CA file (see the hazards above); the App Store
# build also runs the hook that turns on its edition.
runtime_hooks = [str(ROOT / "packaging" / "rthook_tls.py")]
if APP_STORE:
    runtime_hooks.append(str(appstore_bundle.RUNTIME_HOOK))
    # The built-in YouTube key, from CI's APPSTORE_YOUTUBE_API_KEY secret only; the
    # hook is written into the work folder (never the repo). No key: no hook.
    key_hook = appstore_bundle.youtube_key_hook(
        Path(workpath), os.environ.get("CHATTERSYN_APPSTORE_YOUTUBE_KEY", ""), app_store=True)
    if key_hook is not None:
        runtime_hooks.append(str(key_hook))

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(SRC)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    runtime_hooks=runtime_hooks,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="chattersyn",
    console=False,
    icon=icon,
    version=VERSION_FILE,
    # Every Mac build is Apple silicon only (README, the cask's depends_on arch: :arm64);
    # Intel Macs get macOS's "not supported on this Mac" message. PyInstaller thins the
    # universal parts (its bootloader, Qt) to arm64. Left unset, it would take the build
    # machine's chip; named, a build on an Intel machine fails instead of making an
    # Intel-only app. Other platforms ignore target_arch.
    target_arch="arm64" if sys.platform == "darwin" else None,
)

coll = COLLECT(exe, a.binaries, a.datas, name="chattersyn")

if sys.platform == "darwin" and APP_STORE:
    app = BUNDLE(
        coll,
        name=appstore_bundle.APP_NAME,
        icon=icon,
        bundle_identifier=appstore_bundle.BUNDLE_ID,
        info_plist=appstore_bundle.info_plist(VERSION, BUILD_NUMBER),
    )
elif sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="chattersyn.app",
        icon=icon,
        bundle_identifier="com.chattersyn.app",
        info_plist={
            # macOS wants digits and dots: a release candidate (0.7.1rc1)
            # carries its numeric base (0.7.1) here.
            "CFBundleShortVersionString": BUNDLE_VERSION,
            "CFBundleVersion": BUNDLE_VERSION,
            "CFBundleDisplayName": "ChatterSyn",
            "CFBundleName": "ChatterSyn",
            "NSHighResolutionCapable": True,
            # Qt 6.12 (PySide6) runs on macOS 14.4+; keep the honest floor so
            # brew's audit_min_os agrees with the cask's depends_on macos:
            # :sonoma, and macOS blocks the launch instead of Qt failing at
            # runtime.
            "LSMinimumSystemVersion": "14.4",
        },
    )

# Licence notices (distribution spec): every build ships THIRD-PARTY-NOTICES.txt
# and ChatterSyn's LICENSE — next to the executable (Windows zip, Linux tarball,
# and from there the .deb) or in Contents/Resources (macOS app). Generated here so
# local builds and CI both get them; incomplete notices fail the build.
import shutil  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from gen_notices import main as write_notices  # noqa: E402

NOTICES = ROOT / "build" / "THIRD-PARTY-NOTICES.txt"
if write_notices([str(NOTICES)]) != 0:
    raise SystemExit("licence notices are incomplete — see the message above")
targets = [Path(DISTPATH) / "chattersyn"]
if sys.platform == "darwin":
    app_name = appstore_bundle.APP_NAME if APP_STORE else "chattersyn.app"
    targets.append(Path(DISTPATH) / app_name / "Contents" / "Resources")
for target in targets:
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(NOTICES, target / "THIRD-PARTY-NOTICES.txt")
    shutil.copy2(ROOT / "LICENSE", target / "LICENSE")
