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
    """MAS-55: YouTube chats are read without signing in, within a shared daily limit an
    own API key avoids; sending, moderating and editing need an own Google Cloud client."""
    description = re.sub(r"\s+", " ", _listing()["description"])
    assert (
        "YouTube chats are read without signing in, within a daily limit shared by everyone "
        "who uses ChatterSyn from the App Store; your own YouTube Data API key avoids it. "
        "Sending messages, moderating and editing your stream on YouTube need your own Google "
        "Cloud client (Settings → Accounts)."
    ) in description
    for stale in ("coming in an update", "isn't in the App Store version", "later version",
                  "built-in Google sign-in"):
        assert stale not in description, stale


def test_youtube_lines_need_own_client_AVF_51():
    """AVF-51: every line about sending to both chats, moderating or editing the stream,
    or joining the user's own YouTube chat says YouTube needs the own Google Cloud client."""
    lines = [line for line in _listing()["description"].splitlines() if line.strip()]
    claims = ("sends to both", "send to both", "edited in place", "ban, timeout", "YouTube live chat as soon")
    found = [line for line in lines if any(claim in line for claim in claims)]
    assert len(found) == 5, found
    for line in found:
        assert "your own Google Cloud client" in line, line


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
    for phrase in ("without signing in", "App Review Information", "No account is needed",
                   "Hidden words", "read-write", "localhost", "3.1.1(a)"):
        assert phrase in notes, phrase
    assert "redirect back to the app (Twitch or an own Google client)" in notes
    for stale in ("Google demo account", "Data API key on the last line"):
        assert stale not in notes, stale


def test_review_notes_youtube_AVF_52():
    """AVF-52 / GSI-8: a 24/7 live stream to open, no account or key, no later version."""
    notes = re.sub(r"\s+", " ", NOTES.read_text(encoding="utf-8"))
    section = re.sub(r"\s+", " ", """YOUTUBE
    No account is needed: ChatterSyn reads public YouTube chats with its own API key.
    1. Choose File > New YouTube Tab and enter @LofiGirl (Lofi Girl's channel, live
    around the clock).
    2. The stream's live chat appears in the tab within a few seconds.
    Sending, moderating and editing a stream on YouTube need the user's own Google Cloud
    client (Settings > Accounts > Use Own Google Client…), which review doesn't need.""")
    assert section in notes
    assert "later version" not in notes


def test_review_notes_chat_safety_AVF_53():
    notes = re.sub(r"\s+", " ", NOTES.read_text(encoding="utf-8"))
    for phrase in ("agreement", "first launch", "Ignore", "blocks", "Report", "user card",
                   "Hidden words", "Settings > Safety", "Settings > About", "AutoMod"):
        assert phrase in notes, phrase
    assert ("It shows the terms agreement, the Twitch sign-in, a message sent to Twitch, a "
            "public YouTube chat read without signing in, and the user card's Ignore and "
            "Report.") in notes


def test_review_notes_hold_no_credentials():
    """MAS-58: one place, for the recording's link, alone on its line; no place for a
    Google account or a key, and no credentials."""
    notes = NOTES.read_text(encoding="utf-8")
    lines = [line.strip() for line in notes.splitlines() if line.strip()]
    assert re.findall(r"<[^<>\n]+>", notes) == ["<screen recording link>"]
    assert lines.count("<screen recording link>") == 1
    assert "App Review Information" in notes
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
