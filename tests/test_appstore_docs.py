"""The Mac App Store setup checklist, docs/app-store-setup.md (app-store capability):
MAS-35..40. The checklist has four parts (## headings), each a list of steps (###
headings), in the spec's order."""

from __future__ import annotations

import re
from pathlib import Path

from appstore_ci import APPLE_SECRETS

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "app-store-setup.md"
CHECKER_OPTIONS = ("--dist-p12", "--installer-p12", "--profile", "--api-key-p8", "--key-id", "--issuer-id")
PARTS = ("At Apple", "From GitHub to TestFlight", "App Review", "After approval")


def _parts() -> list[str]:
    return re.split(r"^## ", DOC.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]


def _part(name: str) -> str:
    return next(part for part in _parts() if part.startswith(name))


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _steps(part: str) -> list[str]:
    return re.split(r"^### ", part, flags=re.MULTILINE)[1:]


def test_parts_in_order():
    """The four parts of the spec, in its order."""
    headings = [part.splitlines()[0] for part in _parts()]
    assert len(headings) == 4
    assert all(heading.startswith(name) for heading, name in zip(headings, PARTS, strict=True))


def test_steps_at_apple_in_order():
    """MAS-35."""
    steps = _steps(_part("At Apple"))
    titles = [step.splitlines()[0] for step in steps]
    for title, subject in zip(titles, ("App ID", "Apple Distribution", "Mac Installer Distribution",
                                       "provisioning profile", "app record", "API key"), strict=True):
        assert subject in title, (title, subject)
    for step in steps:
        assert re.search(r"https://(developer|appstoreconnect)\.apple\.com", step), step.splitlines()[0]
    app_id, *_, record, key = steps
    assert "net.redcyberdragon.ChatterSyn" in app_id
    assert "English (U.S.)" in record and "SKU" in record and "ChatterSyn" in record
    assert "App Manager" in key
    # the steps end with every file and value the setup checker asks for
    assert all(option in _part("At Apple") for option in CHECKER_OPTIONS)


def test_github_to_testflight():
    """MAS-36."""
    check, secrets, listing, testflight = _steps(_part("From GitHub to TestFlight"))
    assert "scripts/appstore_check.py" in check
    for option in CHECKER_OPTIONS:
        assert option in check, option
    for name in APPLE_SECRETS:
        assert name in secrets, name
    assert "packaging/appstore/" in listing
    assert "TestFlight" in testflight.splitlines()[0] and "Internal Testing" in testflight


def test_app_review_steps():
    """MAS-37."""
    twitch, key, recording, information, submit = _steps(_part("App Review"))
    assert "Twitch account" in twitch.splitlines()[0]
    key = _flat(key)
    assert "own Google Cloud project" in key and "Restrict key" in key and "YouTube Data API" in key
    assert "screen recording" in recording.splitlines()[0]
    assert "App Review Information" in information.splitlines()[0]
    assert "go only in App Review Information" in _flat(information)
    assert "Submit for Review" in submit.splitlines()[0] and "chat-safety" in submit


def test_after_approval_and_upkeep():
    """MAS-38, MAS-39."""
    part = _part("After approval")
    assert "```" in part  # the README and site text, ready to paste
    assert "until the built-in YouTube sign-in ships" in _flat(part)
    renewal = next(step for step in _steps(part) if "renew" in step.splitlines()[0].lower())
    for secret in ("APPSTORE_DIST_CERT_P12", "APPSTORE_DIST_CERT_PASSWORD", "APPSTORE_INSTALLER_CERT_P12",
                   "APPSTORE_INSTALLER_CERT_PASSWORD", "APPSTORE_PROFILE"):
        assert secret in renewal, secret
    assert "appstore_check.py" in renewal
    assert "ITSAppUsesNonExemptEncryption" in part
    assert "https://www.bis.gov/" in part and "self-classification report" in _flat(part)


def test_install_text():
    """MAS-40: the README block and the site block both say it."""
    blocks = re.findall(r"```(markdown|html)\n(.*?)```", _part("After approval"), flags=re.DOTALL)
    assert [kind for kind, _ in blocks] == ["markdown", "html"]
    for _, block in blocks:
        assert -1 < block.find("Mac App Store") < block.find("Homebrew")
        block = _flat(block)
        assert "install either the Mac App Store version or the Homebrew version, not both" in block
        assert "brew uninstall --cask chattersyn" in block
        assert "sign in again in the App Store version" in block
