"""Every frozen build trusts certifi's CA file (packaging/rthook_tls.py).

PyInstaller bundles the build machine's OpenSSL, which looks for CA certificates in
that machine's folder: python.org's on CI's Mac, missing on users' Macs. websockets
(Twitch chat and EventSub) uses OpenSSL's default CA paths, so the Homebrew and DMG
apps failed every Twitch TLS handshake with CERTIFICATE_VERIFY_FAILED (v0.10.1 to
v0.10.18rc1). httpx and gRPC carry their own CA files. Until then only the App Store
build had this fix (packaging/appstore/rthook_app_store.py).
"""

import os
import runpy
import ssl
from pathlib import Path

import certifi

ROOT = Path(__file__).resolve().parent.parent
TLS_HOOK = ROOT / "packaging" / "rthook_tls.py"


def test_every_frozen_build_runs_the_tls_hook():
    """The spec's runtime hooks start with the TLS hook at the top level, outside
    `if APP_STORE`, so the Homebrew/DMG app, the Windows zip and the Linux builds get
    it too; Analysis is given that list."""
    spec = (ROOT / "chattersyn.spec").read_text(encoding="utf-8")
    assert '\nruntime_hooks = [str(ROOT / "packaging" / "rthook_tls.py")]\n' in spec
    assert "    runtime_hooks=runtime_hooks,\n" in spec
    assert TLS_HOOK.is_file()


def test_tls_hook_points_openssl_at_certifi(monkeypatch):
    """Without SSL_CERT_FILE, the hook points OpenSSL's default CA file at certifi's,
    which ships inside the bundle."""
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)  # restored afterwards
    assert TLS_HOOK.is_file(), "no TLS runtime hook"
    runpy.run_path(str(TLS_HOOK))
    assert os.environ["SSL_CERT_FILE"] == certifi.where()
    assert ssl.get_default_verify_paths().cafile == certifi.where()


def test_tls_hook_keeps_a_ca_file_the_user_set(monkeypatch, tmp_path):
    """A CA file the user or their system already chose (a company proxy's roots, or
    a distribution that sets SSL_CERT_FILE) stays: the hook only fills the gap."""
    own = tmp_path / "company-roots.pem"
    own.write_text(Path(certifi.where()).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("SSL_CERT_FILE", str(own))  # restored afterwards
    assert TLS_HOOK.is_file(), "no TLS runtime hook"
    runpy.run_path(str(TLS_HOOK))
    assert os.environ["SSL_CERT_FILE"] == str(own)
