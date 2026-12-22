"""Check the Apple files before they go into GitHub secrets: the App Store build's files
(all or none) and the Developer ID certificate. Prints one ok/FAIL line per check and each
expiry date, never a password, key or token. Its .p12 readers also serve appstore_ci.

    uv run python scripts/appstore_check.py --dist-p12 dist.p12 --installer-p12 installer.p12 \\
        --profile ChatterSyn.provisionprofile --api-key-p8 AuthKey_XXXX.p8 \\
        --key-id XXXX --issuer-id <issuer UUID>
    uv run python scripts/appstore_check.py --developer-id-p12 developer-id.p12
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass as getpass_module
import hashlib
import plistlib
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from appstore_bundle import BUNDLE_ID
from appstore_ci import AppStoreConnect, AppStoreConnectError
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, pkcs12
from cryptography.x509.oid import NameOID

APPLE_DISTRIBUTION = "Apple Distribution"
MAC_INSTALLER_DISTRIBUTION = "Mac Installer Distribution"
DEVELOPER_ID_APPLICATION = "Developer ID Application"
# Common-name prefixes Apple has used for each kind (the older names are still issued).
_KINDS = {
    "Apple Distribution:": APPLE_DISTRIBUTION,
    "3rd Party Mac Developer Application:": APPLE_DISTRIBUTION,
    "Mac Installer Distribution:": MAC_INSTALLER_DISTRIBUTION,
    "3rd Party Mac Developer Installer:": MAC_INSTALLER_DISTRIBUTION,
    "Developer ID Application:": DEVELOPER_ID_APPLICATION,
}


@dataclass(frozen=True)
class CertInfo:
    """A certificate read from a .p12 file."""
    common_name: str
    kind: str  # "Apple Distribution", "Mac Installer Distribution", or the CN's prefix
    team_id: str
    not_after: dt.datetime  # UTC
    sha1: str  # over the DER, upper-case hex, as profiles list certificates
    has_private_key: bool = True  # False for a .p12 exported without its key: it can't sign


@dataclass(frozen=True)
class ProfileInfo:
    """A provisioning profile's facts the checks need."""
    bundle_id: str
    team_id: str
    mac_app_store: bool
    expires: dt.datetime  # UTC
    cert_sha1s: frozenset[str]


def _sha1(der: bytes) -> str:
    return hashlib.sha1(der).hexdigest().upper()


def _key_and_certificate(data: bytes, password: str) -> tuple[object, x509.Certificate]:
    key, certificate, chain = pkcs12.load_key_and_certificates(data, password.encode())
    if key is None and certificate is None and chain:
        # Exported without its private key: nothing pairs the certificate with a key, so
        # it comes back among the additional certificates.
        certificate = chain[0]
    if certificate is None:
        raise ValueError("the .p12 file holds no certificate")
    return key, certificate


def _certificate(data: bytes, password: str) -> x509.Certificate:
    return _key_and_certificate(data, password)[1]


def certificate_der(data: bytes, password: str) -> bytes:
    """The certificate in a .p12 file, DER-encoded, to import it on its own. ValueError as load_p12."""
    return _certificate(data, password).public_bytes(Encoding.DER)


def load_p12(data: bytes, password: str) -> CertInfo:
    """The certificate in a .p12 file. ValueError for a wrong password or no certificate."""
    key, certificate = _key_and_certificate(data, password)
    subject = certificate.subject
    common_name = str(subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)
    units = subject.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)
    kind = next((name for prefix, name in _KINDS.items() if common_name.startswith(prefix)),
                common_name.split(":", 1)[0])
    return CertInfo(common_name, kind, str(units[0].value) if units else "",
                    certificate.not_valid_after_utc, _sha1(certificate.public_bytes(Encoding.DER)),
                    has_private_key=key is not None)


def decode_profile(path: Path, run=subprocess.run) -> dict:
    """A provisioning profile's plist (it is a signed CMS message); macOS only."""
    decoded = run(["security", "cms", "-D", "-i", str(path)], capture_output=True, check=True)
    return plistlib.loads(decoded.stdout)


def profile_info(plist: dict) -> ProfileInfo:
    """The facts of a decoded profile plist."""
    team = (plist.get("TeamIdentifier") or [""])[0]
    entitlements = plist.get("Entitlements", {})
    app_identifier = (entitlements.get("com.apple.application-identifier")
                      or entitlements.get("application-identifier", ""))
    bundle_id = app_identifier.removeprefix(f"{team}.")
    # Developer ID profiles provision all devices; development profiles list devices.
    mac_app_store = ("OSX" in plist.get("Platform", []) and "ProvisionedDevices" not in plist
                     and plist.get("ProvisionsAllDevices") is not True)
    expires = plist["ExpirationDate"]
    if expires.tzinfo is None:  # plistlib gives naive UTC datetimes
        expires = expires.replace(tzinfo=dt.UTC)
    return ProfileInfo(bundle_id, team, mac_app_store, expires,
                       frozenset(_sha1(der) for der in plist.get("DeveloperCertificates", [])))



@dataclass(frozen=True)
class Check:
    """One check's result and the line it prints."""
    ok: bool
    text: str


def _expiries(dist: CertInfo, installer: CertInfo, profile: ProfileInfo) -> list[tuple[str, dt.datetime]]:
    return [(f"{APPLE_DISTRIBUTION} certificate", dist.not_after),
            (f"{MAC_INSTALLER_DISTRIBUTION} certificate", installer.not_after),
            ("provisioning profile", profile.expires)]


def run_checks(dist: CertInfo, installer: CertInfo, profile: ProfileInfo,
               app_lookup: Callable[[], str | None], now: dt.datetime) -> list[Check]:
    """Every check of the App Store files against each other and today's date."""
    checks = [
        Check(profile.mac_app_store, "the profile is a Mac App Store profile" if profile.mac_app_store
              else "the profile is not a Mac App Store profile (make a Mac App Store Connect "
                   "distribution profile)"),
        Check(profile.bundle_id == BUNDLE_ID, f"the profile is for {BUNDLE_ID}"
              if profile.bundle_id == BUNDLE_ID else f"the profile is for {profile.bundle_id}, not {BUNDLE_ID}"),
    ]
    for given, wanted, role in ((dist, APPLE_DISTRIBUTION, "distribution"),
                                (installer, MAC_INSTALLER_DISTRIBUTION, "installer")):
        checks.append(Check(given.kind == wanted, f"the {role} certificate is an {wanted} certificate"
                            if given.kind == wanted else
                            f"the {role} certificate is a {given.kind} certificate, not {wanted}"))
    one_team = dist.team_id == installer.team_id == profile.team_id
    checks.append(Check(one_team, f"the certificates and the profile belong to team {profile.team_id}"
                        if one_team else f"the teams differ: distribution certificate {dist.team_id}, "
                                         f"installer certificate {installer.team_id}, profile {profile.team_id}"))
    included = dist.sha1 in profile.cert_sha1s
    checks.append(Check(included, f"the profile includes the given {APPLE_DISTRIBUTION} certificate"
                        if included else f"the profile doesn't include the given {APPLE_DISTRIBUTION} "
                                         "certificate (regenerate the profile with it)"))
    for name, expires in _expiries(dist, installer, profile):
        valid = expires > now
        checks.append(Check(valid, f"the {name} is valid" if valid
                            else f"the {name} expired on {expires:%Y-%m-%d}"))
    try:
        app = app_lookup()
    except AppStoreConnectError as exc:
        if exc.status in (401, 403):
            text = ("App Store Connect: the API key was refused (check the key ID, the issuer ID "
                    "and that the key has the App Manager role)")
        elif exc.status is None:
            text = f"App Store Connect: {exc.detail}"
        else:
            text = f"App Store Connect answered HTTP {exc.status}"
        checks.append(Check(False, text))
    else:
        checks.append(Check(app is not None, f"App Store Connect accepts the API key and has the app {BUNDLE_ID}"
                            if app is not None else f"App Store Connect has no app with bundle ID "
                                                    f"{BUNDLE_ID}: create the app record first"))
    return checks


# The App Store options, which go together: all of them or none.
APP_STORE_OPTIONS = ("dist_p12", "installer_p12", "profile", "api_key_p8", "key_id", "issuer_id")


def developer_id_checks(cert: CertInfo, now: dt.datetime) -> list[Check]:
    """The Developer ID Application certificate the signed Mac download is signed with:
    its type, its private key (CI can't sign without it) and its expiry."""
    is_developer_id = cert.kind == DEVELOPER_ID_APPLICATION
    valid = cert.not_after > now
    return [
        Check(is_developer_id, f"the Developer ID certificate is a {DEVELOPER_ID_APPLICATION} certificate"
              if is_developer_id else
              f"the Developer ID certificate is of type {cert.kind}, not {DEVELOPER_ID_APPLICATION}"),
        Check(cert.has_private_key, "the Developer ID .p12 holds the certificate's private key"
              if cert.has_private_key else
              "the Developer ID .p12 holds no private key: export it from Keychain Access → My "
              "Certificates, where the certificate shows its key"),
        Check(valid, f"the {DEVELOPER_ID_APPLICATION} certificate is valid" if valid
              else f"the {DEVELOPER_ID_APPLICATION} certificate expired on {cert.not_after:%Y-%m-%d}"),
    ]


def _option(name: str) -> str:
    return "--" + name.replace("_", "-")


def _load(kind: str, path: Path, getpass, out) -> CertInfo | None:
    """The certificate in `path` after asking for its password; None (and a FAIL line
    that never shows the password) when it can't be opened."""
    password = getpass(f"Password of the {kind} certificate ({path.name}): ")
    try:
        return load_p12(path.read_bytes(), password)
    except (OSError, ValueError):
        out(f"FAIL: can't open {path}: wrong password, or not a .p12 file")
        return None


def main(argv: list[str] | None = None, getpass=getpass_module.getpass, out=print) -> int:
    """Command-line entry point; returns the exit code."""
    parser = argparse.ArgumentParser(
        description="Check the Apple files: the App Store build's, the Developer ID certificate, or both.")
    parser.add_argument("--dist-p12", type=Path, help="Apple Distribution certificate (.p12)")
    parser.add_argument("--installer-p12", type=Path, help="Mac Installer Distribution certificate (.p12)")
    parser.add_argument("--profile", type=Path, help="Mac App Store provisioning profile")
    parser.add_argument("--api-key-p8", type=Path, help="App Store Connect API key (.p8)")
    parser.add_argument("--key-id")
    parser.add_argument("--issuer-id")
    parser.add_argument("--developer-id-p12", type=Path,
                        help="Developer ID Application certificate (.p12) for the signed Mac download")
    args = parser.parse_args(argv)

    app_store = [name for name in APP_STORE_OPTIONS if getattr(args, name) is not None]
    if not app_store and args.developer_id_p12 is None:
        parser.error("give the App Store files, --developer-id-p12, or both")
    if app_store and len(app_store) < len(APP_STORE_OPTIONS):
        missing = ", ".join(_option(name) for name in APP_STORE_OPTIONS if name not in app_store)
        out(f"FAIL: the App Store check needs all its files; missing: {missing}")
        return 1

    certificates = []
    if app_store:
        for kind, path in ((APPLE_DISTRIBUTION, args.dist_p12), (MAC_INSTALLER_DISTRIBUTION, args.installer_p12)):
            certificate = _load(kind, path, getpass, out)
            if certificate is None:
                return 1
            certificates.append(certificate)
    developer_id = None
    if args.developer_id_p12 is not None:
        developer_id = _load(DEVELOPER_ID_APPLICATION, args.developer_id_p12, getpass, out)
        if developer_id is None:
            return 1

    now = dt.datetime.now(dt.UTC)
    checks: list[Check] = []
    expiries: list[tuple[str, dt.datetime]] = []
    if app_store:
        try:
            profile = profile_info(decode_profile(args.profile))
        except (OSError, subprocess.CalledProcessError, ValueError, KeyError):
            out(f"FAIL: can't read the provisioning profile {args.profile}")
            return 1
        key = args.api_key_p8.read_bytes()

        def app_lookup() -> str | None:
            try:
                store = AppStoreConnect(args.key_id, args.issuer_id, key)
            except ValueError as exc:
                raise AppStoreConnectError(None, f"{args.api_key_p8.name} isn't an App Store Connect API key") from exc
            return store.app_id(BUNDLE_ID)

        dist, installer = certificates
        checks += run_checks(dist, installer, profile, app_lookup, now)
        expiries += _expiries(dist, installer, profile)
    if developer_id is not None:
        checks += developer_id_checks(developer_id, now)
        expiries.append((f"{DEVELOPER_ID_APPLICATION} certificate", developer_id.not_after))
    for check in checks:
        out(f"{'ok' if check.ok else 'FAIL'}: {check.text}")
    for name, expires in expiries:
        out(f"expires: {name} {expires:%Y-%m-%d}")
    return 0 if all(check.ok for check in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
