"""The developer documents for Google's verification of the built-in sign-in and the
YouTube quota extension (google-verification capability): GSI-19..27, GSI-30."""

from __future__ import annotations

import re
from pathlib import Path

from chattersyn.services.youtube.auth import BUILTIN_CLIENT_ID

ROOT = Path(__file__).resolve().parent.parent
VERIFICATION = ROOT / "docs" / "google-verification.md"
QUOTA_REQUEST = ROOT / "docs" / "youtube-quota-extension.md"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
SECRETS = ("GOCSPX-", "AIza", "ya29.", "password:")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _steps() -> list[str]:
    """The checklist's steps (### headings), each with its heading line first."""
    return re.split(r"^### ", VERIFICATION.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]


def _step(number: int) -> str:
    step = _steps()[number - 1]
    assert step.startswith(f"{number}. "), step.splitlines()[0]
    return _flat(step)


def test_first_two_steps():
    """GSI-19: eight steps; the first checks the consent screen's publishing status, the
    second the domain in Search Console, each saying what to do for either answer."""
    assert len(_steps()) == 8
    status = _step(1)
    assert "publishing status" in status.lower()
    assert "Testing" in status and "In production" in status
    assert "Publish app" in status
    domain = _step(2)
    for name in ("Search Console", "Domain property", "redcyberdragon.net", "TXT", "Cloudflare"):
        assert name in domain, name
    assert "verified" in domain and "If it isn't" in domain


def test_publishing_status_meanings():
    """GSI-27: in Testing only test users sign in and their sign-ins end after 7 days; In
    production anyone can, behind "Google hasn't verified this app" and a 100-user cap
    until verification, which needs In production."""
    status = _step(1)
    for phrase in ("test users", "7 days", "Google hasn't verified this app", "100 users"):
        assert phrase in status, phrase
    assert "verification needs In production" in status or "needs the In production" in status


def test_branding_step():
    """GSI-24: the branding step gives every value, says to upload the consent-screen
    logo, and that a later logo change makes Google check the app again."""
    branding = _step(3)
    for value in ("ChatterSyn", "packaging/google-consent-logo.png",
                  "https://chattersyn.redcyberdragon.net", "https://chattersyn.redcyberdragon.net/privacy",
                  "https://chattersyn.redcyberdragon.net/terms", "redcyberdragon.net",
                  "support email", "developer contact email"):
        assert value in branding, value
    assert "checks the app again" in branding


def test_scope_justification():
    """GSI-21: the justification names youtube.force-ssl, each feature that needs it,
    and why youtube.readonly isn't enough."""
    scope = _step(4)
    for phrase in ("youtube.force-ssl", "live chat", "send", "moderat", "own stream",
                   "title", "category", "youtube.readonly"):
        assert phrase in scope, phrase


def test_demo_video_script():
    """GSI-22: the demo video starts at File → "Connect YouTube Account…", shows the
    consent screen in English with ChatterSyn's name and the client ID in the address
    bar, then each feature the justification names; it goes up as an unlisted video."""
    video = _step(5)
    for phrase in ("Connect YouTube Account…", "English", "ChatterSyn", "client ID",
                   "address bar", "unlisted"):
        assert phrase in video, phrase
    for feature in ("live chat", "send", "moderat", "own stream", "title", "category"):
        assert feature in video, feature


def test_end_of_checklist():
    """GSI-20: submit and answer Google's emails, send the quota request without waiting,
    then go on with the App Review steps once Google has verified the app."""
    submit, quota, review = _step(6), _step(7), _step(8)
    assert "Submit" in submit or "submit" in submit
    assert "email" in submit
    assert "docs/youtube-quota-extension.md" in quota and "Don't wait" in quota
    assert "docs/app-store-setup.md" in review and "App Review" in review


def test_no_secrets_or_emails():
    """GSI-30: no client secret, password, token, API key or email address."""
    text = VERIFICATION.read_text(encoding="utf-8")
    assert not EMAIL.search(text)
    for secret in SECRETS:
        assert secret not in text, secret


def _section(text: str, heading: str) -> str:
    """From the line starting with `heading` up to the next heading of any level."""
    start = text.index("\n" + heading)
    end = text.find("\n#", start + 1)
    return text[start:] if end < 0 else text[start:end]


def _row(section: str, *names: str) -> str:
    """The one table row of `section` that names every one of `names`."""
    rows = [line for line in section.splitlines()
            if line.startswith("|") and all(name in line for name in names)]
    assert len(rows) == 1, (names, rows)
    return rows[0]


def _table(section: str) -> list[list[str]]:
    """The cells of each row of the section's table, header and separator left out."""
    lines = [line for line in section.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


def _units(cell: str) -> int:
    return int(cell.strip("* ").replace(",", ""))


def _placeholders(text: str) -> list[str]:
    return re.findall(r"\[PLACEHOLDER: ([^\]]+)\]", text)


def test_quota_request_counts_the_dashboard():
    """GSI-25: the method list has the Dashboard's calls with their costs (videos.update
    at 50 units and the title-and-category save at 51, videoCategories.list, the
    subscriber count every 10 minutes, the likes the stream check reads); both usage
    profiles count them; the quota asked for is a placeholder saying how to work it out."""
    text = QUOTA_REQUEST.read_text(encoding="utf-8")
    methods = _section(text, "## Every YouTube API method the app calls")
    update = _row(methods, "`videos.update`")
    assert "| 50 |" in update and "51 units" in update
    assert "| 1 |" in _row(methods, "`videoCategories.list`")
    subscribers = _row(methods, "`channels.list`", "Dashboard")
    assert "| 1 |" in subscribers and "every 10 min" in subscribers
    assert "likes" in _row(methods, "`videos.list`", "every 120 s")

    # The typical streaming day: its rows add up to its total, the Dashboard's included.
    *items, total = _table(_section(text, "### Typical day"))
    assert total[0] == "**Total**"
    assert sum(_units(row[-1]) for row in items) == _units(total[-1])
    dashboard = sorted(_units(row[-1]) for row in items if row[0].startswith("Dashboard"))
    assert dashboard == [1, 12, 51]  # category list, subscriber counts, one save

    # 24 hours with the panel shown: 144 subscriber reads, in every sum of the worst case.
    idle = _section(text, "### Worst case")
    assert "| 144 |" in _row(idle, "Dashboard shown all day")
    number = r"\d(?:[\d,]*\d)?"  # 1,164 but not the comma after it
    term = rf"(?:about )?{number}"
    sums = re.findall(rf"{term}(?: \+ {term})+ = {term}", _row(idle, "Combined worst case"))
    assert len(sums) == 2  # the typical and the highest figure
    for expression in sums:
        *numbers, result = (_units(n) for n in re.findall(number, expression))
        assert 144 in numbers and sum(numbers) == result, expression

    quota = [p for p in _placeholders(text) if p.startswith("quota asked for")]
    assert quota
    for placeholder in quota:
        for part in ("users", f"{_units(total[-1]):,}", "headroom"):
            assert part in placeholder, (part, placeholder)


def test_quota_request_placeholders_and_no_secrets():
    """GSI-26: each value only the developer knows is a [PLACEHOLDER: …] saying what it
    is; the public client ID is written out; no API key, password, token, client
    secret or email address."""
    text = QUOTA_REQUEST.read_text(encoding="utf-8")
    placeholders = _placeholders(text)
    for value in ("project number", "developer or company name", "contact name",
                  "contact email", "contact phone", "demo video link",
                  "expected daily users", "quota asked for", "current peak daily usage",
                  "streamList reconnect rate"):
        assert any(p.startswith(value) for p in placeholders), value
    assert "[PLACEHOLDER]" not in text
    assert BUILTIN_CLIENT_ID and BUILTIN_CLIENT_ID in text
    assert not EMAIL.search(text)
    for secret in SECRETS:
        assert secret not in text, secret


def test_youtube_moderation_is_the_users_own_stream():
    """GSI-21, GSI-22: ChatterSyn moderates a YouTube chat only when the user owns it, so
    the justification and the quota request never claim chats the user moderates; the
    demo video bans and unbans before it times out (Unban lifts the ban ChatterSyn
    remembers, not an earlier timeout), so every shot shows its effect."""
    assert "moderates" not in _step(4)
    video = _step(5)
    shots = [video.index(button) for button in ("**Ban**", "**Unban**", "**Timeout 5m**")]
    assert shots == sorted(shots)
    assert "moderator" not in _flat(QUOTA_REQUEST.read_text(encoding="utf-8"))
