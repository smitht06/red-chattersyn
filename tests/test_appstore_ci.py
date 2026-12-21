"""App Store CI (app-store capability): What's New from the release notes block and
preparing the App Store version through the App Store Connect API (MAS-22..31)."""

from __future__ import annotations

import base64
import json
from dataclasses import replace

import appstore_ci
import httpx
import pytest
from appstore_bundle import BUNDLE_ID
from appstore_ci import (
    APPLE_SECRETS,
    EDITABLE,
    RELEASED,
    AppStoreConnect,
    AppStoreConnectError,
    Version,
    missing_secrets,
    notice,
    prepare_version,
    whats_new,
)
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from update_readme_release import END, START

NOTES = "New\n• Edit your YouTube stream: change the title"


def _readme(block: str) -> str:
    return f"# ChatterSyn\n\nIntro.\n\n{START}\n{block}\n{END}\n"


def test_plain_text():
    """MAS-28."""
    block = (
        "## Latest release: v0.10.17 (2026-12-20)\n"
        "\n"
        "### New\n"
        "- **Edit your YouTube stream:** change the title\n"
        "  - item\n"
        "- Run `uv sync`, then read [the docs](https://x) for more.\n"
        "\n"
        "Older releases and downloads: [GitHub Releases](https://github.com/smitht06/red-chattersyn/releases).\n"
    )
    assert whats_new(_readme(block)) == (
        "New\n"
        "• Edit your YouTube stream: change the title\n"
        "  • item\n"
        "• Run uv sync, then read the docs for more."
    )


def test_kofi_lines_dropped():
    """MAS-29."""
    block = (
        "### New\n"
        "- Keep this line\n"
        "- Support ChatterSyn on Ko-fi\n"
        "- Tip at ko-fi.com/redcyberdragon\n"
        "- KO-FI is great\n"
        "- The Kofi link moved\n"
        "- And this one\n"
    )
    assert whats_new(_readme(block)) == "New\n• Keep this line\n• And this one"


def test_long_notes_cut_on_whole_lines():
    """MAS-30: 5,000 characters of notes keep the leading whole lines that fit in 4,000,
    newlines counted; a line that ends exactly at 4,000 is kept."""
    lines = ["a" * 10] + [f"{n:09d}" for n in range(1, 500)]  # 10 + 499 × (1 + 9) = 5,000
    assert len("\n".join(lines)) == 5000
    result = whats_new(_readme("\n".join(lines)))
    assert len(result) == 4000
    assert result == "\n".join(lines[:400])


def test_blank_lines_collapse():
    """MAS-28: dropped lines leave no runs of blank lines behind."""
    block = "## Latest release: v1 (x)\n\n\n\n### New\n- one\n\n\n\n### Fixed\n- two\n"
    assert whats_new(_readme(block)) == "New\n• one\n\nFixed\n• two"


@pytest.mark.parametrize("readme", ["# no markers\n", f"{START}\n- only a start\n"])
def test_missing_markers(readme):
    """MAS-28: no release notes block is an error, never an empty What's New."""
    with pytest.raises(ValueError):
        whats_new(readme)


class FakeStore:
    """App Store Connect in memory. Any write to a version whose state isn't in EDITABLE
    fails the test, and so does What's New before a first release (Apple answers 409)."""

    def __init__(self, versions, builds=(("b1", "VALID"),)):
        self.listed = list(versions)
        self.builds = list(builds)  # successive answers of build(); the last one repeats
        self.build_queries = []
        self.writes = []

    def app_id(self, bundle_id):
        assert bundle_id == BUNDLE_ID
        return "app1"

    def build(self, app_id, version, build_number):
        self.build_queries.append((app_id, version, build_number))
        return self.builds.pop(0) if len(self.builds) > 1 else self.builds[0]

    def versions(self, app_id):
        assert app_id == "app1"
        return list(self.listed)

    def _editable(self, version_id):
        version = next(v for v in self.listed if v.id == version_id)
        assert version.state in EDITABLE, f"write to {version.version_string} ({version.state})"
        return version

    def create_version(self, app_id, version):
        assert all(v.state in RELEASED for v in self.listed), "a version is already open"
        self.listed.append(Version("new", version, "PREPARE_FOR_SUBMISSION"))
        self.writes.append(("create", version))
        return "new"

    def rename_version(self, version_id, version):
        old = self._editable(version_id)
        self.listed[self.listed.index(old)] = replace(old, version_string=version)
        self.writes.append(("rename", version_id, version))

    def attach_build(self, version_id, build_id):
        self._editable(version_id)
        self.writes.append(("attach", version_id, build_id))

    def set_whats_new(self, version_id, text):
        self._editable(version_id)
        assert any(v.state in RELEASED for v in self.listed), "409: What's New before a first release"
        self.writes.append(("whats_new", version_id, text))


def _prepare(store, version, **kwargs):
    return prepare_version(store, bundle_id=BUNDLE_ID, version=version, build_number="512.1",
                           notes=NOTES, **kwargs)


FIRST_WHATS_NEW = ("What's New", "Left empty: no version has been released on the App Store yet")


def test_first_release_renames_open_1_0():
    """MAS-22."""
    store = FakeStore([Version("v1", "1.0", "PREPARE_FOR_SUBMISSION")])
    notices = _prepare(store, "0.10.17")
    assert store.build_queries == [("app1", "0.10.17", "512.1")]
    assert store.writes == [("rename", "v1", "0.10.17"), ("attach", "v1", "b1")]
    assert notices == [("App Store version", "Prepared 0.10.17"), FIRST_WHATS_NEW]


def test_unsent_version_renamed():
    """MAS-23."""
    store = FakeStore([Version("v1", "0.10.17", "PREPARE_FOR_SUBMISSION")])
    notices = _prepare(store, "0.10.18")
    assert store.writes == [("rename", "v1", "0.10.18"), ("attach", "v1", "b1")]
    assert ("App Store version", "Prepared 0.10.18") in notices


def test_rejected_version_reused():
    """MAS-24."""
    store = FakeStore([Version("v0", "0.10.17", "READY_FOR_DISTRIBUTION"),
                       Version("v1", "0.10.18", "REJECTED")])
    notices = _prepare(store, "0.10.19")
    assert store.writes == [("rename", "v1", "0.10.19"), ("attach", "v1", "b1"),
                            ("whats_new", "v1", NOTES)]
    assert notices == [("App Store version", "Prepared 0.10.19")]


def test_same_number_not_renamed():
    """MAS-23: an open version that already has the number is only given the build."""
    store = FakeStore([Version("v1", "0.10.17", "DEVELOPER_REJECTED")])
    _prepare(store, "0.10.17")
    assert store.writes == [("attach", "v1", "b1")]


def test_new_version_after_release():
    """MAS-25."""
    store = FakeStore([Version("v1", "0.10.17", "READY_FOR_DISTRIBUTION")])
    notices = _prepare(store, "0.10.18")
    assert store.writes == [("create", "0.10.18"), ("attach", "new", "b1"),
                            ("whats_new", "new", NOTES)]
    assert notices == [("App Store version", "Prepared 0.10.18")]


def test_in_review_leaves_notice():
    """MAS-26."""
    store = FakeStore([Version("v0", "0.10.16", "READY_FOR_DISTRIBUTION"),
                       Version("v1", "0.10.17", "WAITING_FOR_REVIEW")])
    assert _prepare(store, "0.10.18") == [
        ("App Store version", "Not prepared: 0.10.17 is waiting for review")]
    assert store.writes == []


@pytest.mark.parametrize("state", ["IN_REVIEW", "PENDING_DEVELOPER_RELEASE", "ACCEPTED"])
def test_in_flight_states_leave_notice(state):
    """MAS-26: in review, or approved but not yet released."""
    store = FakeStore([Version("v1", "0.10.17", state)])
    [(title, message)] = _prepare(store, "0.10.18")
    assert title == "App Store version" and message.startswith("Not prepared: 0.10.17 is ")
    assert store.writes == []


def test_unknown_state_leaves_notice():
    """Review Focus 1: a state Apple adds later is never written to."""
    store = FakeStore([Version("v1", "0.10.17", "SOME_NEW_STATE")])
    assert _prepare(store, "0.10.18") == [
        ("App Store version", "Not prepared: 0.10.17 is some new state")]
    assert store.writes == []


def test_slow_processing():
    """MAS-27."""
    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    store = FakeStore([Version("v1", "1.0", "PREPARE_FOR_SUBMISSION")],
                      builds=[None, ("b1", "PROCESSING")])
    notices = _prepare(store, "0.10.17", sleep=sleep, clock=lambda: now[0])
    assert notices == [("App Store version",
                        "Not prepared: Apple hasn't processed build 512.1 after 60 minutes")]
    assert store.writes == []
    assert set(sleeps) == {60.0} and 3600.0 <= now[0] <= 3660.0


def test_processed_after_waiting():
    """MAS-22: CI waits while the build is missing or processing, then prepares."""
    now = [0.0]
    store = FakeStore([Version("v1", "1.0", "PREPARE_FOR_SUBMISSION")],
                      builds=[None, ("b1", "PROCESSING"), ("b1", "VALID")])
    notices = _prepare(store, "0.10.17", sleep=lambda s: now.__setitem__(0, now[0] + s),
                       clock=lambda: now[0])
    assert ("App Store version", "Prepared 0.10.17") in notices
    assert len(store.build_queries) == 3


@pytest.mark.parametrize("state", ["FAILED", "INVALID"])
def test_failed_processing_raises(state):
    """A build Apple refused fails the job instead of leaving a notice."""
    store = FakeStore([Version("v1", "1.0", "PREPARE_FOR_SUBMISSION")], builds=[("b1", state)])
    with pytest.raises(AppStoreConnectError):
        _prepare(store, "0.10.17")
    assert store.writes == []


def test_whats_new_empty_before_first_release():
    """MAS-31."""
    store = FakeStore([Version("v1", "0.10.17", "REJECTED")])
    notices = _prepare(store, "0.10.18")
    assert not any(write[0] == "whats_new" for write in store.writes)
    assert FIRST_WHATS_NEW in notices


def test_notice_line():
    """Notices are GitHub Actions workflow commands, escaped."""
    assert notice("App Store version", "Prepared 0.10.17") == (
        "::notice title=App Store version::Prepared 0.10.17")
    assert notice("a,b: c", "50%\nnext") == "::notice title=a%2Cb%3A c::50%25%0Anext"


API = "https://api.appstoreconnect.apple.com"
NOW = 1_700_000_000.0


@pytest.fixture(scope="module")
def p8():
    """A fresh P-256 key and its .p8 text (PKCS#8 PEM), as App Store Connect issues."""
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    return key, pem


def _unb64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


class _Api:
    """httpx.MockTransport handler: records requests, answers from `routes`."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.routes.get((request.method, request.url.path), (204, None))
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status)

    def body(self, index: int) -> dict:
        return json.loads(self.requests[index].content)


def _connect(p8, api, clock=lambda: NOW):
    client = httpx.Client(transport=httpx.MockTransport(api))
    return AppStoreConnect("KEY123", "issuer-uuid", p8[1], client=client, clock=clock)


def test_token_is_es256(p8):
    """ES256 JWT for the App Store Connect API: kid, iss, aud, exp at most 20 minutes."""
    store = AppStoreConnect("KEY123", "issuer-uuid", p8[1], clock=lambda: NOW)
    head, body, signature = store.token().split(".")
    assert json.loads(_unb64(head)) == {"alg": "ES256", "kid": "KEY123", "typ": "JWT"}
    payload = json.loads(_unb64(body))
    assert payload["iss"] == "issuer-uuid"
    assert payload["aud"] == "appstoreconnect-v1"
    assert payload["iat"] == int(NOW)
    assert payload["iat"] < payload["exp"] <= payload["iat"] + 1200
    raw = _unb64(signature)
    assert len(raw) == 64  # raw r‖s, not DER
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    p8[0].public_key().verify(der, f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))


def test_token_renewed_after_15_minutes(p8):
    """The token is reused, then renewed after 15 minutes (it expires after 20)."""
    now = [NOW]
    store = AppStoreConnect("KEY123", "issuer-uuid", p8[1], clock=lambda: now[0])
    first = store.token()
    now[0] += 14 * 60
    assert store.token() == first
    now[0] += 60
    renewed = store.token()
    assert renewed != first
    assert json.loads(_unb64(renewed.split(".")[1]))["iat"] == int(now[0])


def test_requests_carry_the_token(p8):
    api = _Api({("GET", "/v1/apps"): (200, {"data": [{"id": "app1", "type": "apps"}]})})
    store = _connect(p8, api)
    assert store.app_id("net.redcyberdragon.ChatterSyn") == "app1"
    assert api.requests[0].headers["Authorization"] == f"Bearer {store.token()}"


def test_reads_app_build_and_versions(p8):
    """app_id, build and versions query App Store Connect as the plan says."""
    api = _Api({
        ("GET", "/v1/apps"): (200, {"data": [{"id": "app1"}]}),
        ("GET", "/v1/builds"): (200, {"data": [{"id": "b1", "attributes": {"processingState": "VALID"}}]}),
        ("GET", "/v1/apps/app1/appStoreVersions"): (200, {"data": [
            {"id": "v1", "attributes": {"versionString": "1.0", "appVersionState": "PREPARE_FOR_SUBMISSION"}},
        ]}),
    })
    store = _connect(p8, api)
    assert store.app_id(BUNDLE_ID) == "app1"
    assert store.build("app1", "0.10.17", "512.1") == ("b1", "VALID")
    assert store.versions("app1") == [Version("v1", "1.0", "PREPARE_FOR_SUBMISSION")]
    apps, builds, versions = (request.url for request in api.requests)
    assert apps.params["filter[bundleId]"] == BUNDLE_ID
    assert builds.params["filter[app]"] == "app1"
    assert builds.params["filter[version]"] == "512.1"
    assert builds.params["filter[preReleaseVersion.version]"] == "0.10.17"
    assert versions.params["filter[platform]"] == "MAC_OS" and versions.params["limit"] == "200"


def test_missing_app_and_build(p8):
    api = _Api({("GET", "/v1/apps"): (200, {"data": []}), ("GET", "/v1/builds"): (200, {"data": []})})
    store = _connect(p8, api)
    assert store.app_id(BUNDLE_ID) is None
    assert store.build("app1", "0.10.17", "512.1") is None


def test_rename_patches_version_string(p8):
    api = _Api()
    _connect(p8, api).rename_version("v1", "0.10.18")
    request = api.requests[0]
    assert (request.method, str(request.url)) == ("PATCH", f"{API}/v1/appStoreVersions/v1")
    assert api.body(0) == {"data": {"type": "appStoreVersions", "id": "v1",
                                    "attributes": {"versionString": "0.10.18"}}}


def test_create_version_body(p8):
    api = _Api({("POST", "/v1/appStoreVersions"): (201, {"data": {"id": "v9", "type": "appStoreVersions"}})})
    assert _connect(p8, api).create_version("app1", "0.10.18") == "v9"
    assert str(api.requests[0].url) == f"{API}/v1/appStoreVersions"
    assert api.body(0) == {"data": {
        "type": "appStoreVersions",
        "attributes": {"platform": "MAC_OS", "versionString": "0.10.18"},
        "relationships": {"app": {"data": {"type": "apps", "id": "app1"}}},
    }}


def test_attach_build(p8):
    api = _Api()
    _connect(p8, api).attach_build("v1", "b1")
    request = api.requests[0]
    assert (request.method, str(request.url)) == ("PATCH", f"{API}/v1/appStoreVersions/v1/relationships/build")
    assert api.body(0) == {"data": {"type": "builds", "id": "b1"}}


def test_set_whats_new_en_us(p8):
    api = _Api({("GET", "/v1/appStoreVersions/v1/appStoreVersionLocalizations"): (200, {"data": [
        {"id": "loc-de", "attributes": {"locale": "de-DE"}},
        {"id": "loc-en", "attributes": {"locale": "en-US"}},
    ]})})
    _connect(p8, api).set_whats_new("v1", NOTES)
    get, patch = api.requests
    assert get.method == "GET"
    assert (patch.method, str(patch.url)) == ("PATCH", f"{API}/v1/appStoreVersionLocalizations/loc-en")
    assert api.body(1) == {"data": {"type": "appStoreVersionLocalizations", "id": "loc-en",
                                    "attributes": {"whatsNew": NOTES}}}


def test_http_error_raises(p8):
    api = _Api({("PATCH", "/v1/appStoreVersions/v1"): (409, {"errors": [
        {"status": "409", "title": "Conflict", "detail": "whatsNew can't be edited"}]})})
    with pytest.raises(AppStoreConnectError) as error:
        _connect(p8, api).rename_version("v1", "0.10.18")
    assert error.value.status == 409
    assert "whatsNew can't be edited" in str(error.value)


KEY_VARIABLES = ("APPSTORE_API_KEY_P8", "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID")


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """prepare-version's arguments, with the key variables set and the store faked."""
    readme = tmp_path / "README.md"
    readme.write_text(_readme("## Latest release: v0.10.17 (x)\n\n### New\n- one\n"), encoding="utf-8")
    for name in KEY_VARIABLES:
        monkeypatch.setenv(name, f"secret-{name}")
    monkeypatch.setattr(appstore_ci, "AppStoreConnect", lambda *args, **kwargs: "store")
    return ["prepare-version", "--version", "0.10.17", "--build-number", "512.1", "--readme", str(readme)]


def test_cli_prints_one_notice_each(cli, monkeypatch, capsys):
    """MAS-22 / MAS-31: the job leaves one notice per line and succeeds."""
    seen = {}

    def prepare(store, **kwargs):
        seen.update(kwargs, store=store)
        return [("App Store version", "Prepared 0.10.17"), FIRST_WHATS_NEW]

    monkeypatch.setattr(appstore_ci, "prepare_version", prepare)
    assert appstore_ci.main(cli) == 0
    assert capsys.readouterr().out.splitlines() == [
        "::notice title=App Store version::Prepared 0.10.17",
        "::notice title=What's New::Left empty: no version has been released on the App Store yet",
    ]
    assert seen == {"store": "store", "bundle_id": BUNDLE_ID, "version": "0.10.17",
                    "build_number": "512.1", "notes": "New\n• one"}


def test_cli_fails_on_app_store_connect_error(cli, monkeypatch, capsys):
    def prepare(store, **kwargs):
        raise AppStoreConnectError(409, "PATCH /v1/appStoreVersions/v1: conflict")

    monkeypatch.setattr(appstore_ci, "prepare_version", prepare)
    assert appstore_ci.main(cli) == 1
    out = capsys.readouterr().out
    assert out.startswith("::error ") and "conflict" in out


def test_cli_needs_the_key(cli, monkeypatch, capsys):
    """Missing key variables are named; no key value is ever printed."""
    monkeypatch.delenv("APPSTORE_API_KEY_P8")
    monkeypatch.setattr(appstore_ci, "prepare_version", lambda *a, **k: pytest.fail("prepared"))
    assert appstore_ci.main(cli) == 1
    captured = capsys.readouterr()
    assert "APPSTORE_API_KEY_P8" in captured.err
    assert "secret-" not in captured.out + captured.err


def test_cli_whats_new(cli, capsys):
    assert appstore_ci.main(["whats-new", cli[-1]]) == 0
    assert capsys.readouterr().out == "New\n• one\n"


def test_missing_secrets_named():
    """MAS-21: the missing ones, in APPLE_SECRETS order."""
    assert len(APPLE_SECRETS) == 8
    env = {name: "x" for name in APPLE_SECRETS[::3]}  # 3 of 8 set
    assert len(env) == 3
    assert missing_secrets(env) == [name for name in APPLE_SECRETS if name not in env]
    assert missing_secrets({**env, APPLE_SECRETS[1]: ""}) == missing_secrets(env)


def test_check_secrets_output(tmp_path, monkeypatch, capsys):
    """MAS-21."""
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    for name in APPLE_SECRETS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APPSTORE_API_KEY_ID", "KEY123")
    assert appstore_ci.main(["check-secrets"]) == 0
    assert output.read_text() == "ready=false\n"
    [line] = capsys.readouterr().out.splitlines()
    assert line.startswith("::notice title=App Store skipped::Missing Apple secrets: APPSTORE_DIST_CERT_P12, ")
    assert "APPSTORE_API_KEY_ID" not in line and "KEY123" not in line


def test_all_secrets_ready(tmp_path, monkeypatch, capsys):
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    for name in APPLE_SECRETS:
        monkeypatch.setenv(name, f"value-of-{name}")
    assert appstore_ci.main(["check-secrets"]) == 0
    assert output.read_text() == "ready=true\n"
    assert capsys.readouterr().out == ""


def _p12(path, common_name):
    """A .p12 file with password "pw"; returns its certificate."""
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = dt.datetime.now(dt.UTC)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                   .public_key(key.public_key()).serial_number(1).not_valid_before(now)
                   .not_valid_after(now + dt.timedelta(days=1)).sign(key, hashes.SHA256()))
    path.write_bytes(pkcs12.serialize_key_and_certificates(
        b"k", key, certificate, None, BestAvailableEncryption(b"pw")))
    return certificate


def test_cert_name(tmp_path, monkeypatch, capsys):
    """The workflow signs with the names of the certificates in the secrets."""
    p12 = tmp_path / "dist.p12"
    _p12(p12, "Apple Distribution: Red (TEAM123456)")
    monkeypatch.setenv("P12_PASSWORD", "pw")
    assert appstore_ci.main(["cert-name", str(p12)]) == 0
    assert capsys.readouterr().out == "Apple Distribution: Red (TEAM123456)\n"


def test_cert_der(tmp_path, monkeypatch):
    """The keychain step imports the installer certificate on its own: when both
    certificates share a private key, macOS 15 refuses the installer .p12's copy of it."""
    p12, cer = tmp_path / "installer.p12", tmp_path / "installer.cer"
    certificate = _p12(p12, "3rd Party Mac Developer Installer: Red (TEAM123456)")
    monkeypatch.setenv("P12_PASSWORD", "pw")
    assert appstore_ci.main(["cert-der", str(p12), str(cer)]) == 0
    assert cer.read_bytes() == certificate.public_bytes(serialization.Encoding.DER)


# -- the built-in YouTube key (app-store-view-only-and-fixes 7.1) ------------------------


def test_tag_without_key_fails_AVF_39(monkeypatch, capsys):
    monkeypatch.delenv("APPSTORE_YOUTUBE_API_KEY", raising=False)
    assert appstore_ci.main(["youtube-key", "--would-upload", "yes"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("::notice") and "APPSTORE_YOUTUBE_API_KEY" in out


def test_push_without_key_notice_AVF_40(monkeypatch, capsys):
    monkeypatch.setenv("APPSTORE_YOUTUBE_API_KEY", "")
    assert appstore_ci.main(["youtube-key", "--would-upload", "no"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("::notice") and "APPSTORE_YOUTUBE_API_KEY" in out


def test_key_set_passes_quietly(monkeypatch, capsys):
    monkeypatch.setenv("APPSTORE_YOUTUBE_API_KEY", "AIzaSECRET")
    assert appstore_ci.main(["youtube-key", "--would-upload", "yes"]) == 0
    assert "AIzaSECRET" not in capsys.readouterr().out


def test_error_line_whole_AVF_42(cli, monkeypatch, capsys):
    """AVF-42: a two-line refusal with "100%" arrives as one whole ::error line."""
    def prepare(store, **kwargs):
        raise AppStoreConnectError(409, "first line\nsecond: 100% used")

    monkeypatch.setattr(appstore_ci, "prepare_version", prepare)
    assert appstore_ci.main(cli) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith("::error ")
    assert "first line%0Asecond: 100%25 used" in lines[0]


# -- What's New leaves out other platforms (7.3) ----------------------------------------


def test_other_platforms_left_out_AVF_57():
    block = ("## Latest release: v0.10.18 (2026-12-20)\n\n### New\n"
             "- **Signed Mac app:** the DMG and Homebrew install a signed app\n"
             "- **Flatpak:** a new bundle\n- **APT:** faster index\n"
             "- **Windows zip:** smaller\n- **Linux tarball:** fixed\n"
             "- **Package:** chattersyn.deb now ships icons\n"
             "- **Pins:** banner fixed\n")
    text = whats_new(_readme(block))
    assert text == "New\n• Pins: banner fixed"


def test_platform_words_only_as_written_AVF_126():
    block = ("### Fixed\n- **Pop-out chat windows:** keep their size after a screen capture\n"
             "- **Aptly named:** the apt-style windowsill linuxy dmgs stay\n")
    text = whats_new(_readme(block))
    assert "• Pop-out chat windows: keep their size after a screen capture" in text
    assert "• Aptly named: the apt-style windowsill linuxy dmgs stay" in text


def test_heading_left_empty_is_dropped():
    """A section whose every line named another platform loses its heading too."""
    block = ("### New\n- **Pins:** banner fixed\n\n### Fixed\n"
             "- **Twitch chat on Mac:** in the Homebrew and DMG versions, fixed\n")
    assert whats_new(_readme(block)) == "New\n• Pins: banner fixed"


def test_parent_heading_with_filled_subsections_kept():
    block = "## Highlights\n### New\n- **Pins:** fixed\n### Fixed\n- **DMG:** signed\n"
    assert whats_new(_readme(block)) == "Highlights\nNew\n• Pins: fixed"
