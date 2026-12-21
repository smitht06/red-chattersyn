"""App Store CI (app-store spec): What's New from README.md's release notes block, and
the App Store version prepared through the App Store Connect API on stable tags.

Usage::

    appstore_ci.py whats-new README.md
    appstore_ci.py prepare-version --version X.Y.Z --build-number N --readme README.md
    appstore_ci.py check-secrets        # ready=true/false into $GITHUB_OUTPUT
    appstore_ci.py cert-name FILE.p12   # the certificate's name; password in P12_PASSWORD
    appstore_ci.py cert-der FILE.p12 OUT.cer  # the certificate alone, DER; password in P12_PASSWORD

prepare-version reads the API key from the environment: APPSTORE_API_KEY_P8 (the .p8
text), APPSTORE_API_KEY_ID and APPSTORE_API_ISSUER_ID. It prints GitHub Actions notices
("::notice title=…::…"), which scripts/release_tools.py reads back through GitHub's
public API. It never submits a version for review.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
from appstore_bundle import BUNDLE_ID
from appstore_files import certificate_der, load_p12
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from update_readme_release import END, START

WHATS_NEW_LIMIT = 4000  # App Store Connect's limit, newlines included

_DROPPED = (
    re.compile(r"^#+\s*Latest release\b"),
    re.compile(r"^Older releases and downloads\b"),
    re.compile(r"ko-?fi", re.IGNORECASE),  # guideline 3.1.1: no outside payment links
    # Guideline 2.3.10: no other platforms. Whole words exactly as written, so
    # "windows" (pop-out chat windows) or "apt-style" stay (AVF-57, AVF-126).
    re.compile(r"\b(?:Homebrew|Flatpak|APT|DMG|Windows|Linux)\b"),
    re.compile(r"\w\.deb\b"),
)
_HEADING = re.compile(r"^#+\s+")
_LIST_ITEM = re.compile(r"^(\s*)[-*+]\s+")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_CODE = re.compile(r"`+([^`]+?)`+")
_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")


def _plain(line: str) -> str:
    line = _HEADING.sub("", line)
    line = _LIST_ITEM.sub(lambda match: f"{match.group(1)}• ", line)
    line = _LINK.sub(r"\1", line)
    line = _CODE.sub(r"\1", line)
    return _BOLD.sub(lambda match: match.group(1) or match.group(2), line)


def _without_empty_sections(lines: list[str]) -> list[str]:
    """Drop a heading whose section, sub-sections included, has no text left (every
    line was dropped)."""
    def level(line: str) -> int:
        return len(line) - len(line.lstrip("#")) if _HEADING.match(line) else 0

    kept: list[str] = []
    for index, line in enumerate(lines):
        if mine := level(line):
            rest = lines[index + 1:]
            end = next((i for i, other in enumerate(rest) if 0 < level(other) <= mine), len(rest))
            if not any(other.strip() and not level(other) for other in rest[:end]):
                continue
        kept.append(line)
    return kept


def whats_new(readme: str) -> str:
    """The release notes block as App Store plain text: no "Latest release" heading, no
    "Older releases and downloads" line, no line that mentions Ko-fi or another
    platform (Homebrew, Flatpak, APT, DMG, Windows, Linux, a .deb file); headings as plain
    lines, list items starting with "• ", no bold, code or link markup (link text kept);
    the leading whole lines that fit in 4,000 characters. ValueError without the block."""
    start = readme.find(START)
    end = readme.find(END, start + len(START)) if start != -1 else -1
    if start == -1 or end == -1:
        raise ValueError("README.md has no release notes block (release-notes markers)")
    lines = [line.rstrip() for line in readme[start + len(START):end].splitlines()
             if not any(pattern.search(line) for pattern in _DROPPED)]
    lines = [_plain(line) for line in _without_empty_sections(lines)]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    kept, size = [], -1
    for line in text.split("\n"):
        size += 1 + len(line)  # the newline before every line but the first
        if size > WHATS_NEW_LIMIT:
            break
        kept.append(line)
    return "\n".join(kept).strip()



# App Store Connect appVersionState values. A version in RELEASED is on the App Store
# (or was replaced by a newer one); the open version is the one that isn't. CI writes
# only to an open version in EDITABLE. Every other state, including any Apple adds
# later, is in flight: waiting for review, in review, approved but not yet released.
EDITABLE = frozenset({"PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED", "REJECTED",
                      "METADATA_REJECTED", "INVALID_BINARY"})
RELEASED = frozenset({"READY_FOR_DISTRIBUTION", "REPLACED_WITH_NEW_VERSION"})

VERSION_NOTICE = "App Store version"
WHATS_NEW_NOTICE = "What's New"


@dataclass(frozen=True)
class Version:
    id: str
    version_string: str
    state: str


class AppStoreConnectError(Exception):
    """App Store Connect refused a request or failed; `status` is the HTTP status (None
    without a response)."""

    def __init__(self, status: int | None, detail: str):
        super().__init__(f"App Store Connect error {status}: {detail}" if status is not None
                         else f"App Store Connect error: {detail}")
        self.status = status
        self.detail = detail


class Store(Protocol):
    def app_id(self, bundle_id: str) -> str | None: ...
    def build(self, app_id: str, version: str, build_number: str) -> tuple[str, str] | None: ...
    def versions(self, app_id: str) -> list[Version]: ...
    def create_version(self, app_id: str, version: str) -> str: ...
    def rename_version(self, version_id: str, version: str) -> None: ...
    def attach_build(self, version_id: str, build_id: str) -> None: ...
    def set_whats_new(self, version_id: str, text: str) -> None: ...


MESSAGE_LIMIT = 400  # a printed App Store Connect message, cut (an HTML error page is long)


def shorten(message: str, limit: int = MESSAGE_LIMIT) -> str:
    """`message` cut to `limit` characters, marked with "…" when cut. Hide private values
    before calling it, so no part of one survives the cut."""
    return message if len(message) <= limit else message[:limit - 1] + "…"


def _command(kind: str, title: str, message: str) -> str:
    """A GitHub Actions workflow command line (notice, error), escaped whole."""
    def data(text: str) -> str:
        return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    title = data(title).replace(":", "%3A").replace(",", "%2C")
    return f"::{kind} title={title}::{data(message)}"


def notice(title: str, message: str) -> str:
    """A GitHub Actions notice line (workflow command), escaped."""
    return _command("notice", title, message)


def error(title: str, message: str) -> str:
    """A GitHub Actions error line, escaped like notice() (AVF-42)."""
    return _command("error", title, message)


def prepare_version(store: Store, *, bundle_id: str, version: str, build_number: str,
                    notes: str, sleep=time.sleep, clock=time.monotonic,
                    timeout: float = 3600.0, poll: float = 60.0) -> list[tuple[str, str]]:
    """Make `version` the open App Store version with build `build_number` attached, ready
    to submit (never submitted). Returns (title, message) notices; raises
    AppStoreConnectError when App Store Connect fails or Apple refused the build."""
    app = store.app_id(bundle_id)
    if app is None:
        raise AppStoreConnectError(None, f"App Store Connect has no app with bundle ID {bundle_id}")

    started = clock()
    while True:
        found = store.build(app, version, build_number)
        state = found[1] if found else None
        if state == "VALID":
            build_id = found[0]
            break
        if state in ("FAILED", "INVALID"):
            raise AppStoreConnectError(None, f"Apple's processing of build {build_number} ended {state}")
        if clock() - started >= timeout:
            return [(VERSION_NOTICE, f"Not prepared: Apple hasn't processed build {build_number} "
                                     f"after {round(timeout / 60)} minutes")]
        sleep(poll)

    versions = store.versions(app)
    released = any(v.state in RELEASED for v in versions)
    current = next((v for v in versions if v.state not in RELEASED), None)
    if current is not None and current.state not in EDITABLE:
        state_words = current.state.lower().replace("_", " ")
        return [(VERSION_NOTICE, f"Not prepared: {current.version_string} is {state_words}")]
    if current is None:
        version_id = store.create_version(app, version)
    else:
        version_id = current.id
        if current.version_string != version:
            store.rename_version(version_id, version)
    store.attach_build(version_id, build_id)
    notices = [(VERSION_NOTICE, f"Prepared {version}")]
    if released:
        store.set_whats_new(version_id, notes)
    else:  # App Store Connect refuses What's New before a first release (409)
        notices.append((WHATS_NEW_NOTICE, "Left empty: no version has been released on the App Store yet"))
    return notices



API = "https://api.appstoreconnect.apple.com"
TOKEN_LIFETIME = 20 * 60  # Apple's maximum
TOKEN_RENEWAL = 15 * 60


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class AppStoreConnect:
    """The App Store Connect API calls prepare_version needs (Store), authenticated
    with an ES256 JWT from an API key (Users and Access → Integrations)."""

    def __init__(self, key_id: str, issuer_id: str, private_key: bytes, *,
                 client: httpx.Client | None = None, clock=time.time):
        key = serialization.load_pem_private_key(private_key, password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("the App Store Connect API key must be a P-256 (.p8) key")
        self._key = key
        self._key_id = key_id
        self._issuer_id = issuer_id
        self._client = client or httpx.Client(timeout=60.0)
        self._clock = clock
        self._token: str | None = None
        self._issued = 0.0

    def token(self) -> str:
        """The JWT for the next request: reused for 15 minutes, valid for 20."""
        now = self._clock()
        if self._token is None or now - self._issued >= TOKEN_RENEWAL:
            header = {"alg": "ES256", "kid": self._key_id, "typ": "JWT"}
            payload = {"iss": self._issuer_id, "iat": int(now), "exp": int(now) + TOKEN_LIFETIME,
                       "aud": "appstoreconnect-v1"}
            signing_input = ".".join(_b64url(json.dumps(part, separators=(",", ":")).encode())
                                     for part in (header, payload))
            r, s = decode_dss_signature(self._key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
            signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")  # JWS wants raw r‖s
            self._token = f"{signing_input}.{_b64url(signature)}"
            self._issued = now
        return self._token

    def _call(self, method: str, path: str, *, params: dict | None = None,
              body: dict | None = None) -> dict | None:
        try:
            response = self._client.request(method, API + path, params=params, json=body,
                                            headers={"Authorization": f"Bearer {self.token()}"})
        except httpx.HTTPError as exc:
            raise AppStoreConnectError(None, f"{method} {path}: {exc!r}") from exc
        if response.status_code >= 400:
            try:
                errors = response.json().get("errors", [])
                detail = "; ".join(e.get("detail") or e.get("title") or "" for e in errors)
            except ValueError:
                detail = ""
            # Whole: callers hide private values first, then shorten() (AVF-56).
            raise AppStoreConnectError(response.status_code,
                                       f"{method} {path}: {detail or response.text}")
        return response.json() if response.content else None

    def app_id(self, bundle_id: str) -> str | None:
        found = self._call("GET", "/v1/apps", params={"filter[bundleId]": bundle_id})["data"]
        return found[0]["id"] if found else None

    def build(self, app_id: str, version: str, build_number: str) -> tuple[str, str] | None:
        found = self._call("GET", "/v1/builds", params={
            "filter[app]": app_id, "filter[version]": build_number,
            "filter[preReleaseVersion.version]": version})["data"]
        return (found[0]["id"], found[0]["attributes"]["processingState"]) if found else None

    def versions(self, app_id: str) -> list[Version]:
        found = self._call("GET", f"/v1/apps/{app_id}/appStoreVersions",
                           params={"filter[platform]": "MAC_OS", "limit": "200"})["data"]
        return [Version(item["id"], item["attributes"]["versionString"],
                        item["attributes"].get("appVersionState") or "UNKNOWN") for item in found]

    def create_version(self, app_id: str, version: str) -> str:
        created = self._call("POST", "/v1/appStoreVersions", body={"data": {
            "type": "appStoreVersions",
            "attributes": {"platform": "MAC_OS", "versionString": version},
            "relationships": {"app": {"data": {"type": "apps", "id": app_id}}},
        }})
        return created["data"]["id"]

    def rename_version(self, version_id: str, version: str) -> None:
        self._call("PATCH", f"/v1/appStoreVersions/{version_id}", body={"data": {
            "type": "appStoreVersions", "id": version_id, "attributes": {"versionString": version}}})

    def attach_build(self, version_id: str, build_id: str) -> None:
        self._call("PATCH", f"/v1/appStoreVersions/{version_id}/relationships/build",
                   body={"data": {"type": "builds", "id": build_id}})

    def set_whats_new(self, version_id: str, text: str) -> None:
        """What's New of the version's en-US localization (the listing's language)."""
        found = self._call("GET", f"/v1/appStoreVersions/{version_id}/appStoreVersionLocalizations")["data"]
        english = next((item["id"] for item in found if item["attributes"].get("locale") == "en-US"), None)
        if english is None:
            raise AppStoreConnectError(None, f"version {version_id} has no en-US localization")
        self._call("PATCH", f"/v1/appStoreVersionLocalizations/{english}", body={"data": {
            "type": "appStoreVersionLocalizations", "id": english, "attributes": {"whatsNew": text}}})


# The GitHub Actions secrets the App Store upload needs (docs/app-store-setup.md). The
# .p12 files and the profile are base64-encoded; APPSTORE_API_KEY_P8 is the .p8 text.
APPLE_SECRETS = (
    "APPSTORE_DIST_CERT_P12", "APPSTORE_DIST_CERT_PASSWORD",
    "APPSTORE_INSTALLER_CERT_P12", "APPSTORE_INSTALLER_CERT_PASSWORD",
    "APPSTORE_PROFILE", "APPSTORE_API_KEY_P8", "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID",
)
SKIPPED_NOTICE = "App Store skipped"


def missing_secrets(env: Mapping[str, str]) -> list[str]:
    """The Apple secrets that are unset or empty, in APPLE_SECRETS order."""
    return [name for name in APPLE_SECRETS if not env.get(name)]


def _check_secrets() -> int:
    """ready=true/false into $GITHUB_OUTPUT; a notice names what's missing (MAS-21)."""
    missing = missing_secrets(os.environ)
    line = f"ready={'false' if missing else 'true'}\n"
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(line)
    else:
        print(line, end="")
    if missing:
        print(notice(SKIPPED_NOTICE, f"Missing Apple secrets: {', '.join(missing)}"))
    return 0


YOUTUBE_KEY_NOTICE = "App Store YouTube key"
YOUTUBE_KEY_SECRET = "APPSTORE_YOUTUBE_API_KEY"


def _check_youtube_key(would_upload: bool) -> int:
    """AVF-39/40: the App Store build reads YouTube with a key from the
    APPSTORE_YOUTUBE_API_KEY secret. Missing: a notice names it, and a run that would
    upload fails (an upload without the key can't read YouTube); never prints the key."""
    if os.environ.get(YOUTUBE_KEY_SECRET):
        return 0
    effect = ("not uploading: the App Store build would have no YouTube key" if would_upload
              else "this build has no built-in YouTube key")
    print(notice(YOUTUBE_KEY_NOTICE, f"{YOUTUBE_KEY_SECRET} isn't set: {effect}"))
    return 1 if would_upload else 0


_KEY_VARIABLES = ("APPSTORE_API_KEY_P8", "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="App Store CI: What's New and version preparation.")
    commands = parser.add_subparsers(dest="command", required=True)
    text = commands.add_parser("whats-new", help="print What's New for the release notes block")
    text.add_argument("readme", type=Path)
    prepare = commands.add_parser("prepare-version", help="prepare the App Store version (never submits)")
    prepare.add_argument("--version", required=True)
    prepare.add_argument("--build-number", required=True)
    prepare.add_argument("--readme", required=True, type=Path)
    commands.add_parser("check-secrets", help="ready=true/false into $GITHUB_OUTPUT (Apple secrets set?)")
    name = commands.add_parser("cert-name", help="print a .p12 certificate's name (password in P12_PASSWORD)")
    name.add_argument("p12", type=Path)
    der = commands.add_parser("cert-der", help="write a .p12 certificate alone, DER (password in P12_PASSWORD)")
    der.add_argument("p12", type=Path)
    der.add_argument("out", type=Path)
    key = commands.add_parser("youtube-key", help="is APPSTORE_YOUTUBE_API_KEY set? (fails a run that would upload)")
    key.add_argument("--would-upload", choices=("yes", "no"), required=True)
    args = parser.parse_args(argv)

    if args.command == "youtube-key":
        return _check_youtube_key(args.would_upload == "yes")
    if args.command == "check-secrets":
        return _check_secrets()
    if args.command == "cert-name":
        print(load_p12(args.p12.read_bytes(), os.environ.get("P12_PASSWORD", "")).common_name)
        return 0
    if args.command == "cert-der":
        args.out.write_bytes(certificate_der(args.p12.read_bytes(), os.environ.get("P12_PASSWORD", "")))
        return 0
    notes = whats_new(args.readme.read_text(encoding="utf-8"))
    if args.command == "whats-new":
        print(notes)
        return 0
    missing = [name for name in _KEY_VARIABLES if not os.environ.get(name)]
    if missing:
        print(f"missing environment variables: {', '.join(missing)}", file=sys.stderr)
        return 1
    store = AppStoreConnect(os.environ["APPSTORE_API_KEY_ID"], os.environ["APPSTORE_API_ISSUER_ID"],
                            os.environ["APPSTORE_API_KEY_P8"].encode())
    try:
        notices = prepare_version(store, bundle_id=BUNDLE_ID, version=args.version,
                                  build_number=args.build_number, notes=notes)
    except AppStoreConnectError as exc:
        print(error(VERSION_NOTICE, shorten(str(exc))))
        return 1
    for title, message in notices:
        print(notice(title, message))
    return 0


if __name__ == "__main__":
    sys.exit(main())
