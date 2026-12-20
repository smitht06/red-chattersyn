"""The App Store listing kit in packaging/appstore/ (app-store capability): MAS-49..58.
The developer enters listing.toml's values and review-notes.md in App Store Connect;
these tests keep them within what the spec and Apple's limits allow."""

from __future__ import annotations

import re
import struct
import tomllib
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "packaging" / "appstore"
LISTING = KIT / "listing.toml"
NOTES = KIT / "review-notes.md"
SCREENSHOTS = KIT / "screenshots"
SITE = "https://chattersyn.redcyberdragon.net"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
OTHER_NAMES = ("Twitch", "YouTube", "Google", "BTTV", "BetterTTV", "FrankerFaceZ", "FFZ", "7TV",
               "OBS", "Chatterino", "Streamlabs")
BRITISH = ("colour", "favourite", "licence", "customis", "organis", "behaviour", "centre")


def _listing() -> dict:
    with LISTING.open("rb") as file:
        return tomllib.load(file)


def _customer_text() -> dict[str, str]:
    """What customers read on the App Store page (MAS-54)."""
    listing = _listing()
    return {key: listing[key] for key in ("name", "subtitle", "description", "keywords")}


def _screenshots() -> list[Path]:
    return sorted(SCREENSHOTS.glob("*.png")) if SCREENSHOTS.is_dir() else []


def _png_size(path: Path) -> tuple[int, int]:
    """Width and height from the PNG's IHDR chunk."""
    head = path.read_bytes()[:24]
    assert head[:8] == PNG_SIGNATURE and head[12:16] == b"IHDR", path.name
    return struct.unpack(">II", head[16:24])


def test_listing_text():
    """MAS-49."""
    listing = _listing()
    assert listing["primary_language"] == "English (U.S.)"
    assert listing["name"] == "ChatterSyn"
    assert listing["subtitle"] == "Twitch and YouTube chat in one"
    assert listing["description"].strip() and listing["keywords"].strip()
    assert listing["primary_category"] == "Social Networking"
    assert listing["secondary_category"] == "Entertainment"
    assert listing["price"] == "Free"


def test_links_and_declarations():
    """MAS-50."""
    listing = _listing()
    assert listing["support_url"] == SITE
    assert listing["marketing_url"] == SITE
    assert listing["privacy_policy_url"] == f"{SITE}/privacy"
    assert listing["copyright"] == "2026 RedCyberDragon"
    assert listing["app_privacy"] == "Data Not Collected"
    assert listing["content_rights"].startswith("Yes")
    assert "third-party content" in listing["content_rights"]
    assert listing["availability"] == "All storefronts except China mainland"
    assert listing["trader"] == "Non-trader"


def test_screenshots():
    """MAS-51: three to ten screenshots, each 2880×1800."""
    shots = _screenshots()
    assert 3 <= len(shots) <= 10, [shot.name for shot in shots]
    for shot in shots:
        assert _png_size(shot) == (2880, 1800), shot.name


def test_limits():
    """MAS-52: Apple's limits; App Store Connect counts every character, newlines too."""
    listing = _listing()
    assert len(listing["name"]) <= 30
    assert len(listing["subtitle"]) <= 30
    assert len(listing["keywords"]) <= 100
    assert len(listing["description"]) <= 4000
    assert len(NOTES.read_text(encoding="utf-8")) <= 4000


def test_age_rating():
    """MAS-53: the answers that give 13+ (D23: answered like Twitch's app)."""
    mild = "Infrequent/Mild"
    assert _listing()["age_rating"] == {
        "user_generated_content": "Yes",
        "messaging_and_chat": "Yes",
        "social_media": "No",
        "unrestricted_web_access": "No",
        "advertising": "No",
        "profanity_or_crude_humor": mild,
        "mature_or_suggestive_themes": mild,
        "alcohol_tobacco_or_drug_references": mild,
        "cartoon_or_fantasy_violence": mild,
        "realistic_violence": mild,
        "every_other_content_question": "None",
        "expected_rating": "13+",
    }


def test_no_kofi_for_customers():
    """MAS-54: nothing customers see mentions Ko-fi (the screenshots' pictures are
    checked by eye: none shows Settings → About)."""
    kofi = re.compile(r"ko-?fi", re.IGNORECASE)
    for key, text in _customer_text().items():
        assert not kofi.search(text), key
    for shot in _screenshots():
        assert not kofi.search(shot.name), shot.name


def test_youtube_caveat():
    """MAS-55: the description says YouTube features share one daily limit that an own
    API key or Google Cloud project avoids; nothing says the sign-in is missing."""
    description = re.sub(r"\s+", " ", _listing()["description"])
    assert (
        "YouTube features share one daily limit across everyone who uses ChatterSyn's "
        "built-in Google sign-in. If you reach it, or use YouTube all day, add your own "
        "YouTube Data API key or your own Google Cloud project in Settings → Accounts."
    ) in description
    for stale in ("coming in an update", "isn't in the App Store version", "later version"):
        assert stale not in description, stale


def test_keywords_name_no_company():
    """MAS-56: no other company's or app's name among the keywords (guideline 2.3.7)."""
    keywords = _listing()["keywords"]
    for name in OTHER_NAMES:
        assert not re.search(rf"\b{re.escape(name)}\b", keywords, flags=re.IGNORECASE), name


def test_american_spelling():
    """The requirement of MAS-54..56 (what customers read): American spelling."""
    for key, text in _customer_text().items():
        for word in BRITISH:
            assert word not in text.lower(), (key, word)


def test_review_notes_explain():
    """MAS-57."""
    notes = re.sub(r"\s+", " ", NOTES.read_text(encoding="utf-8"))
    for phrase in ("without signing in", "App Review Information", "Google demo account",
                   "localhost", "3.1.1(a)"):
        assert phrase in notes, phrase


def test_review_notes_youtube_section():
    """GSI-8: the YouTube part gives the sign-in with the Google demo account and the
    step to send, names the key as the fallback, and says no later version."""
    notes = re.sub(r"\s+", " ", NOTES.read_text(encoding="utf-8"))
    section = re.sub(r"\s+", " ", """YOUTUBE
    The Google demo account's email and password are on the last lines of these notes.
    1. Choose File > Connect YouTube Account… and sign in with the Google demo account
    in the browser window that opens.
    2. Choose File > New YouTube Tab and enter the URL of any live YouTube stream.
    3. Type a message in the box at the bottom of the tab and press Return.
    If Google asks the demo account for a verification code, or ChatterSyn says the
    shared YouTube quota is used up, read public chats with the YouTube Data API key on
    the last line of these notes instead: open Settings > Accounts, paste it into "Data
    API key" under "YouTube: advanced", click OK, and do step 2.""")
    assert section in notes
    assert "later version" not in notes
    assert "redirect back to the app (Twitch or Google)" in notes
    assert ("It shows the Twitch sign-in, a message sent to Twitch, the YouTube sign-in "
            "and a YouTube chat read with the API key.") in notes


def test_review_notes_hold_no_credentials():
    """MAS-58: places for the recording's link, the Google account's email and password
    and the key, each alone on its line with the key last, and no credentials."""
    notes = NOTES.read_text(encoding="utf-8")
    lines = [line.strip() for line in notes.splitlines() if line.strip()]
    for placeholder in ("<screen recording link>", "<Google account email>",
                        "<Google account password>", "<YouTube API key>"):
        assert lines.count(placeholder) == 1, placeholder
        assert notes.count(placeholder) == 1, placeholder
    assert lines[-1] == "<YouTube API key>"
    assert not re.search(r"AIza[0-9A-Za-z_-]{35}", notes)
    for secret in ("password:", "oauth:", "-----BEGIN"):
        assert secret.lower() not in notes.lower(), secret


def test_readme_says_where_each_value_goes():
    """MAS-49, MAS-50: the kit's README names every value, with its place in App Store
    Connect."""
    readme = (KIT / "README.md").read_text(encoding="utf-8")
    listing = _listing()
    values = [key for key, value in listing.items() if not isinstance(value, dict)]
    for key in [*values, *listing["age_rating"]]:
        assert f"`{key}`" in readme, key
    assert "review-notes.md" in readme and "screenshots/" in readme
