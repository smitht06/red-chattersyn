"""The signed Mac download (mac-download spec): chattersyn.app and its DMG, signed with
the Developer ID and notarized by Apple on release tags. build.yml's macOS leg runs::

    uv run python scripts/mac_download.py check-secrets
    uv run python scripts/mac_download.py sign dist/chattersyn.app --identity "Developer ID Application: …"
    uv run python scripts/mac_download.py notarize dist/chattersyn.app --key KEY.p8 --key-id ID --issuer UUID
    uv run python scripts/mac_download.py dmg dist/chattersyn.app dist/chattersyn-X.Y.Z-macos-arm64.dmg
    uv run python scripts/mac_download.py sign dist/chattersyn-X.Y.Z-macos-arm64.dmg --identity "…"
    uv run python scripts/mac_download.py notarize dist/chattersyn-X.Y.Z-macos-arm64.dmg --key … --key-id … --issuer …
    uv run python scripts/mac_download.py gatekeeper dist/chattersyn.app dist/chattersyn-X.Y.Z-macos-arm64.dmg

Other runs only build the DMG around the ad-hoc signed app.

Every Apple tool runs through an injected `run`, so the tests need no Mac. It never
prints a secret's value. Setup: docs/developer-id-setup.md.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from appstore_bundle import nested_code

# What a release tag's macOS build needs: the Developer ID certificate and its password
# to sign, and the App Store Connect API key (shared with the App Store job) to notarize.
REQUIRED_SECRETS = ("DEVELOPER_ID_CERT_P12", "DEVELOPER_ID_CERT_PASSWORD", "APPSTORE_API_KEY_P8",
                    "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID")
SETUP_DOC = "docs/developer-id-setup.md"
VOLUME_NAME = "ChatterSyn"
# hdiutil's "Resource busy" is a known race on GitHub's macOS runners
# (actions/runner-images#7522): it goes away when tried again after a pause.
DMG_ATTEMPTS = 5
NOTARIZED_SOURCE = "source=Notarized Developer ID"
# Apple's services sometimes don't answer for a moment, and under D4 one such moment
# would fail every platform's release: these are tried again, try n after a pause of
# n × the base pause (seconds).
CODESIGN_ATTEMPTS, CODESIGN_PAUSE = 3, 10  # the timestamp service, once per signature
UPLOAD_PAUSE = 15  # between notary uploads
STAPLE_ATTEMPTS, STAPLE_PAUSE = 3, 20  # the ticket can lag "Accepted" by a moment
WAIT_PAUSE = 30  # before waiting again after `notarytool wait` ended early


def missing_secrets(env: Mapping[str, str]) -> list[str]:
    """The required secrets that are unset or empty, in REQUIRED_SECRETS order."""
    return [name for name in REQUIRED_SECRETS if not env.get(name)]


def _codesign(command: list[str], run, sleep) -> None:
    """Run codesign; when Apple's timestamp service didn't answer, run it again after a
    pause. Any other failure, or the last try's, raises CalledProcessError."""
    for attempt in range(1, CODESIGN_ATTEMPTS + 1):
        result = run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return
        output = f"{result.stdout}{result.stderr}".strip()
        if "timestamp" not in output.lower() or attempt == CODESIGN_ATTEMPTS:
            raise subprocess.CalledProcessError(result.returncode, command, result.stdout, result.stderr)
        print(f"codesign: {output} (try {attempt} of {CODESIGN_ATTEMPTS}); "
              f"trying again in {CODESIGN_PAUSE * attempt} s")
        sleep(CODESIGN_PAUSE * attempt)


def sign_app(app: Path, identity: str, entitlements: Path | None = None, run=subprocess.run, *,
             sleep=time.sleep) -> None:
    """Sign inside out with the hardened runtime and a secure timestamp (notarization
    needs both): every nested Mach-O file and framework, deepest first, then the app,
    which alone carries the entitlements, if any. Raises CalledProcessError."""
    # Copied files can carry extended attributes that codesign refuses as "detritus".
    run(["xattr", "-cr", str(app)], check=False)
    sign = ["codesign", "--force", "--options", "runtime", "--timestamp", "--sign", identity]
    for item in nested_code(app):
        _codesign([*sign, str(item)], run, sleep)
    extra = ["--entitlements", str(entitlements)] if entitlements is not None else []
    _codesign([*sign, *extra, str(app)], run, sleep)


def sign_dmg(dmg: Path, identity: str, run=subprocess.run, *, sleep=time.sleep) -> None:
    """One signature with a secure timestamp: a disk image isn't code, so no runtime."""
    _codesign(["codesign", "--force", "--timestamp", "--sign", identity, str(dmg)], run, sleep)


class NotarizationError(Exception):
    """Notarizing failed; the message says why, for the build log."""


def _answer(stdout: str, field: str) -> str | None:
    """`field` from notarytool's JSON answer, or None when there is none."""
    start = stdout.find("{")
    if start < 0:
        return None
    try:
        answer, _ = json.JSONDecoder().raw_decode(stdout[start:])
    except ValueError:
        return None
    return answer.get(field) if isinstance(answer, dict) else None


def _upload(path: Path, credentials: list[str], run, out, sleep, attempts: int) -> str:
    """Submit without --wait, so a network error ends this attempt alone; the upload is
    tried `attempts` times in all, after a growing pause (DMG-27). Returns the
    submission id."""
    for attempt in range(1, attempts + 1):
        result = run(["xcrun", "notarytool", "submit", str(path), *credentials, "--output-format", "json"],
                     capture_output=True, text=True)
        submission = _answer(result.stdout, "id") if result.returncode == 0 else None
        if submission:
            return submission
        out(f"Notarization upload {attempt} of {attempts} failed: "
            f"{(result.stderr or result.stdout).strip()}")
        if attempt < attempts:
            sleep(UPLOAD_PAUSE * attempt)
    raise NotarizationError(f"the notarization upload of {path.name} failed {attempts} times")


def _status(submission: str, credentials: list[str], run, out, sleep, clock, timeout_minutes: int) -> str:
    """Wait for Apple's answer, then read it with `notarytool info`, until it's no longer
    "In Progress" or `timeout_minutes` have passed (DMG-26). A wait that ends early, as
    a network error while it polls does, is waited again with the minutes left. Returns
    the status; raises NotarizationError when none could be read."""
    deadline = clock() + timeout_minutes * 60
    while True:
        minutes_left = max(1, math.ceil((deadline - clock()) / 60))
        # wait's own exit code says little (it fails on a timeout and on a rejection alike).
        run(["xcrun", "notarytool", "wait", submission, *credentials, "--timeout", f"{minutes_left}m"])
        info = run(["xcrun", "notarytool", "info", submission, *credentials, "--output-format", "json"],
                   capture_output=True, text=True)
        status = _answer(info.stdout, "status") if info.returncode == 0 else None
        if status not in (None, "In Progress"):
            return status
        if status is None:
            out((info.stderr or info.stdout).strip())
        if clock() >= deadline:
            if status is None:
                raise NotarizationError(f"could not read the status of submission {submission}")
            return status
        out(f"notarytool wait ended with {minutes_left} of {timeout_minutes} minutes left and no answer "
            f"from Apple; waiting again in {WAIT_PAUSE} s")
        sleep(WAIT_PAUSE)


def _staple(target: Path, run, out, sleep) -> None:
    for attempt in range(1, STAPLE_ATTEMPTS + 1):
        result = run(["xcrun", "stapler", "staple", str(target)], capture_output=True, text=True)
        if result.returncode == 0:
            out(f"Stapled the notarization ticket to {target.name}.")
            return
        output = f"{result.stdout}{result.stderr}".strip()
        if attempt == STAPLE_ATTEMPTS:
            raise NotarizationError(f"stapling failed: {target}: {output}")
        out(f"Stapling {target.name} failed (try {attempt} of {STAPLE_ATTEMPTS}): {output}; "
            f"trying again in {STAPLE_PAUSE * attempt} s")
        sleep(STAPLE_PAUSE * attempt)


def notarize(target: Path, key: Path, key_id: str, issuer: str, *, run=subprocess.run, out=print,
             timeout_minutes: int = 30, attempts: int = 3, sleep=time.sleep, clock=time.monotonic) -> None:
    """Notarize chattersyn.app (uploaded as a zip) or the DMG (as it is), then staple the
    ticket to `target` itself, so Gatekeeper accepts it offline (DMG-5). Waits at most
    `timeout_minutes` for Apple's answer (DMG-26); on a rejection, prints the notary
    service's log through `out` (DMG-9). Raises NotarizationError."""
    credentials = ["--key", str(key), "--key-id", key_id, "--issuer", issuer]
    with tempfile.TemporaryDirectory() as scratch:
        upload = target
        if target.suffix == ".app":
            # The notary service takes a zip, a DMG or a package, not a bare folder.
            upload = Path(scratch) / f"{target.stem}.zip"
            run(["ditto", "-c", "-k", "--keepParent", str(target), str(upload)], check=True)
        submission = _upload(upload, credentials, run, out, sleep, attempts)
    status = _status(submission, credentials, run, out, sleep, clock, timeout_minutes)
    if status == "In Progress":
        raise NotarizationError(f"notarization timed out after {timeout_minutes} minutes "
                                f"(submission {submission})")
    if status != "Accepted":
        log = run(["xcrun", "notarytool", "log", submission, *credentials], capture_output=True, text=True)
        out((log.stdout or log.stderr).rstrip("\n"))
        raise NotarizationError(f"notarization {status} (submission {submission}); "
                                "the notary service's log is above")
    _staple(target, run, out, sleep)


def build_dmg(app: Path, out: Path, run=subprocess.run, *, sleep=time.sleep,
              attempts: int = DMG_ATTEMPTS) -> None:
    """Package chattersyn.app in a compressed DMG whose volume, ChatterSyn, shows the app
    next to a shortcut to /Applications (DMG-3); `out` is replaced if it exists. hdiutil's
    "Resource busy" is tried again after 5, 10, 15… seconds, `attempts` times in all;
    any other failure raises CalledProcessError at once."""
    with tempfile.TemporaryDirectory() as scratch:
        staging = Path(scratch) / VOLUME_NAME
        staging.mkdir()
        # ditto keeps the bundle's symlinks, extended attributes and signatures intact.
        run(["ditto", str(app), str(staging / app.name)], check=True)
        (staging / "Applications").symlink_to("/Applications")
        create = ["hdiutil", "create", "-volname", VOLUME_NAME, "-srcfolder", str(staging),
                  "-format", "UDZO", "-ov", str(out)]
        for attempt in range(1, attempts + 1):
            result = run(create, capture_output=True, text=True)
            if result.returncode == 0:
                return
            if "Resource busy" not in f"{result.stdout}{result.stderr}" or attempt == attempts:
                raise subprocess.CalledProcessError(result.returncode, create, result.stdout, result.stderr)
            print(f"hdiutil: Resource busy (try {attempt} of {attempts}); trying again in {5 * attempt} s")
            sleep(5 * attempt)


def _assessment_problem(path: Path, command: list[str], run) -> str | None:
    """None when spctl accepts `path` and names its source as notarized Developer ID.
    Exit 0 alone proves nothing: with assessments turned off, spctl accepts anything
    ("override=security disabled"), yet it still names a notarized app's source."""
    result = run(command, capture_output=True, text=True)
    lines = [line.strip() for line in f"{result.stdout}\n{result.stderr}".splitlines() if line.strip()]
    if result.returncode == 0 and NOTARIZED_SOURCE in lines:
        return None
    detail = "; ".join(lines) or f"exit {result.returncode}"
    return f"Gatekeeper doesn't accept {path.name} as notarized Developer ID software ({detail})"


def gatekeeper_problems(app: Path, dmg: Path, run=subprocess.run) -> list[str]:
    """What keeps a user's Mac from opening the download without a warning (DMG-4,
    DMG-10): Gatekeeper's verdict on the app (to run) and the DMG (to open), and each
    one's stapled ticket. Empty when both pass."""
    problems = []
    for path, command in (
        (app, ["spctl", "--assess", "--type", "execute", "-vv", str(app)]),
        (dmg, ["spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "-vv",
               str(dmg)]),
    ):
        problem = _assessment_problem(path, command, run)
        if problem:
            problems.append(problem)
        if run(["xcrun", "stapler", "validate", str(path)], capture_output=True, text=True).returncode:
            problems.append(f"{path.name} has no valid stapled notarization ticket")
    return problems


def _error(message: str) -> None:
    print(f"::error::{message}")


def main(argv: list[str] | None = None, *, run=subprocess.run, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(description="Sign and notarize the Mac download.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-secrets", help="fail unless every secret a release tag needs is set")
    sign = commands.add_parser("sign", help="sign chattersyn.app or the DMG with the Developer ID")
    sign.add_argument("path", type=Path)
    sign.add_argument("--identity", required=True, help="the certificate's common name")
    sign.add_argument("--entitlements", type=Path, help="entitlements for the app (none by default)")
    notary = commands.add_parser("notarize", help="notarize chattersyn.app or the DMG and staple it")
    notary.add_argument("path", type=Path)
    notary.add_argument("--key", type=Path, required=True, help="the App Store Connect API key (.p8)")
    notary.add_argument("--key-id", required=True)
    notary.add_argument("--issuer", required=True, help="the API key's issuer ID")
    dmg = commands.add_parser("dmg", help="package chattersyn.app in the DMG")
    dmg.add_argument("app", type=Path)
    dmg.add_argument("out", type=Path)
    gatekeeper = commands.add_parser("gatekeeper", help="fail unless Gatekeeper accepts the app and the DMG")
    gatekeeper.add_argument("app", type=Path)
    gatekeeper.add_argument("dmg", type=Path)
    args = parser.parse_args(argv)

    if args.command == "check-secrets":
        missing = missing_secrets(os.environ)
        if missing:
            print(f"::error title=Signed Mac download::Missing secrets: {', '.join(missing)}. "
                  f"See {SETUP_DOC}")
            return 1
        print("The Developer ID and App Store Connect API key secrets are set.")
        return 0
    if args.command == "sign":
        try:
            if args.path.suffix == ".dmg":
                sign_dmg(args.path, args.identity, run=run, sleep=sleep)
            else:
                sign_app(args.path, args.identity, args.entitlements, run=run, sleep=sleep)
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or "").strip()
            _error(f"codesign failed: {args.path}" + (f": {detail}" if detail else ""))
            return 1
        return 0
    if args.command == "notarize":
        try:
            notarize(args.path, args.key, args.key_id, args.issuer, run=run, sleep=sleep)
        except NotarizationError as error:
            _error(str(error))
            return 1
        return 0
    if args.command == "dmg":
        try:
            build_dmg(args.app, args.out, run=run, sleep=sleep)
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or "").strip() or f"{error.cmd[0]} exited {error.returncode}"
            _error(f"could not build {args.out.name}: {detail}")
            return 1
        return 0
    if args.command == "gatekeeper":
        problems = gatekeeper_problems(args.app, args.dmg, run=run)
        for problem in problems:
            _error(problem)
        if problems:
            return 1
        print(f"Gatekeeper accepts {args.app.name} and {args.dmg.name} as notarized Developer ID "
              "software, with stapled tickets.")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
