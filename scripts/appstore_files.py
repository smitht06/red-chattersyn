"""The Apple files behind the App Store build: the two .p12 certificates (Apple
Distribution, Mac Installer Distribution) and the Mac App Store provisioning profile.
Read by scripts/appstore_check.py (before the files go into GitHub) and the app-store
CI job (cert-name, cert-der)."""

from __future__ import annotations

import datetime as dt
import hashlib
import plistlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, pkcs12
from cryptography.x509.oid import NameOID

APPLE_DISTRIBUTION = "Apple Distribution"
MAC_INSTALLER_DISTRIBUTION = "Mac Installer Distribution"
# Common-name prefixes Apple has used for each kind (the older names are still issued).
_KINDS = {
    "Apple Distribution:": APPLE_DISTRIBUTION,
    "3rd Party Mac Developer Application:": APPLE_DISTRIBUTION,
    "Mac Installer Distribution:": MAC_INSTALLER_DISTRIBUTION,
    "3rd Party Mac Developer Installer:": MAC_INSTALLER_DISTRIBUTION,
}


@dataclass(frozen=True)
class CertInfo:
    common_name: str
    kind: str  # "Apple Distribution", "Mac Installer Distribution", or the CN's prefix
    team_id: str
    not_after: dt.datetime  # UTC
    sha1: str  # over the DER, upper-case hex, as profiles list certificates


@dataclass(frozen=True)
class ProfileInfo:
    bundle_id: str
    team_id: str
    mac_app_store: bool
    expires: dt.datetime  # UTC
    cert_sha1s: frozenset[str]


def _sha1(der: bytes) -> str:
    return hashlib.sha1(der).hexdigest().upper()


def _certificate(data: bytes, password: str) -> x509.Certificate:
    _key, certificate, _chain = pkcs12.load_key_and_certificates(data, password.encode())
    if certificate is None:
        raise ValueError("the .p12 file holds no certificate")
    return certificate


def certificate_der(data: bytes, password: str) -> bytes:
    """The certificate in a .p12 file, DER-encoded, to import it on its own. ValueError as load_p12."""
    return _certificate(data, password).public_bytes(Encoding.DER)


def load_p12(data: bytes, password: str) -> CertInfo:
    """The certificate in a .p12 file. ValueError for a wrong password or no certificate."""
    certificate = _certificate(data, password)
    subject = certificate.subject
    common_name = str(subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)
    units = subject.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)
    kind = next((name for prefix, name in _KINDS.items() if common_name.startswith(prefix)),
                common_name.split(":", 1)[0])
    return CertInfo(common_name, kind, str(units[0].value) if units else "",
                    certificate.not_valid_after_utc, _sha1(certificate.public_bytes(Encoding.DER)))


def decode_profile(path: Path, run=subprocess.run) -> dict:
    """A provisioning profile's plist (it is a signed CMS message); macOS only."""
    decoded = run(["security", "cms", "-D", "-i", str(path)], capture_output=True, check=True)
    return plistlib.loads(decoded.stdout)


def profile_info(plist: dict) -> ProfileInfo:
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
