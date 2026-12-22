"""scripts/mac_download.py and the build job's macOS leg."""

from __future__ import annotations

import base64
import json
import os
import plistlib
import re
import shutil
import subprocess
from pathlib import Path

import appstore_ci
import mac_download
import pytest
from mac_download import REQUIRED_SECRETS
from test_appstore_check import DEVID_CN, DEVID_PASSWORD, _devid_p12
from test_appstore_workflow import (
    FAKE_OPENSSL,
    FAKE_SECURITY,
    TAG,
    WORKFLOW,
    _job_header,
    _jobs,
    _run_script,
    _step_if,
    _steps,
)

# -- The signed Mac download's tool, scripts/mac_download.py (mac-download capability). ---
#
# No Apple tool runs here: every codesign, xcrun, ditto, hdiutil and spctl call goes
# through a fake `run` that records it and answers as macOS does.


MACHO_64 = bytes.fromhex("cffaedfe")  # MH_MAGIC_64 as stored on disk
IDENTITY = "Developer ID Application: Red (TEAM123456)"
SECRETS = {
    "DEVELOPER_ID_CERT_P12": "cDEyLWJ5dGVz",
    "DEVELOPER_ID_CERT_PASSWORD": "devid-pass-3",
    "APPSTORE_API_KEY_P8": "-----BEGIN PRIVATE KEY-----\nnot-a-real-key\n-----END PRIVATE KEY-----",
    "APPSTORE_API_KEY_ID": "KEY123",
    "APPSTORE_API_ISSUER_ID": "issuer-uuid",
}


def _app(tmp_path: Path) -> Path:
    """A minimal chattersyn.app: the main executable, two nested Mach-O files at
    different depths, and files that aren't code."""
    app = tmp_path / "chattersyn.app"
    contents = app / "Contents"
    for folder in ("MacOS", "Frameworks/PySide6", "Resources"):
        (contents / folder).mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "chattersyn"}))
    (contents / "MacOS" / "chattersyn").write_bytes(MACHO_64 + bytes(60))
    (contents / "Frameworks" / "libpython3.13.dylib").write_bytes(MACHO_64 + bytes(60))
    (contents / "Frameworks" / "PySide6" / "QtCore.abi3.so").write_bytes(MACHO_64 + bytes(60))
    (contents / "Resources" / "base_library.zip").write_bytes(b"PK\x03\x04" + bytes(60))
    (contents / "Resources" / "THIRD-PARTY-NOTICES.txt").write_text("notices")
    (contents / "Resources" / "LICENSE").write_text("BSD 3-Clause")
    return app


TIMESTAMP_DOWN = "The timestamp service is not available."


class _Tools:
    """Fake `run`: records every command; `fail` names a path whose codesign always fails;
    `timestamp_down` maps a path ending to how many of its codesign calls find Apple's
    timestamp service down before one works."""

    def __init__(self, fail: str = "", timestamp_down: dict[str, int] | None = None):
        self.fail = fail
        self.timestamp_down = dict(timestamp_down or {})
        self.calls: list[list[str]] = []

    def __call__(self, cmd, check=False, **kwargs):
        cmd = [str(part) for part in cmd]
        self.calls.append(cmd)
        code, stderr = 0, ""
        if cmd[0] == "codesign":
            down = next((end for end, left in self.timestamp_down.items() if cmd[-1].endswith(end) and left), None)
            if down:
                self.timestamp_down[down] -= 1
                code, stderr = 1, f"{cmd[-1]}: {TIMESTAMP_DOWN}"
            elif self.fail and cmd[-1].endswith(self.fail):
                code, stderr = 1, f"{cmd[-1]}: errSecInternalComponent"
        if check and code:
            raise subprocess.CalledProcessError(code, cmd, "", stderr)
        return subprocess.CompletedProcess(cmd, code, "", stderr)

    def signed(self, end: str) -> int:
        return sum(1 for call in self.calls if call[0] == "codesign" and call[-1].endswith(end))


def test_missing_secret_is_named(monkeypatch, capsys):
    """DMG-8: a release tag without the Developer ID password fails, naming that secret."""
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("DEVELOPER_ID_CERT_PASSWORD")
    assert mac_download.missing_secrets({**SECRETS, "DEVELOPER_ID_CERT_PASSWORD": ""}) == [
        "DEVELOPER_ID_CERT_PASSWORD"]
    assert mac_download.main(["check-secrets"]) == 1
    assert capsys.readouterr().out.strip() == (
        "::error title=Signed Mac download::Missing secrets: DEVELOPER_ID_CERT_PASSWORD. "
        "See docs/developer-id-setup.md")


def test_all_secrets_set(monkeypatch, capsys):
    """DMG-7: the two Developer ID and three API key secrets are all it needs; no value is printed."""
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    assert mac_download.main(["check-secrets"]) == 0
    output = capsys.readouterr()
    for value in SECRETS.values():
        assert value not in output.out + output.err


def test_sign_app_inside_out_with_hardened_runtime(tmp_path):
    """DMG-6: nested Mach-O files deepest first, then the app: hardened runtime, timestamp."""
    app = _app(tmp_path)
    tools = _Tools()
    mac_download.sign_app(app, IDENTITY, run=tools)
    sign = ["codesign", "--force", "--options", "runtime", "--timestamp", "--sign", IDENTITY]
    assert tools.calls == [
        ["xattr", "-cr", str(app)],
        [*sign, str(app / "Contents/Frameworks/PySide6/QtCore.abi3.so")],
        [*sign, str(app / "Contents/Frameworks/libpython3.13.dylib")],
        [*sign, str(app)],
    ]
    entitlements = tmp_path / "chattersyn.entitlements"
    tools = _Tools()
    mac_download.sign_app(app, IDENTITY, entitlements, run=tools)
    assert [call for call in tools.calls if "--entitlements" in call] == [
        [*sign, "--entitlements", str(entitlements), str(app)]]


def test_sign_dmg(tmp_path):
    """The DMG gets one signature with a secure timestamp (no hardened runtime: it isn't code)."""
    tools = _Tools()
    mac_download.sign_dmg(tmp_path / "chattersyn-0.10.18-macos-arm64.dmg", IDENTITY, run=tools)
    assert tools.calls == [["codesign", "--force", "--timestamp", "--sign", IDENTITY,
                            str(tmp_path / "chattersyn-0.10.18-macos-arm64.dmg")]]


@pytest.mark.parametrize("target", ["chattersyn.app", "chattersyn-0.10.18-macos-arm64.dmg"])
def test_sign_failure_is_an_error(tmp_path, capsys, target):
    """A codesign failure fails the step with a GitHub error naming the file and the message."""
    app = _app(tmp_path)
    path = app if target.endswith(".app") else tmp_path / target
    tools = _Tools(fail=target)
    code = mac_download.main(["sign", str(path), "--identity", IDENTITY], run=tools,
                             sleep=lambda seconds: pytest.fail("no retry for this error"))
    assert code == 1 and tools.signed(target) == 1
    assert capsys.readouterr().out.strip() == f"::error::codesign failed: {path}: {path}: errSecInternalComponent"


@pytest.mark.parametrize("target", ["QtCore.abi3.so", ".dmg"])
def test_sign_retries_when_the_timestamp_service_fails(tmp_path, target):
    """A codesign that the timestamp service fails runs again after a pause."""
    app, dmg = _app(tmp_path), tmp_path / "chattersyn-0.10.18-macos-arm64.dmg"
    pauses = []
    tools = _Tools(timestamp_down={target: 2})
    if target == ".dmg":
        mac_download.sign_dmg(dmg, IDENTITY, run=tools, sleep=pauses.append)
    else:
        mac_download.sign_app(app, IDENTITY, run=tools, sleep=pauses.append)
    assert tools.signed(target) == 3 and pauses == [10, 20]


def test_sign_gives_up_on_the_timestamp_service(tmp_path, capsys):
    """Three answers in a row without a timestamp fail the step, naming the cause."""
    app = _app(tmp_path)
    tools = _Tools(timestamp_down={"libpython3.13.dylib": 3})
    code = mac_download.main(["sign", str(app), "--identity", IDENTITY], run=tools, sleep=lambda seconds: None)
    assert code == 1 and tools.signed("libpython3.13.dylib") == 3
    assert TIMESTAMP_DOWN in capsys.readouterr().out


# Notarizing: DMG-5, DMG-9, DMG-26, DMG-27.

KEY = Path("/runner/notary_key.p8")
CREDENTIALS = ["--key", str(KEY), "--key-id", "KEY123", "--issuer", "issuer-uuid"]
NOTARY_LOG = '{"status": "Invalid", "issues": [{"message": "The binary is not signed."}]}'


class _Clock:
    """A fake monotonic clock (seconds); its sleep records the pause and moves time on."""

    def __init__(self):
        self.now = 0.0
        self.pauses: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


class _Notary:
    """Fake `run` for ditto, notarytool and stapler. `submits` lists the exit codes of
    successive uploads; `status` is what `notarytool info` reports, or `statuses` what
    successive calls report (the last one repeats). With a `clock`, each `wait` moves it
    on by `wait_minutes`, or by its whole --timeout; `staples` lists stapler's exit codes."""

    def __init__(self, status: str = "Accepted", submits: tuple[int, ...] = (0,), wait_code: int = 0,
                 statuses: tuple[str, ...] = (), clock: _Clock | None = None, wait_minutes: float | None = None,
                 staples: tuple[int, ...] = ()):
        self.statuses = list(statuses or (status,))
        self.submits = list(submits)
        self.wait_code = wait_code
        self.clock = clock
        self.wait_minutes = wait_minutes
        self.staples = list(staples)
        self.calls: list[list[str]] = []

    def __call__(self, cmd, check=False, **kwargs):
        cmd = [str(part) for part in cmd]
        self.calls.append(cmd)
        code, stdout, stderr = 0, "", ""
        if cmd[:3] == ["xcrun", "notarytool", "submit"]:
            code = self.submits.pop(0)
            if code == 0:
                stdout = json.dumps({"id": "SUB-1", "message": "Successfully uploaded file", "path": cmd[3]})
            else:
                stderr = "Error: HTTP status code: -1009. The Internet connection appears to be offline."
        elif cmd[:3] == ["xcrun", "notarytool", "wait"]:
            code = self.wait_code
            if self.clock is not None:
                minutes = self.wait_minutes or float(cmd[cmd.index("--timeout") + 1].removesuffix("m"))
                self.clock.now += minutes * 60
        elif cmd[:3] == ["xcrun", "notarytool", "info"]:
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            stdout = json.dumps({"id": "SUB-1", "status": status, "name": "x",
                                 "createdDate": "2026-12-17T10:00:00Z",
                                 "message": "Successfully received submission info"})
        elif cmd[:3] == ["xcrun", "notarytool", "log"]:
            stdout = NOTARY_LOG
        elif cmd[:3] == ["xcrun", "stapler", "staple"] and self.staples:
            code = self.staples.pop(0)
            if code:
                stderr = "CloudKit query for chattersyn.app (2/abc) failed due to \"Record not found\"."
        if check and code:
            raise subprocess.CalledProcessError(code, cmd, stdout, stderr)
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)

    def verbs(self) -> list[str]:
        return [" ".join(call[:3]) if call[0] == "xcrun" else call[0] for call in self.calls]

    def waits(self) -> list[str]:
        return [call[call.index("--timeout") + 1] for call in self.calls if call[:3] == ["xcrun", "notarytool", "wait"]]


def test_app_zipped_submitted_waited_stapled(tmp_path):
    """DMG-5: the app goes up zipped, CI waits up to 30 minutes, the ticket is stapled to the app."""
    app = _app(tmp_path)
    notary = _Notary()
    mac_download.notarize(app, KEY, "KEY123", "issuer-uuid", run=notary, out=lambda text: None)
    [zip_call, submit, wait, info, staple] = notary.calls
    assert zip_call[:4] == ["ditto", "-c", "-k", "--keepParent"] and zip_call[4] == str(app)
    assert zip_call[5].endswith("chattersyn.zip")
    assert submit == ["xcrun", "notarytool", "submit", zip_call[5], *CREDENTIALS, "--output-format", "json"]
    assert wait == ["xcrun", "notarytool", "wait", "SUB-1", *CREDENTIALS, "--timeout", "30m"]
    assert info == ["xcrun", "notarytool", "info", "SUB-1", *CREDENTIALS, "--output-format", "json"]
    assert staple == ["xcrun", "stapler", "staple", str(app)]


def test_dmg_submitted_as_is(tmp_path):
    """The DMG goes up as it is and gets its own stapled ticket."""
    dmg = tmp_path / "chattersyn-0.10.18-macos-arm64.dmg"
    notary = _Notary()
    mac_download.notarize(dmg, KEY, "KEY123", "issuer-uuid", run=notary, out=lambda text: None)
    assert notary.verbs() == ["xcrun notarytool submit", "xcrun notarytool wait", "xcrun notarytool info",
                              "xcrun stapler staple"]
    assert notary.calls[0][3] == str(dmg) and notary.calls[-1][-1] == str(dmg)


def test_upload_retried(tmp_path):
    """DMG-27: an upload that fails on a network error is tried again after a pause."""
    lines, pauses = [], []
    notary = _Notary(submits=(1, 0))
    mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary, out=lines.append,
                          sleep=pauses.append)
    assert notary.verbs().count("xcrun notarytool submit") == 2 and pauses == [15]
    assert notary.verbs()[-1] == "xcrun stapler staple"
    assert any("offline" in line for line in lines)


def test_upload_gives_up(tmp_path):
    """Three failed uploads (the first try and two retries, 15 and 30 s apart) fail notarizing."""
    pauses = []
    notary = _Notary(submits=(1, 1, 1))
    with pytest.raises(mac_download.NotarizationError, match="upload"):
        mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary,
                              out=lambda text: None, sleep=pauses.append)
    assert notary.verbs() == ["xcrun notarytool submit"] * 3 and pauses == [15, 30]


def test_timeout(tmp_path):
    """DMG-26: no answer within 30 minutes fails, saying the notarization timed out."""
    clock = _Clock()
    notary = _Notary(status="In Progress", wait_code=1, clock=clock)
    with pytest.raises(mac_download.NotarizationError) as error:
        mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary,
                              out=lambda text: None, sleep=clock.sleep, clock=clock)
    assert str(error.value) == "notarization timed out after 30 minutes (submission SUB-1)"
    assert notary.waits() == ["30m"] and clock.now == 30 * 60
    assert "xcrun stapler staple" not in notary.verbs()


def test_wait_ends_early(tmp_path):
    """A wait cut short while Apple still works waits again for the minutes left."""
    clock, lines = _Clock(), []
    notary = _Notary(statuses=("In Progress", "Accepted"), wait_code=1, clock=clock, wait_minutes=2)
    mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary, out=lines.append,
                          sleep=clock.sleep, clock=clock)
    assert notary.waits() == ["30m", "28m"] and clock.pauses == [30]
    assert notary.verbs()[-1] == "xcrun stapler staple"
    assert any("waiting again" in line for line in lines)


def test_rejected_prints_the_log(tmp_path):
    """DMG-9: a rejection fails and puts the notary service's log in the build log."""
    lines = []
    notary = _Notary(status="Invalid")
    with pytest.raises(mac_download.NotarizationError, match="Invalid"):
        mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary, out=lines.append)
    assert ["xcrun", "notarytool", "log", "SUB-1", *CREDENTIALS] in notary.calls
    assert NOTARY_LOG in lines
    assert "xcrun stapler staple" not in notary.verbs()


def test_cli_reports_notarization_errors(tmp_path, capsys):
    """The notarize command turns a failure into a GitHub error and exit 1."""
    code = mac_download.main(["notarize", str(tmp_path / "x.dmg"), "--key", str(KEY), "--key-id", "KEY123",
                              "--issuer", "issuer-uuid"], run=_Notary(status="Rejected"))
    assert code == 1
    assert "::error::notarization Rejected" in capsys.readouterr().out


def test_staple_retried(tmp_path):
    """Stapling right after "Accepted" is tried again after a pause."""
    pauses = []
    notary = _Notary(staples=(65, 0))
    mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary,
                          out=lambda text: None, sleep=pauses.append)
    assert notary.verbs().count("xcrun stapler staple") == 2 and pauses == [20]


def test_staple_failure(tmp_path):
    """A ticket that can't be stapled in three tries fails with a clear message."""
    pauses = []
    notary = _Notary(staples=(65, 65, 65))
    with pytest.raises(mac_download.NotarizationError, match="stapling failed.*Record not found"):
        mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary,
                              out=lambda text: None, sleep=pauses.append)
    assert notary.verbs().count("xcrun stapler staple") == 3 and pauses == [20, 40]


def test_status_unreadable(tmp_path):
    """When `notarytool info` itself fails, notarizing fails naming the submission."""
    class _InfoFails(_Notary):
        def __call__(self, cmd, check=False, **kwargs):
            if [str(part) for part in cmd[:3]] == ["xcrun", "notarytool", "info"]:
                self.calls.append([str(part) for part in cmd])
                return subprocess.CompletedProcess(cmd, 1, "", "Error: HTTP status code: 500")
            return super().__call__(cmd, check=check, **kwargs)

    lines, clock = [], _Clock()
    notary = _InfoFails(clock=clock)
    with pytest.raises(mac_download.NotarizationError, match="status of submission SUB-1"):
        mac_download.notarize(tmp_path / "x.dmg", KEY, "KEY123", "issuer-uuid", run=notary, out=lines.append,
                              sleep=clock.sleep, clock=clock)
    assert any("HTTP status code: 500" in line for line in lines)
    assert "xcrun stapler staple" not in notary.verbs()


# The DMG: DMG-1, DMG-3, and the notices it carries (PRF-50..52, MAS-66).

DMG = "chattersyn-0.10.18-macos-arm64.dmg"
BUSY = "hdiutil: create failed - Resource busy"


class _DmgTools:
    """Fake `run` for ditto (copies the tree) and hdiutil (looks into -srcfolder while it
    still exists). `hdiutil_errors` lists the stderr of successive failing creates."""

    def __init__(self, hdiutil_errors: tuple[str, ...] = ()):
        self.hdiutil_errors = list(hdiutil_errors)
        self.calls: list[list[str]] = []
        self.staged: dict[str, str] = {}
        self.resources: list[str] = []

    def __call__(self, cmd, check=False, **kwargs):
        cmd = [str(part) for part in cmd]
        self.calls.append(cmd)
        code, stderr = 0, ""
        if cmd[0] == "ditto":
            shutil.copytree(cmd[1], cmd[2], symlinks=True)
        elif cmd[:2] == ["hdiutil", "create"]:
            if self.hdiutil_errors:
                code, stderr = 1, self.hdiutil_errors.pop(0)
            else:
                source = Path(cmd[cmd.index("-srcfolder") + 1])
                self.staged = {entry.name: os.readlink(entry) if entry.is_symlink() else "folder"
                               for entry in source.iterdir()}
                self.resources = sorted(path.name for path in
                                        (source / "chattersyn.app" / "Contents" / "Resources").iterdir())
                Path(cmd[-1]).write_bytes(b"koly")
        if check and code:
            raise subprocess.CalledProcessError(code, cmd, "", stderr)
        return subprocess.CompletedProcess(cmd, code, "", stderr)

    def creates(self) -> list[list[str]]:
        return [call for call in self.calls if call[:2] == ["hdiutil", "create"]]


def test_dmg_holds_the_app_and_applications(tmp_path):
    """DMG-1, DMG-3: the ChatterSyn volume holds chattersyn.app and an /Applications link only."""
    app, out = _app(tmp_path), tmp_path / DMG
    tools = _DmgTools()
    mac_download.build_dmg(app, out, run=tools)
    assert tools.staged == {"chattersyn.app": "folder", "Applications": "/Applications"}
    [create] = tools.creates()
    source = create[create.index("-srcfolder") + 1]
    assert create == ["hdiutil", "create", "-volname", "ChatterSyn", "-srcfolder", source, "-format", "UDZO",
                      "-ov", str(out)]
    assert out.read_bytes() == b"koly"
    assert not Path(source).exists()  # the staging folder is gone afterwards


def test_dmg_keeps_the_notices(tmp_path):
    """PRF-50..52, MAS-66: the app inside the DMG keeps its licence notices."""
    tools = _DmgTools()
    mac_download.build_dmg(_app(tmp_path), tmp_path / DMG, run=tools)
    assert {"THIRD-PARTY-NOTICES.txt", "LICENSE"} <= set(tools.resources)


def test_dmg_retried_when_busy(tmp_path, capsys):
    """hdiutil's "Resource busy" race on GitHub's macOS runners is tried again after a pause."""
    pauses = []
    tools = _DmgTools(hdiutil_errors=(BUSY, BUSY))
    mac_download.build_dmg(_app(tmp_path), tmp_path / DMG, run=tools, sleep=pauses.append)
    assert len(tools.creates()) == 3 and pauses == [5, 10]
    assert "Resource busy" in capsys.readouterr().out
    assert tools.staged["Applications"] == "/Applications"


def test_dmg_other_failure_not_retried(tmp_path, capsys):
    """Any other hdiutil error fails at once, as a GitHub error from the dmg command."""
    tools = _DmgTools(hdiutil_errors=("hdiutil: create failed - No space left on device",))
    code = mac_download.main(["dmg", str(_app(tmp_path)), str(tmp_path / DMG)], run=tools)
    assert code == 1 and len(tools.creates()) == 1
    assert "::error::" in (printed := capsys.readouterr().out) and "No space left on device" in printed


def test_dmg_busy_gives_up(tmp_path):
    """Five busy answers in a row fail the DMG build."""
    tools = _DmgTools(hdiutil_errors=(BUSY,) * 5)
    with pytest.raises(subprocess.CalledProcessError):
        mac_download.build_dmg(_app(tmp_path), tmp_path / DMG, run=tools, sleep=lambda seconds: None)
    assert len(tools.creates()) == 5


# The Gatekeeper check: DMG-4, DMG-10.

APP_ACCEPTED = "{path}: accepted\nsource=Notarized Developer ID\norigin=" + IDENTITY
UNNOTARIZED = "{path}: accepted\nsource=Unnotarized Developer ID\norigin=" + IDENTITY
SECURITY_OFF = "{path}: accepted\noverride=security disabled"


class _Gatekeeper:
    """Fake `run` for spctl and stapler. spctl answers on stderr, as it does; `answers`
    replaces the answer for a file name, `unstapled` names files stapler refuses."""

    def __init__(self, answers: dict[str, str] | None = None, unstapled: tuple[str, ...] = ()):
        self.answers = answers or {}
        self.unstapled = unstapled
        self.calls: list[list[str]] = []

    def __call__(self, cmd, check=False, **kwargs):
        cmd = [str(part) for part in cmd]
        self.calls.append(cmd)
        path = Path(cmd[-1])
        if cmd[0] == "spctl":
            answer = self.answers.get(path.name, APP_ACCEPTED).format(path=path)
            code = 0 if ": accepted" in answer else 3
            return subprocess.CompletedProcess(cmd, code, "", answer)
        if cmd[:3] == ["xcrun", "stapler", "validate"]:
            if path.name in self.unstapled:
                return subprocess.CompletedProcess(cmd, 65, "", f"{path} does not have a ticket stapled to it.")
            return subprocess.CompletedProcess(cmd, 0, f"Processing: {path}\nThe validate action worked!\n", "")
        raise AssertionError(f"unexpected command {cmd}")


def test_gatekeeper_accepts_notarized(tmp_path):
    """DMG-4: Gatekeeper accepts the app and the DMG as notarized, both with stapled tickets."""
    app, dmg = tmp_path / "chattersyn.app", tmp_path / DMG
    gatekeeper = _Gatekeeper()
    assert mac_download.gatekeeper_problems(app, dmg, run=gatekeeper) == []
    assert ["spctl", "--assess", "--type", "execute", "-vv", str(app)] in gatekeeper.calls
    assert ["spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv",
            str(dmg)] in gatekeeper.calls
    assert ["xcrun", "stapler", "validate", str(app)] in gatekeeper.calls
    assert ["xcrun", "stapler", "validate", str(dmg)] in gatekeeper.calls


def test_gatekeeper_off_on_the_runner(tmp_path):
    """With assessments off, spctl still names a notarized app's source: that passes."""
    answer = APP_ACCEPTED + "\noverride=security disabled"
    gatekeeper = _Gatekeeper(answers={"chattersyn.app": answer, DMG: answer})
    assert mac_download.gatekeeper_problems(tmp_path / "chattersyn.app", tmp_path / DMG, run=gatekeeper) == []


@pytest.mark.parametrize("name", ["chattersyn.app", DMG])
@pytest.mark.parametrize("fault", ["unnotarized", "security off", "no ticket"])
def test_gatekeeper_problems(tmp_path, name, fault):
    """DMG-10: an unnotarized signature, an "assessments off" accept or no ticket is a problem."""
    answers = {"unnotarized": {name: UNNOTARIZED}, "security off": {name: SECURITY_OFF}}.get(fault, {})
    unstapled = (name,) if fault == "no ticket" else ()
    problems = mac_download.gatekeeper_problems(tmp_path / "chattersyn.app", tmp_path / DMG,
                                                run=_Gatekeeper(answers, unstapled))
    assert len(problems) == 1 and name in problems[0]


def test_cli_reports_gatekeeper_problems(tmp_path, capsys):
    """The gatekeeper command prints each problem as a GitHub error and exits 1."""
    gatekeeper = _Gatekeeper(answers={DMG: UNNOTARIZED}, unstapled=("chattersyn.app",))
    code = mac_download.main(["gatekeeper", str(tmp_path / "chattersyn.app"), str(tmp_path / DMG)],
                             run=gatekeeper)
    errors = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::error::")]
    assert code == 1 and len(errors) == 2
    assert mac_download.main(["gatekeeper", str(tmp_path / "chattersyn.app"), str(tmp_path / DMG)],
                             run=_Gatekeeper()) == 0


# -- The build job's macOS leg in .github/workflows/build.yml (mac-download capability): ---
# Developer ID signing and notarizing on pushed v* tags, ad hoc signing otherwise, the
# DMG always. Text checks (the lock has no YAML parser); the keychain step's script runs
# under bash with stand-ins for macOS's tools.


MAC = "runner.os == 'macOS'"
WORKFLOW_DMG = "dist/chattersyn-${{ env.APP_VERSION }}-${{ matrix.artifact }}.dmg"
TAG_TOOLS = re.compile(r"mac_download\.py (check-secrets|sign|notarize|gatekeeper)")
CLEANUP = "Remove the Developer ID keychain and files"


def _build() -> str:
    return _jobs()["build"]


def _named(name: str) -> str:
    [step] = [step for step in _steps(_build()) if step.startswith(f"name: {name}\n")]
    return step


def _index(name: str) -> int:
    steps = _steps(_build())
    return steps.index(_named(name)) if not name.startswith("uses: ") else \
        next(i for i, step in enumerate(steps) if step.startswith(name))


def _release_upload() -> int:
    """Index of the upload of the release files (not the Windows leg's unsigned exe)."""
    return next(i for i, step in enumerate(_steps(_build()))
                if step.startswith("uses: actions/upload-artifact") and "dist/chattersyn-*" in step)


def test_tag_steps_only_on_pushed_tags():
    """DMG-11: Apple steps run only on a pushed v* tag; other runs sign ad hoc and build the DMG."""
    tag_steps = 0
    for step in _steps(_build()):
        if step.startswith(f"name: {CLEANUP}\n") or _step_if(step).startswith("runner.os == 'Windows'"):
            continue
        if TAG_TOOLS.search(step) or "DEVELOPER_ID_" in step or "secrets." in step:
            assert _step_if(step) == f"{MAC} && {TAG}", step
            tag_steps += 1
    assert tag_steps == 6  # secrets, keychain, sign, notarize app, sign + notarize DMG, Gatekeeper
    assert _step_if(_named(CLEANUP)) == f"always() && {MAC} && {TAG}"
    adhoc = _named("Sign (macOS ad-hoc)")
    assert _step_if(adhoc) == f"{MAC} && !({TAG})"
    assert "codesign --force --deep --sign - dist/chattersyn.app" in adhoc
    assert _step_if(_named("Package (macOS DMG)")) == MAC
    assert _step_if(_named("Fixed-name copy (macOS)")) == MAC


def test_tag_step_order():
    """DMG-6, DMG-1: smoke test, notarize the app, DMG, notarize it, Gatekeeper, then copy and upload."""
    smoke = _index("Smoke test (12s --demo, must stay alive)")
    assert _index("Sign (macOS ad-hoc)") < smoke
    assert _index("Developer ID secrets") < _index("Developer ID keychain") < _index("Sign (Developer ID)") < smoke
    order = [smoke, _index("Notarize the app"), _index("Package (macOS DMG)"), _index("Sign and notarize the DMG"),
             _index("Gatekeeper check"), _index("Fixed-name copy (macOS)"), _release_upload(),
             _index(CLEANUP)]
    assert order == sorted(order)
    dmg_step = _named("Sign and notarize the DMG")
    assert dmg_step.index("mac_download.py sign") < dmg_step.index("mac_download.py notarize")
    assert "mac_download.py sign dist/chattersyn.app --identity \"$DEVID_CN\"" in _named("Sign (Developer ID)")


def test_only_these_secrets():
    """DMG-7: the build job reads the Developer ID certificate, its password and the API key,
    plus the SignPath token in the Windows steps (WSP-8)."""
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", _build())) == {*REQUIRED_SECRETS, "SIGNPATH_API_TOKEN"}
    for step in _steps(_build()):
        if "secrets.SIGNPATH_API_TOKEN" in step:
            assert "runner.os == 'Windows'" in _step_if(step)
    assert "check-secrets" in _named("Developer ID secrets")
    for name in REQUIRED_SECRETS:
        assert f"{name}: ${{{{ secrets.{name} }}}}" in _named("Developer ID secrets"), name


def test_no_macos_zip_and_both_dmgs_uploaded():
    """DMG-1, DMG-2: the macOS leg uploads the versioned DMG and ChatterSyn.dmg; no zip."""
    assert "ditto -c -k" not in _build()
    assert f'mac_download.py dmg dist/chattersyn.app "{WORKFLOW_DMG}"' in _named("Package (macOS DMG)")
    assert f'cp "{WORKFLOW_DMG}" dist/ChatterSyn.dmg' in _named("Fixed-name copy (macOS)")
    [upload] = [step for step in _steps(_build()) if step.startswith("uses: actions/upload-artifact")
                and "dist/chattersyn-*" in step]
    assert "dist/chattersyn-*" in upload and "dist/ChatterSyn.dmg" in upload


def test_macos_tag_timeout():
    """D15, WSP-9: a tag's macOS leg (two notary waits) and Windows leg (approval wait) may
    take 120 minutes; everything else 45."""
    assert ("    timeout-minutes: ${{ (matrix.artifact == 'macos-arm64' || matrix.artifact == 'windows-x86_64') "
            "&& github.event_name == 'push' "
            "&& startsWith(github.ref, 'refs/tags/v') && 120 || 45 }}\n") in _job_header(_build()) + "\n"


def test_cleanup_removes_every_file():
    """The last step deletes the .p12, the API key, the intermediates and the keychain."""
    written = set(re.findall(r'> "\$RUNNER_TEMP/([^"]+)"', _build()))
    written |= set(re.findall(r'-o "\$RUNNER_TEMP/([^"]+)"', _build()))
    assert {"developer-id.p12", "notary_key.p8", "DeveloperIDG2CA.cer", "DeveloperIDCA.cer"} <= written
    cleanup = _named(CLEANUP)
    for name in written:
        assert f'"$RUNNER_TEMP/{name}"' in cleanup, name
    assert 'security delete-keychain "$RUNNER_TEMP/developer-id.keychain-db"' in cleanup


def test_cert_name_reads_the_developer_id_certificate(tmp_path, monkeypatch, capsys):
    """The keychain step names the signing identity with the App Store job's cert-name."""
    p12 = tmp_path / "developer-id.p12"
    _devid_p12(p12)
    monkeypatch.setenv("P12_PASSWORD", DEVID_PASSWORD)
    assert appstore_ci.main(["cert-name", str(p12)]) == 0
    assert capsys.readouterr().out.strip() == DEVID_CN


# The keychain step, run as GitHub does (bash -e). A stand-in .p12 or .cer is the text
# "key=<key> cert=<name>" (see FAKE_SECURITY).
FAKE_UV = r"""#!/bin/bash
echo "uv $* P12_PASSWORD=$P12_PASSWORD" >> "$FAKE_STATE/calls"
[ "$3 $4" = "scripts/appstore_ci.py cert-name" ] || exit 2
echo "Developer ID Application: Red (TEAM123456)"
"""
FAKE_CURL = r"""#!/bin/bash
echo "curl $*" >> "$FAKE_STATE/calls"
url="" out=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; https://*) url="$1" ;; esac
  shift
done
[ -n "$url" ] && [ -n "$out" ] || exit 22
name="${url##*/}"
[ "$name" = "${FAKE_CURL_FAIL:-}" ] && exit 22
echo "cert=${name%.cer}" > "$out"
"""
P8 = "-----BEGIN PRIVATE KEY-----\nnot-a-real-key\n-----END PRIVATE KEY-----"
P12_TEXT = "key=K9 cert=developer-id"


def _keychain(tmp_path: Path, curl_fail: str = "") -> tuple[subprocess.CompletedProcess, Path]:
    if shutil.which("bash") is None or shutil.which("base64") is None:
        pytest.skip("needs bash and base64")
    tools, state, temp = tmp_path / "bin", tmp_path / "state", tmp_path / "runner_temp"
    for folder in (tools, state, temp):
        folder.mkdir()
    for name, text in (("security", FAKE_SECURITY), ("uv", FAKE_UV), ("curl", FAKE_CURL),
                       ("openssl", FAKE_OPENSSL)):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(_run_script(_named("Developer ID keychain")))
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "RUNNER_TEMP": str(temp),
           "GITHUB_ENV": str(tmp_path / "github_env"), "FAKE_STATE": str(state),
           "DEVELOPER_ID_CERT_P12": base64.b64encode(P12_TEXT.encode()).decode(),
           "DEVELOPER_ID_CERT_PASSWORD": "devid-pw", "APPSTORE_API_KEY_P8": P8,
           "FAKE_CURL_FAIL": curl_fail}
    result = subprocess.run(["bash", "-e", str(script)], env=env, cwd=tmp_path, capture_output=True, text=True)
    return result, state


def test_keychain_step(tmp_path):
    """DMG-8: the keychain step imports the .p12 and intermediates, writes the API key, prints no secret."""
    result, state = _keychain(tmp_path)
    assert result.returncode == 0, result.stderr
    calls = (state / "calls").read_text().splitlines()
    imports = [call for call in calls if call.startswith("security import ")]
    assert [call.split()[2].rsplit("/", 1)[1] for call in imports] == [
        "developer-id.p12", "DeveloperIDG2CA.cer", "DeveloperIDCA.cer"]
    assert "-f pkcs12 -P devid-pw -T /usr/bin/codesign" in imports[0]
    assert (state / "certs").read_text().split() == ["developer-id", "DeveloperIDG2CA", "DeveloperIDCA"]
    assert "curl -fsSL --retry 2 --retry-all-errors https://www.apple.com/certificateauthority/DeveloperIDG2CA.cer" in "\n".join(calls)
    assert "curl -fsSL --retry 2 --retry-all-errors https://www.apple.com/certificateauthority/DeveloperIDCA.cer" in "\n".join(calls)
    assert any(call.startswith("uv run python scripts/appstore_ci.py cert-name") and "P12_PASSWORD=devid-pw" in call
               for call in calls)
    github_env = (tmp_path / "github_env").read_text().splitlines()
    assert "DEVID_CN=Developer ID Application: Red (TEAM123456)" in github_env
    assert f"DEVID_KEYCHAIN={tmp_path / 'runner_temp' / 'developer-id.keychain-db'}" in github_env
    assert (tmp_path / "runner_temp" / "notary_key.p8").read_text() == P8 + "\n"
    printed = result.stdout + result.stderr
    for secret in ("devid-pw", "not-a-real-key", base64.b64encode(P12_TEXT.encode()).decode()):
        assert secret not in printed


def test_release_only_on_pushed_tags():
    """DMG-28: only a pushed tag publishes; a hand run on a tag rebuilds the DMG ad hoc."""
    assert re.search(r"^    if: (.*)$", _job_header(_jobs()["release"]), flags=re.MULTILINE).group(1) == TAG


def test_homebrew_hashes_the_remote_dmg():
    """DMG-12: the homebrew job hashes the DMG on GitHub, the very file brew downloads."""
    homebrew = _jobs()["homebrew"]
    [locate] = [step for step in _steps(homebrew) if step.startswith("name: Locate macOS DMG\n")]
    assert "id: dmg" in locate and "'chattersyn-*-macos-arm64.dmg'" in locate
    urls = re.findall(r'url="([^"]+)"', homebrew)
    assert len(urls) == 2
    for url in urls:
        assert url.endswith("/releases/download/v${ver}/chattersyn-${ver}-macos-arm64.dmg"), url
    assert '"$RUNNER_TEMP/remote/chattersyn.dmg"' in homebrew
    assert "steps.dmg.outputs.ver" in homebrew and "steps.zip" not in homebrew
    assert ".zip" not in homebrew


# -- app-store-view-only-and-fixes 7.2 ----------------------------------------------------


def test_intermediate_downloads_retry_AVF_108():
    """AVF-108: every download of an Apple intermediate retries a failed try."""
    text = WORKFLOW.read_text(encoding="utf-8")
    downloads = [line for line in text.splitlines() if "certificateauthority/" in line]
    assert len(downloads) == 3
    for line in downloads:
        assert "curl -fsSL --retry 2 --retry-all-errors https://www.apple.com/certificateauthority/" in line


def test_older_intermediate_optional_AVF_109(tmp_path):
    """AVF-109: the older Developer ID intermediate gone → a notice, the step goes on."""
    result, state = _keychain(tmp_path, curl_fail="DeveloperIDCA.cer")
    assert result.returncode == 0, result.stderr
    assert "::notice" in result.stdout and "DeveloperIDCA.cer" in result.stdout
    assert (state / "certs").read_text().split() == ["developer-id", "DeveloperIDG2CA"]


def test_g2_intermediate_still_required(tmp_path):
    result, _ = _keychain(tmp_path, curl_fail="DeveloperIDG2CA.cer")
    assert result.returncode != 0


def _cleanup_calls(tmp_path: Path, step: str) -> list[str]:
    tools, state = tmp_path / "bin", tmp_path / "state"
    for folder in (tools, state):
        folder.mkdir(exist_ok=True)
    (tools / "security").write_text(FAKE_SECURITY)
    (tools / "security").chmod(0o755)
    script = tmp_path / "cleanup.sh"
    script.write_text(_run_script(step))
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "RUNNER_TEMP": "/rt",
           "FAKE_STATE": str(state)}  # no *KEYCHAIN variable: the keychain step failed early
    result = subprocess.run(["bash", "-e", str(script)], env=env, cwd=tmp_path,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return (state / "calls").read_text().splitlines()


def test_cleanup_deletes_keychain_by_path_AVF_110(tmp_path):
    """AVF-110: each cleanup deletes its keychain by its fixed path, even after a failed keychain step."""
    if shutil.which("bash") is None:
        pytest.skip("needs bash")
    calls = _cleanup_calls(tmp_path, _named(CLEANUP))
    assert "security delete-keychain /rt/developer-id.keychain-db" in calls
    [appstore] = [s for s in _steps(_jobs()["app-store"]) if "Remove the keychain" in s]
    (tmp_path / "a").mkdir()
    calls = _cleanup_calls(tmp_path / "a", appstore)
    assert "security delete-keychain /rt/appstore.keychain-db" in calls
    for step in (_named(CLEANUP), appstore):
        assert _step_if(step).startswith("always()")
