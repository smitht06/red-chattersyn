"""Mac App Store bundle (app-store and distribution capabilities): MAS-1, MAS-2, MAS-3,
MAS-34, MAS-66.

scripts/appstore_bundle.py drives macOS tools (xattr, codesign, lipo, security). CI runs
these tests on Linux, so every test fakes the `run` callable instead of calling them.
"""

from __future__ import annotations

import os
import plistlib
import runpy
import ssl
import subprocess
from pathlib import Path

import appstore_bundle
import certifi
import pytest
from appstore_bundle import (
    APP_NAME,
    BUNDLE_ID,
    ENTITLEMENTS,
    RUNTIME_HOOK,
    bundle_version,
    check,
    ci_build_number,
    distribution_entitlements,
    info_plist,
    sign,
)

from chattersyn import edition

MACHO_64 = bytes.fromhex("cffaedfe")  # MH_MAGIC_64 as stored on disk (little-endian)
FAT = bytes.fromhex("cafebabe")  # a universal binary
SANDBOX_KEYS = {
    "com.apple.security.app-sandbox": True,
    "com.apple.security.network.client": True,
    "com.apple.security.network.server": True,
    "com.apple.security.files.user-selected.read-write": True,
}
IDENTITY = "Apple Distribution: Red (TEAM123456)"


def _bundle(tmp_path: Path, *, plist: dict | None = None) -> Path:
    """A minimal ChatterSyn.app: Info.plist, the main executable and the notices."""
    app = tmp_path / APP_NAME
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    if plist is None:
        plist = info_plist("0.10.17", "512.1")
    (contents / "Info.plist").write_bytes(plistlib.dumps({**plist, "CFBundleExecutable": "chattersyn"}))
    (contents / "MacOS" / "chattersyn").write_bytes(FAT + bytes(60))
    (contents / "Resources" / "THIRD-PARTY-NOTICES.txt").write_text("notices")
    (contents / "Resources" / "LICENSE").write_text("BSD 3-Clause")
    return app


class _Tools:
    """Fake `run`: records every command; answers lipo and codesign as macOS does."""

    def __init__(self, archs: str = "arm64", entitlements: dict = SANDBOX_KEYS):
        self.archs = archs
        self.entitlements = entitlements
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **kwargs):
        cmd = [str(part) for part in cmd]
        self.calls.append(cmd)
        out = ""
        if cmd[0] == "lipo":
            out = self.archs + "\n"
        elif cmd[:2] == ["codesign", "-d"]:
            out = plistlib.dumps(self.entitlements).decode()
        if kwargs.get("text"):
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout=out.encode(), stderr=b"")


def test_info_plist_declarations():
    """MAS-1."""
    plist = info_plist("0.10.17", "512.1")
    assert APP_NAME == "ChatterSyn.app"
    assert plist["CFBundleIdentifier"] == "net.redcyberdragon.ChatterSyn"
    assert BUNDLE_ID == edition.BUNDLE_ID == "net.redcyberdragon.ChatterSyn"
    assert plist["CFBundleName"] == plist["CFBundleDisplayName"] == "ChatterSyn"
    assert plist["LSApplicationCategoryType"] == "public.app-category.social-networking"
    assert plist["ITSAppUsesNonExemptEncryption"] is False
    assert plist["LSMinimumSystemVersion"] == "14.4"


def test_check_flags_universal_and_unsandboxed(tmp_path):
    """MAS-1: check() reads the main executable's architectures and the signature."""
    app = _bundle(tmp_path)
    tools = _Tools(archs="x86_64 arm64", entitlements={"com.apple.security.network.client": True})
    problems = check(app, run=tools)
    assert len(problems) == 2, problems
    assert any("x86_64 arm64" in problem for problem in problems)
    assert any("app-sandbox" in problem for problem in problems)
    assert ["lipo", "-archs", str(app / "Contents" / "MacOS" / "chattersyn")] in tools.calls
    assert ["codesign", "-d", "--entitlements", "-", "--xml", str(app)] in tools.calls

    assert check(app, run=_Tools()) == []


def test_check_reads_info_plist(tmp_path):
    """MAS-1: a wrong or missing declaration is a problem; the two version keys are not
    checked (they change with every build)."""
    plist = {**info_plist("0.10.17", "0"), "CFBundleIdentifier": "com.chattersyn.app"}
    del plist["LSApplicationCategoryType"]
    app = _bundle(tmp_path, plist=plist)
    problems = check(app, run=_Tools())
    assert len(problems) == 2, problems
    assert any("CFBundleIdentifier" in p and "com.chattersyn.app" in p for p in problems)
    assert any("LSApplicationCategoryType" in p for p in problems)


def test_rc_versions():
    """MAS-2."""
    assert bundle_version("0.10.17rc2") == "0.10.17"
    assert bundle_version("0.10.17") == "0.10.17"
    assert ci_build_number("512", "1") == "512.1"
    plist = info_plist("0.10.17rc2", ci_build_number("512", "1"))
    assert plist["CFBundleShortVersionString"] == "0.10.17"
    assert plist["CFBundleVersion"] == "512.1"


def test_rerun_build_number():
    """MAS-3."""
    assert ci_build_number("512", "2") == "512.2"


def test_entitlements_file():
    """MAS-1 (D30(b), D36): exactly the four sandbox entitlements, all on."""
    assert plistlib.loads(ENTITLEMENTS.read_bytes()) == SANDBOX_KEYS


def test_picked_files_are_granted_read_write():
    """MAS-12 (live check 6.1, D36): Qt's security-scoped file engine bookmarks the
    file the user picks, and creating that bookmark opens the file read-write. With
    the read-only entitlement the sandbox refused that open (deny file-write-data),
    no bookmark was saved, and the picked client_secrets.json could not be read."""
    entitlements = plistlib.loads(ENTITLEMENTS.read_bytes())
    assert entitlements.get("com.apple.security.files.user-selected.read-write") is True
    assert "com.apple.security.files.user-selected.read-only" not in entitlements


def test_runtime_hook_turns_on_the_app_store_switch(monkeypatch):
    """MAS-1 (D30(a)): the bundle's runtime hook is what turns the App Store switch on."""
    monkeypatch.setattr(edition, "APP_STORE", False)
    runpy.run_path(str(RUNTIME_HOOK))
    assert edition.is_app_store()


def test_runtime_hook_points_tls_at_the_bundled_ca_file(monkeypatch):
    """MAS-4: Twitch chat connects under the sandbox. websockets (IRC, EventSub) uses
    OpenSSL's default CA paths, which are the build machine's (Homebrew or python.org
    folders): unreadable under the sandbox and absent on users' Macs. The hook points
    them at certifi's CA file, which ships inside the bundle."""
    monkeypatch.setattr(edition, "APP_STORE", False)
    monkeypatch.setenv("SSL_CERT_FILE", "/nonexistent/cert.pem")  # restored afterwards
    runpy.run_path(str(RUNTIME_HOOK))
    assert os.environ["SSL_CERT_FILE"] == certifi.where()
    assert ssl.get_default_verify_paths().cafile == certifi.where()


def test_distribution_entitlements_add_identity():
    """MAS-1 (D34(e)): the distribution signature adds the profile's app and team
    identifiers to the four sandbox entitlements, and nothing else from the profile."""
    profile = {
        "TeamIdentifier": ["TEAM123456"],
        "Entitlements": {
            "com.apple.application-identifier": "TEAM123456.net.redcyberdragon.ChatterSyn",
            "com.apple.developer.team-identifier": "TEAM123456",
            "keychain-access-groups": ["TEAM123456.*"],
        },
    }
    assert distribution_entitlements(profile) == {
        **SANDBOX_KEYS,
        "com.apple.application-identifier": "TEAM123456.net.redcyberdragon.ChatterSyn",
        "com.apple.developer.team-identifier": "TEAM123456",
    }


def test_sign_inside_out(tmp_path):
    """MAS-1: nested code is signed first, deepest first and without entitlements;
    symlinks never; the app last, with its entitlements."""
    app = _bundle(tmp_path)
    frameworks = app / "Contents" / "Frameworks"
    extension = frameworks / "PySide6" / "QtCore.abi3.so"
    dylib = frameworks / "libpython3.13.dylib"
    framework = frameworks / "PySide6" / "Qt" / "lib" / "QtCore.framework"
    framework_binary = framework / "Versions" / "A" / "QtCore"
    for path, magic in ((extension, MACHO_64), (dylib, MACHO_64), (framework_binary, FAT)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(magic + bytes(60))
    (framework / "Versions" / "A" / "Resources").mkdir()
    (framework / "Versions" / "A" / "Resources" / "Info.plist").write_bytes(plistlib.dumps({}))
    (framework / "Versions" / "Current").symlink_to("A")
    (framework / "QtCore").symlink_to("Versions/Current/QtCore")
    link = app / "Contents" / "Resources" / "libpython3.13.dylib"
    link.symlink_to(dylib)
    (app / "Contents" / "Resources" / "base_library.zip").write_bytes(b"PK\x03\x04" + bytes(60))
    entitlements = tmp_path / "distribution.entitlements"

    tools = _Tools()
    sign(app, IDENTITY, entitlements, run=tools)

    assert tools.calls[0] == ["xattr", "-cr", str(app)]
    codesigns = [call for call in tools.calls if call[0] == "codesign"]
    assert all(call[:4] == ["codesign", "--force", "--sign", IDENTITY] for call in codesigns)
    targets = [call[-1] for call in codesigns]
    assert targets[-1] == str(app)
    assert codesigns[-1][4:] == ["--entitlements", str(entitlements), str(app)]
    nested = targets[:-1]
    assert sorted(nested) == sorted(str(p) for p in (extension, dylib, framework_binary, framework))
    depths = [len(Path(target).relative_to(app).parts) for target in nested]
    assert depths == sorted(depths, reverse=True)
    assert all("--entitlements" not in call for call in codesigns[:-1])


@pytest.mark.parametrize("name", ["THIRD-PARTY-NOTICES.txt", "LICENSE"])
def test_check_reports_missing_notices(tmp_path, name):
    """MAS-66."""
    app = _bundle(tmp_path)
    (app / "Contents" / "Resources" / name).unlink()
    problems = check(app, run=_Tools())
    assert len(problems) == 1 and name in problems[0], problems


@pytest.fixture
def build_script(monkeypatch):
    """scripts/build.py, imported without leaving its dev-launch heal switch on."""
    from chattersyn.core import sandbox_fix

    monkeypatch.setattr(sandbox_fix, "_lazy_heal", sandbox_fix._lazy_heal)
    import build

    return build


def test_build_script_app_store(build_script, monkeypatch):
    """MAS-34: the local App Store test build has build number 0, goes to dist/appstore,
    is signed ad hoc with the sandbox entitlements, and uploads nothing."""
    runs, signs = [], []
    monkeypatch.setattr(build_script, "_run", lambda name, cmd, env: runs.append((cmd, env)) or 0)
    monkeypatch.setattr(
        appstore_bundle, "sign",
        lambda app, identity, entitlements, run=subprocess.run: signs.append((app, identity, entitlements)),
    )

    assert build_script.main(["--app-store"]) == 0

    cmd, env = next((cmd, env) for cmd, env in runs if "pyinstaller" in cmd)
    assert env["CHATTERSYN_APP_STORE"] == "1"
    assert env["CHATTERSYN_BUILD_NUMBER"] == "0"
    assert cmd[cmd.index("--distpath") + 1] == "dist/appstore"
    assert cmd[cmd.index("--workpath") + 1] == "build/appstore"
    assert signs == [(build_script.ROOT / "dist" / "appstore" / "ChatterSyn.app", "-", ENTITLEMENTS)]
    assert not any("altool" in part for cmd, _ in runs for part in cmd)


# -- the built-in YouTube key (app-store-view-only-and-fixes 7.1) ------------------------


def test_hook_only_for_app_store(tmp_path):
    """Review Focus 1: no other build gets a key hook; an empty key writes none."""
    assert appstore_bundle.youtube_key_hook(tmp_path, "AIzaKEY", app_store=False) is None
    assert appstore_bundle.youtube_key_hook(tmp_path, "", app_store=True) is None
    assert list(tmp_path.iterdir()) == []


def test_hook_sets_key(tmp_path, monkeypatch):
    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "")
    hook = appstore_bundle.youtube_key_hook(tmp_path, "AIza'KEY\"x", app_store=True)
    assert hook == tmp_path / "rthook_appstore_youtube_key.py"
    runpy.run_path(str(hook))
    assert edition.APP_STORE_YOUTUBE_KEY == "AIza'KEY\"x"


def test_spec_adds_the_key_hook_only_in_the_app_store_branch():
    text = (appstore_bundle.ROOT / "chattersyn.spec").read_text(encoding="utf-8")
    assert "youtube_key_hook(" in text
    assert "CHATTERSYN_APPSTORE_YOUTUBE_KEY" in text
    branch = text.split("if APP_STORE:\n    runtime_hooks.append", 1)[1].split("\n\n", 1)[0]
    assert "youtube_key_hook(" in branch
