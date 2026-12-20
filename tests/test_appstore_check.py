"""Setup checker for the Apple files (app-store capability): MAS-41..48.

Certificates are generated here (self-signed, subject CN + OU=team) and saved as
password-protected .p12 files; profiles are the decoded plist dicts, so no test calls
`security`."""

from __future__ import annotations

import datetime as dt

import appstore_check
import pytest
from appstore_bundle import BUNDLE_ID
from appstore_ci import AppStoreConnectError
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, Encoding, pkcs12
from cryptography.x509.oid import NameOID

TEAM = "TEAM123456"
NOW = dt.datetime.now(dt.UTC)
DIST_CN = f"Apple Distribution: Red ({TEAM})"
INSTALLER_CN = f"3rd Party Mac Developer Installer: Red ({TEAM})"
DIST_PASSWORD = "dist-pass-1"
INSTALLER_PASSWORD = "installer-pass-2"
P8_TEXT = "-----BEGIN PRIVATE KEY-----\nnot-a-real-key\n-----END PRIVATE KEY-----\n"


def _certificate(common_name: str, *, team: str = TEAM, days: int = 365) -> tuple:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name),
                         x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, team)])
    not_after = NOW + dt.timedelta(days=days)
    certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(not_after - dt.timedelta(days=730)).not_valid_after(not_after)
                   .sign(key, hashes.SHA256()))
    return key, certificate


def _p12(path, common_name, password, **kwargs):
    key, certificate = _certificate(common_name, **kwargs)
    path.write_bytes(pkcs12.serialize_key_and_certificates(
        b"key", key, certificate, None, BestAvailableEncryption(password.encode())))
    return certificate


def _profile(certificates, *, bundle_id=BUNDLE_ID, team=TEAM, days=300, **extra) -> dict:
    """A decoded Mac App Store provisioning profile."""
    return {
        "Name": "ChatterSyn Mac App Store",
        "Platform": ["OSX"],
        "TeamIdentifier": [team],
        "ExpirationDate": (NOW + dt.timedelta(days=days)).replace(tzinfo=None, microsecond=0),
        "DeveloperCertificates": [c.public_bytes(Encoding.DER) for c in certificates],
        "Entitlements": {"com.apple.application-identifier": f"{team}.{bundle_id}",
                         "com.apple.developer.team-identifier": team},
        **extra,
    }


class _Store:
    """Stands in for AppStoreConnect: answers app_id, or raises."""

    answer: object = "app1"
    created: list = []

    def __init__(self, key_id, issuer_id, private_key, **kwargs):
        _Store.created.append((key_id, issuer_id, private_key))

    def app_id(self, bundle_id):
        assert bundle_id == BUNDLE_ID
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def token(self):
        return "token.never.printed"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """Matching Apple files; tests change one thing, then call run()."""
    state = {
        "dist_cn": DIST_CN, "installer_cn": INSTALLER_CN, "dist_days": 365,
        "installer_days": 365, "installer_team": TEAM, "answer": "app1", "profile_extra": {},
        "profile_bundle": BUNDLE_ID, "profile_days": 300, "profile_certificates": None,
        "extra_args": [], "extra_passwords": [],
    }
    prompts, lines = [], []
    _Store.created = []

    def run():
        dist = _p12(tmp_path / "dist.p12", state["dist_cn"], DIST_PASSWORD, days=state["dist_days"])
        _p12(tmp_path / "installer.p12", state["installer_cn"], INSTALLER_PASSWORD,
             days=state["installer_days"], team=state["installer_team"])
        certificates = state["profile_certificates"] or [dist]
        plist = _profile(certificates, bundle_id=state["profile_bundle"], days=state["profile_days"],
                         **state["profile_extra"])
        (tmp_path / "ChatterSyn.provisionprofile").write_bytes(b"signed profile")
        (tmp_path / "AuthKey_KEY123.p8").write_text(P8_TEXT)
        monkeypatch.setattr(appstore_check, "decode_profile", lambda path, run=None: plist)
        monkeypatch.setattr(_Store, "answer", state["answer"])
        monkeypatch.setattr(appstore_check, "AppStoreConnect", _Store)
        passwords = iter([DIST_PASSWORD, INSTALLER_PASSWORD, *state["extra_passwords"]])

        def getpass(prompt):
            prompts.append(prompt)
            return next(passwords)

        code = appstore_check.main([
            "--dist-p12", str(tmp_path / "dist.p12"),
            "--installer-p12", str(tmp_path / "installer.p12"),
            "--profile", str(tmp_path / "ChatterSyn.provisionprofile"),
            "--api-key-p8", str(tmp_path / "AuthKey_KEY123.p8"),
            "--key-id", "KEY123", "--issuer-id", "issuer-uuid",
            *state["extra_args"],
        ], getpass=getpass, out=lines.append)
        return code, "\n".join(lines)

    state["run"] = run
    state["prompts"] = prompts
    state["lines"] = lines
    return state


def _failures(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("FAIL: ")]


def test_wrong_bundle_id(setup):
    """MAS-41."""
    setup["profile_bundle"] = "com.chattersyn.app"
    code, output = setup["run"]()
    assert code == 1
    assert _failures(output) == [
        "FAIL: the profile is for com.chattersyn.app, not net.redcyberdragon.ChatterSyn"]


@pytest.mark.parametrize("extra", [{"ProvisionsAllDevices": True},
                                   {"ProvisionedDevices": ["00008103-000A1B2C3D4E5F60"]}],
                         ids=["developer-id", "development"])
def test_not_a_mac_app_store_profile(setup, extra):
    """MAS-41."""
    setup["profile_extra"] = extra
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "not a Mac App Store profile" in failure


def test_profile_without_certificate(setup):
    """MAS-42."""
    setup["profile_certificates"] = [_certificate(DIST_CN)[1]]  # another Apple Distribution cert
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "doesn't include the given Apple Distribution certificate" in failure


def test_wrong_certificate_type(setup):
    """MAS-43."""
    setup["dist_cn"] = f"Developer ID Application: Red ({TEAM})"
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "Developer ID Application" in failure


def test_installer_certificate_type(setup):
    """MAS-43: the installer certificate must be a Mac Installer Distribution one."""
    setup["installer_cn"] = f"Developer ID Installer: Red ({TEAM})"
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "Developer ID Installer" in failure


def test_team_mismatch(setup):
    """The certificates and the profile must belong to one team (spec: "the profile's
    team differs")."""
    setup["installer_cn"] = "3rd Party Mac Developer Installer: Someone (OTHER98765)"
    setup["installer_team"] = "OTHER98765"
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "OTHER98765" in failure and TEAM in failure


def test_expired_profile(setup):
    """MAS-44."""
    setup["profile_days"] = -3
    code, output = setup["run"]()
    expired = (NOW + dt.timedelta(days=-3)).strftime("%Y-%m-%d")
    assert code == 1
    [failure] = _failures(output)
    assert "provisioning profile" in failure and expired in failure
    assert f"expires: provisioning profile {expired}" in output


def test_expired_certificate(setup):
    """MAS-44 for a certificate."""
    setup["installer_days"] = -1
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "Mac Installer Distribution certificate" in failure


@pytest.mark.parametrize("status", [401, 403])
def test_api_key_refused(setup, status):
    """MAS-45."""
    setup["answer"] = AppStoreConnectError(status, "GET /v1/apps: NOT_AUTHORIZED")
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "API key was refused" in failure


def test_other_app_store_connect_error(setup):
    setup["answer"] = AppStoreConnectError(500, "GET /v1/apps: server error")
    code, output = setup["run"]()
    assert code == 1
    assert _failures(output) == ["FAIL: App Store Connect answered HTTP 500"]


def test_no_app_record(setup):
    """MAS-46."""
    setup["answer"] = None
    code, output = setup["run"]()
    assert code == 1
    [failure] = _failures(output)
    assert "create the app record first" in failure


def test_everything_matches(setup):
    """MAS-47."""
    code, output = setup["run"]()
    assert code == 0, output
    assert _failures(output) == []
    lines = output.splitlines()
    assert all(line.startswith(("ok: ", "expires: ")) for line in lines)
    expiries = [line for line in lines if line.startswith("expires: ")]
    assert [line.rsplit(" ", 1)[0] for line in expiries] == [
        "expires: Apple Distribution certificate",
        "expires: Mac Installer Distribution certificate",
        "expires: provisioning profile",
    ]
    assert expiries[0].endswith((NOW + dt.timedelta(days=365)).strftime("%Y-%m-%d"))
    assert _Store.created == [("KEY123", "issuer-uuid", P8_TEXT.encode())]


def test_passwords_stay_private(setup):
    """MAS-48."""
    code, output = setup["run"]()
    assert code == 0
    prompts = setup["prompts"]
    assert len(prompts) == 2
    assert "Apple Distribution" in prompts[0] and "Mac Installer Distribution" in prompts[1]
    for secret in (DIST_PASSWORD, INSTALLER_PASSWORD, "not-a-real-key", "token.never.printed"):
        assert secret not in output


def test_wrong_password(setup, monkeypatch, tmp_path):
    """A wrong .p12 password is reported without echoing it."""
    _p12(tmp_path / "dist.p12", DIST_CN, "right")
    lines = []
    monkeypatch.setattr(appstore_check, "AppStoreConnect", _Store)
    code = appstore_check.main([
        "--dist-p12", str(tmp_path / "dist.p12"), "--installer-p12", str(tmp_path / "dist.p12"),
        "--profile", str(tmp_path / "x"), "--api-key-p8", str(tmp_path / "x"),
        "--key-id", "K", "--issuer-id", "I",
    ], getpass=lambda prompt: "wrong-secret", out=lines.append)
    assert code == 1
    assert len(lines) == 1 and lines[0].startswith("FAIL: ") and "dist.p12" in lines[0]
    assert "wrong-secret" not in lines[0]


# Developer ID Application certificate (mac-download capability): DMG-18..21, DMG-25, DMG-29.

DEVID_CN = f"Developer ID Application: Red ({TEAM})"
DEVID_PASSWORD = "devid-pass-3"


class _NoStore:
    """App Store Connect must not be contacted when only the Developer ID certificate is checked."""

    def __init__(self, *args, **kwargs):
        raise AssertionError("App Store Connect was contacted")


def _devid_p12(path, common_name=DEVID_CN, *, with_key=True, days=365):
    key, certificate = _certificate(common_name, days=days)
    path.write_bytes(pkcs12.serialize_key_and_certificates(
        b"devid", key if with_key else None, certificate, None,
        BestAvailableEncryption(DEVID_PASSWORD.encode())))


def _check_devid(monkeypatch, argv, passwords=(DEVID_PASSWORD,)):
    prompts, lines = [], []
    answers = iter(passwords)
    monkeypatch.setattr(appstore_check, "AppStoreConnect", _NoStore)
    monkeypatch.setattr(appstore_check, "decode_profile", lambda path, run=None: pytest.fail("profile read"))

    def getpass(prompt):
        prompts.append(prompt)
        return next(answers)

    code = appstore_check.main(argv, getpass=getpass, out=lines.append)
    return code, lines, prompts


def _devid_args(tmp_path):
    return ["--developer-id-p12", str(tmp_path / "developer-id.p12")]


def test_developer_id_alone(monkeypatch, tmp_path):
    """DMG-21: the certificate alone is checked (type, private key, expiry) without any App
    Store file or App Store Connect."""
    _devid_p12(tmp_path / "developer-id.p12")
    code, lines, prompts = _check_devid(monkeypatch, _devid_args(tmp_path))
    assert code == 0, lines
    assert len(prompts) == 1 and "Developer ID Application" in prompts[0]
    assert len([line for line in lines if line.startswith("ok: ")]) == 3
    assert [line for line in lines if not line.startswith("ok: ")] == [
        f"expires: Developer ID Application certificate {NOW + dt.timedelta(days=365):%Y-%m-%d}"]


def test_developer_id_wrong_type(monkeypatch, tmp_path):
    """DMG-18: an Apple Distribution certificate given as the Developer ID certificate."""
    _devid_p12(tmp_path / "developer-id.p12", DIST_CN)
    code, lines, _ = _check_devid(monkeypatch, _devid_args(tmp_path))
    assert code == 1
    [failure] = _failures("\n".join(lines))
    assert "Apple Distribution" in failure and "Developer ID Application" in failure


def test_developer_id_wrong_password(monkeypatch, tmp_path):
    """DMG-19: a password that doesn't open the .p12 is reported without echoing it."""
    _devid_p12(tmp_path / "developer-id.p12")
    code, lines, _ = _check_devid(monkeypatch, _devid_args(tmp_path), passwords=["wrong-secret"])
    assert code == 1
    assert len(lines) == 1 and lines[0].startswith("FAIL: ") and "developer-id.p12" in lines[0]
    assert "wrong-secret" not in lines[0]


def test_developer_id_expired(monkeypatch, tmp_path):
    """DMG-20: an expired certificate fails, with its expiry date."""
    _devid_p12(tmp_path / "developer-id.p12", days=-1)
    code, lines, _ = _check_devid(monkeypatch, _devid_args(tmp_path))
    assert code == 1
    expired = f"{NOW - dt.timedelta(days=1):%Y-%m-%d}"
    [failure] = _failures("\n".join(lines))
    assert expired in failure
    assert f"expires: Developer ID Application certificate {expired}" in lines


def test_developer_id_without_private_key(monkeypatch, tmp_path):
    """DMG-29: a .p12 exported without its private key can't sign, so it fails."""
    _devid_p12(tmp_path / "developer-id.p12", with_key=False)
    code, lines, _ = _check_devid(monkeypatch, _devid_args(tmp_path))
    assert code == 1
    [failure] = _failures("\n".join(lines))
    assert "no private key" in failure


def test_some_app_store_files(monkeypatch, tmp_path):
    """DMG-25: some App Store files but not all → the missing ones are named and nothing is
    checked or asked."""
    _devid_p12(tmp_path / "developer-id.p12")
    (tmp_path / "ChatterSyn.provisionprofile").write_bytes(b"signed profile")
    argv = [*_devid_args(tmp_path), "--profile", str(tmp_path / "ChatterSyn.provisionprofile")]
    code, lines, prompts = _check_devid(monkeypatch, argv)
    assert code == 1
    assert prompts == []
    assert len(lines) == 1 and lines[0].startswith("FAIL: ")
    for option in ("--dist-p12", "--installer-p12", "--api-key-p8", "--key-id", "--issuer-id"):
        assert option in lines[0], option
    assert "--profile" not in lines[0]


def test_nothing_to_check(monkeypatch, capsys):
    """Neither the App Store files nor the Developer ID certificate: a usage error that says
    what to give."""
    with pytest.raises(SystemExit) as exit_info:
        _check_devid(monkeypatch, [])
    assert exit_info.value.code == 2
    assert "give the App Store files, --developer-id-p12, or both" in capsys.readouterr().err


def test_app_store_and_developer_id(setup, tmp_path):
    """DMG-21 with every App Store file: all of it is checked, the Developer ID password is
    asked last, and its expiry date follows the App Store ones."""
    _devid_p12(tmp_path / "developer-id.p12")
    setup["extra_args"] = _devid_args(tmp_path)
    setup["extra_passwords"] = [DEVID_PASSWORD]
    code, output = setup["run"]()
    assert code == 0, output
    assert _failures(output) == []
    prompts = setup["prompts"]
    assert len(prompts) == 3 and "Developer ID Application" in prompts[2]
    expiries = [line.rsplit(" ", 1)[0] for line in output.splitlines() if line.startswith("expires: ")]
    assert expiries == [
        "expires: Apple Distribution certificate",
        "expires: Mac Installer Distribution certificate",
        "expires: provisioning profile",
        "expires: Developer ID Application certificate",
    ]
    assert DEVID_PASSWORD not in output
