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


def test_listing_step_gives_the_push():
    """ALP-19: the listing step gives the listing push's command, the preview before
    --apply, and the parts set by hand; the kit's README gives the command too."""
    listing = _flat(_steps(_part("From GitHub to TestFlight"))[2])
    assert "scripts/appstore_listing.py" in listing
    for option in ("--api-key-p8", "--key-id", "--issuer-id"):
        assert option in listing, option
    assert -1 < listing.find("preview") < listing.find("--apply")
    for by_hand in ("App Privacy", "price", "availability", "trader status"):
        assert by_hand in listing, by_hand
    readme = (ROOT / "packaging" / "appstore" / "README.md").read_text(encoding="utf-8")
    assert "scripts/appstore_listing.py" in readme and "--apply" in readme


def test_app_review_steps():
    """MAS-37, GSI-5, GSI-33, GSI-6: the Twitch account, the Google account, the key as
    the fallback, the recording with the YouTube sign-in, every answer of the listing
    push, and a first submission that waits for Google."""
    twitch, google, key, recording, information, submit = _steps(_part("App Review"))
    assert "Twitch account" in twitch.splitlines()[0]
    assert "Google account" in google.splitlines()[0]
    google = _flat(google)
    assert "YouTube channel" in google and "send a message" in google
    key = _flat(key)
    assert "own Google Cloud project" in key and "Restrict key" in key and "YouTube Data API" in key
    assert "fallback" in key
    assert "no built-in YouTube sign-in" not in key and "App Store version has no" not in key
    assert "screen recording" in recording.splitlines()[0]
    assert "YouTube sign-in" in _flat(recording) or "Connect YouTube Account" in _flat(recording)
    assert "App Review Information" in information.splitlines()[0]
    information = _flat(information)
    assert "go only in App Review Information" in information
    assert "appstore_listing.py" in information  # D7: the listing push enters them
    for answer in ("user name and password", "first name, last name, phone and email",
                   "Google review account's email and password", "YouTube API key",
                   "recording's link"):
        assert answer in information, answer
    assert "Submit for Review" in submit.splitlines()[0] and "chat-safety" in submit
    submit = _flat(submit)
    for condition in ("docs/google-verification.md", "docs/relay-rate-limit.md",
                      "stable release with the built-in Google sign-in"):
        assert condition in submit, condition


def test_api_key_stays_out_of_the_repository():
    """The commands give the API key's path outside the repository, as step 7 does, and
    git ignores .p8 keys: scripts/release.sh stages everything with git add -A."""
    readme = (ROOT / "packaging" / "appstore" / "README.md").read_text(encoding="utf-8")
    paths = re.findall(r"--api-key-p8 (\S+)", DOC.read_text(encoding="utf-8") + readme)
    assert len(paths) == 3 and all(path.startswith("~/") for path in paths), paths
    assert "*.p8" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_review_notes_values_stay_out_of_the_kit():
    """Step 14: the key and the link go into App Store Connect's notes; the repository's
    review-notes.md doesn't change."""
    information = _flat(_steps(_part("App Review"))[4])
    assert "which go into `packaging/appstore/review-notes.md`" not in information
    assert "The file in the repository doesn't change." in information


def test_changed_review_notes_need_the_answers_again():
    """GSI-33, step 15 and the kit's README: after review-notes.md changes, a run needs
    all four notes answers again to write the new notes."""
    information = _flat(_steps(_part("App Review"))[4])
    assert ("after `packaging/appstore/review-notes.md` changes, answer the Google review account's "
            "email and password, the YouTube API key and the recording's link again") in information
    readme = _flat((ROOT / "packaging" / "appstore" / "README.md").read_text(encoding="utf-8"))
    assert ("After `review-notes.md` changes, answer the Google review account's email and password, "
            "the YouTube API key and the recording's link again") in readme


def test_after_approval_and_upkeep():
    """MAS-38, MAS-39."""
    part = _part("After approval")
    assert "```" in part  # the README and site text, ready to paste
    keep = next(step for step in _steps(part) if step.splitlines()[0].startswith("18."))
    assert "Keep the review key and the Google review account" in keep.splitlines()[0]
    assert "every update" in _flat(keep)
    assert "until the built-in YouTube sign-in ships" not in _flat(part)
    renewal = next(step for step in _steps(part) if "renew" in step.splitlines()[0].lower())
    for secret in ("APPSTORE_DIST_CERT_P12", "APPSTORE_DIST_CERT_PASSWORD", "APPSTORE_INSTALLER_CERT_P12",
                   "APPSTORE_INSTALLER_CERT_PASSWORD", "APPSTORE_PROFILE"):
        assert secret in renewal, secret
    assert "appstore_check.py" in renewal
    assert "ITSAppUsesNonExemptEncryption" in part
    assert "https://www.bis.gov/" in part and "self-classification report" in _flat(part)


def test_install_text():
    """MAS-40, GSI-7: the README block and the site block both list the Mac App Store,
    then the DMG, then Homebrew, with the switching steps for both, and no YouTube note
    for the App Store version."""
    dmg = "https://github.com/smitht06/red-chattersyn/releases/latest/download/ChatterSyn.dmg"
    blocks = re.findall(r"```(markdown|html)\n(.*?)```", _part("After approval"), flags=re.DOTALL)
    assert [kind for kind, _ in blocks] == ["markdown", "html"]
    for _, block in blocks:
        assert -1 < block.find("Mac App Store") < block.find(dmg) < block.find("brew install --cask chattersyn")
        block = _flat(block)
        assert "install either the Mac App Store version or chattersyn.app" in block
        assert "brew uninstall --cask chattersyn" in block
        assert "chattersyn.app to the Trash" in block
        assert "sign in again in the App Store version" in block
        for stale in ("comes in an update", "For YouTube"):  # GSI-7
            assert stale not in block, stale
