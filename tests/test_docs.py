"""The developer and public documents: App Store, Developer ID, Google verification, public docs."""

from __future__ import annotations

import re
from pathlib import Path

from appstore_ci import APPLE_SECRETS

from chattersyn.services.youtube.auth import BUILTIN_CLIENT_ID

# -- The Mac App Store setup checklist, docs/app-store-setup.md (app-store capability): ---
# MAS-35..40. The checklist has four parts (## headings), each a list of steps (###
# headings), in the spec's order.


ROOT = Path(__file__).resolve().parent.parent
APP_STORE_DOC = ROOT / "docs" / "app-store-setup.md"
CHECKER_OPTIONS = ("--dist-p12", "--installer-p12", "--profile", "--api-key-p8", "--key-id", "--issuer-id")
PARTS = ("At Apple", "From GitHub to TestFlight", "App Review", "After approval")


def _parts() -> list[str]:
    return re.split(r"^## ", APP_STORE_DOC.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]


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
    check, secrets, _key, listing, testflight = _steps(_part("From GitHub to TestFlight"))
    assert "scripts/appstore_check.py" in check
    for option in CHECKER_OPTIONS:
        assert option in check, option
    for name in APPLE_SECRETS:
        assert name in secrets, name
    assert "packaging/appstore/" in listing
    assert "TestFlight" in testflight.splitlines()[0] and "Internal Testing" in testflight


def test_listing_step_gives_the_push():
    """ALP-19: the listing step and the kit's README give the push command, the preview, the hand parts."""
    listing = _flat(_steps(_part("From GitHub to TestFlight"))[3])
    assert "scripts/appstore_listing.py" in listing
    for option in ("--api-key-p8", "--key-id", "--issuer-id"):
        assert option in listing, option
    assert -1 < listing.find("preview") < listing.find("--apply")
    for by_hand in ("App Privacy", "price", "availability", "trader status"):
        assert by_hand in listing, by_hand
    readme = (ROOT / "packaging" / "appstore" / "README.md").read_text(encoding="utf-8")
    assert "scripts/appstore_listing.py" in readme and "--apply" in readme


def test_app_review_steps():
    """MAS-37 / GSI-33: App Review steps, and a first submission waits for a stable chat-safety release."""
    twitch, recording, information, submit = _steps(_part("App Review"))
    assert "Twitch account" in twitch.splitlines()[0]
    assert "screen recording" in recording.splitlines()[0]
    flat_recording = _flat(recording)
    for shown in ("terms agreement", "Twitch sign-in", "message sent to Twitch",
                  "without signing in", "Ignore", "Report"):
        assert shown in flat_recording, shown
    assert "App Review Information" in information.splitlines()[0]
    information = _flat(information)
    assert "go only in App Review Information" in information
    assert "appstore_listing.py" in information  # D7: the listing push enters them
    for answer in ("the Twitch review account's user name and password",
                   "first name, last name, phone and email", "recording's link"):
        assert answer in information, answer
    assert "recording's link again" in information  # GSI-33: after review-notes.md changes
    assert "Submit for Review" in submit.splitlines()[0]
    assert "chat-safety features" in _flat(submit)


def test_builtin_key_step_AVF_46():
    """AVF-46: the step after the Apple secrets makes the App Store build's key."""
    _check, secrets, key, *_ = _steps(_part("From GitHub to TestFlight"))
    assert "APPSTORE_YOUTUBE_API_KEY" not in secrets
    title, flat = key.splitlines()[0], _flat(key)
    assert "YouTube key" in title
    for phrase in ("Google Cloud project", "YouTube Data API v3", "Restrict key",
                   "APPSTORE_YOUTUBE_API_KEY", "no other build", "never goes into the repository",
                   "https://console.cloud.google.com/"):
        assert phrase in flat, phrase


def test_no_google_account_for_review_AVF_47():
    """AVF-47 / GSI-5: no Google account and no review key; App Review uses the built-in key."""
    part = _flat(_part("App Review"))
    for stale in ("Google account", "Google review account", "YouTube API key for App Review",
                  "review key", "accounts.google.com"):
        assert stale not in part, stale
    assert "built-in key" in part


def test_first_submission_no_google_wait_AVF_48():
    """AVF-48 / GSI-6: the first submission waits for chat safety, not for Google."""
    submit = _flat(_steps(_part("App Review"))[-1])
    assert "stable release" in submit and "chat-safety features" in submit
    assert "built-in key" in submit
    for stale in ("google-verification", "Google has verified", "relay", "rate-limit"):
        assert stale not in submit, stale


def test_more_quota_step_AVF_49():
    part = _part("After approval")
    [step] = [step for step in _steps(part) if "quota" in step.splitlines()[0].lower()]
    flat = _flat(step)
    assert "docs/youtube-quota-extension.md" in flat or "youtube-quota-extension.md" in flat
    assert "App Store build's" in flat and "Google Cloud project" in flat


def test_api_key_stays_out_of_the_repository():
    """The commands keep the API key outside the repository, and git ignores .p8 keys."""
    readme = (ROOT / "packaging" / "appstore" / "README.md").read_text(encoding="utf-8")
    paths = re.findall(r"--api-key-p8 (\S+)", APP_STORE_DOC.read_text(encoding="utf-8") + readme)
    assert len(paths) == 3 and all(path.startswith("~/") for path in paths), paths
    assert "*.p8" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_review_notes_values_stay_out_of_the_kit():
    """Step 14: the link goes into App Store Connect's notes; review-notes.md doesn't change."""
    information = _flat(_steps(_part("App Review"))[2])
    assert "which go into `packaging/appstore/review-notes.md`" not in information
    assert "The file in the repository doesn't change." in information


def test_changed_review_notes_need_the_answers_again():
    """Step 14: after review-notes.md changes, a run needs the recording's link again."""
    information = _flat(_steps(_part("App Review"))[2])
    assert ("after `packaging/appstore/review-notes.md` changes, give the recording's link "
            "again") in information
    readme = _flat((ROOT / "packaging" / "appstore" / "README.md").read_text(encoding="utf-8"))
    assert "After `review-notes.md` changes, give the recording's link again" in readme


def test_after_approval_and_upkeep():
    """MAS-38, MAS-39."""
    part = _part("After approval")
    assert "```" in part  # the README and site text, ready to paste
    keep = next(step for step in _steps(part) if step.splitlines()[0].startswith("17."))
    assert "Keep the Twitch review account" in keep.splitlines()[0]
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
    """MAS-40, GSI-7: README and site list App Store, DMG, then Homebrew, with the switching steps."""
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


# -- docs/developer-id-setup.md, the Developer ID checklist (mac-download capability): ---
# DMG-17, DMG-30.


DEVELOPER_ID_DOC = Path(__file__).resolve().parent.parent / "docs" / "developer-id-setup.md"


def _text() -> str:
    return DEVELOPER_ID_DOC.read_text(encoding="utf-8")


def test_checklist_steps_in_order():
    """DMG-17: the checklist runs from the certificate through the checker and secrets to an rc."""
    headings = re.findall(r"^### (\d+)\. (.+)$", _text(), flags=re.MULTILINE)
    assert [number for number, _ in headings] == ["1", "2", "3", "4", "5"]
    for (_, heading), word in zip(headings, ("Create", "Export", "Check", "secrets", "release candidate"),
                                  strict=True):
        assert word in heading, heading
    text = _flat(_text())
    for needed in ("Account Holder", "Developer ID Application",
                   "uv run python scripts/appstore_check.py --developer-id-p12", "base64 -i",
                   "DEVELOPER_ID_CERT_P12", "DEVELOPER_ID_CERT_PASSWORD", "APPSTORE_API_KEY_P8",
                   "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID"):
        assert needed in text, needed
    assert text.index("Account Holder") < text.index("--developer-id-p12") < text.index("DEVELOPER_ID_CERT_PASSWORD")


def test_checklist_warnings():
    """DMG-30: tags fail without both secrets; re-runs; the site link needs a stable DMG; renewal."""
    text = _flat(_text())
    assert "every release tag fails" in text
    assert "Re-run failed jobs" in text
    assert any("Download for Mac" in paragraph and "stable release" in paragraph
               for paragraph in map(_flat, _text().split("\n\n")))
    assert "expires" in text
    assert "## If a release tag fails" in _text() and "## Renewing the certificate" in _text()


def test_private_files_stay_outside_the_repository():
    """release.sh commits every untracked file: the .p12 must never sit in the repo."""
    assert "outside the repository" in _flat(_text())


def test_recovery_for_a_code_fix():
    """DMG-30: a code or workflow fix needs a new tag; step 5 says how to add an entitlement."""
    text = _text()
    failing = _flat(text.split("## If a release tag fails", 1)[1].split("\n## ", 1)[0])
    assert "same commit" in failing and "next release candidate" in failing
    try_it = _flat(text.split("### 5.", 1)[1].split("\n## ", 1)[0])
    assert "--entitlements" in try_it and "Sign (Developer ID)" in try_it
    releasing = _flat((DEVELOPER_ID_DOC.parent / "releasing.md").read_text(encoding="utf-8"))
    assert "same commit" in releasing and "next release candidate" in releasing


# -- The developer documents for Google's verification of the built-in sign-in and the ---
# YouTube quota extension (google-verification capability): GSI-19..27, GSI-30.


VERIFICATION = ROOT / "docs" / "google-verification.md"
QUOTA_REQUEST = ROOT / "docs" / "youtube-quota-extension.md"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
SECRETS = ("GOCSPX-", "AIza", "ya29.", "password:")


def _verification_steps() -> list[str]:
    """The checklist's steps (### headings), each with its heading line first."""
    return re.split(r"^### ", VERIFICATION.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]


def _step(number: int) -> str:
    step = _verification_steps()[number - 1]
    assert step.startswith(f"{number}. "), step.splitlines()[0]
    return _flat(step)


def test_first_two_steps():
    """GSI-19: eight steps; the first two check the publishing status and the Search Console domain."""
    assert len(_verification_steps()) == 8
    status = _step(1)
    assert "publishing status" in status.lower()
    assert "Testing" in status and "In production" in status
    assert "Publish app" in status
    domain = _step(2)
    for name in ("Search Console", "Domain property", "redcyberdragon.net", "TXT", "Cloudflare"):
        assert name in domain, name
    assert "verified" in domain and "If it isn't" in domain


def test_publishing_status_meanings():
    """GSI-27: what Testing and In production mean for sign-ins, the warning and the user cap."""
    status = _step(1)
    for phrase in ("test users", "7 days", "Google hasn't verified this app", "100 users"):
        assert phrase in status, phrase
    assert "verification needs In production" in status or "needs the In production" in status


def test_branding_step():
    """GSI-24: the branding step gives every value, the logo upload, and the re-check after a change."""
    branding = _step(3)
    for value in ("ChatterSyn", "packaging/google-consent-logo.png",
                  "https://chattersyn.redcyberdragon.net", "https://chattersyn.redcyberdragon.net/privacy",
                  "https://chattersyn.redcyberdragon.net/terms", "redcyberdragon.net",
                  "support email", "developer contact email"):
        assert value in branding, value
    assert "checks the app again" in branding


def test_scope_justification():
    """GSI-21: the justification names youtube.force-ssl, its features, and why readonly isn't enough."""
    scope = _step(4)
    for phrase in ("youtube.force-ssl", "live chat", "send", "moderat", "own stream",
                   "title", "category", "youtube.readonly"):
        assert phrase in scope, phrase


def test_demo_video_script():
    """GSI-22: the demo video's shots, from Connect YouTube Account to each feature; unlisted."""
    video = _step(5)
    for phrase in ("Connect YouTube Account…", "English", "ChatterSyn", "client ID",
                   "address bar", "unlisted"):
        assert phrase in video, phrase
    for feature in ("live chat", "send", "moderat", "own stream", "title", "category"):
        assert feature in video, feature


def test_end_of_checklist():
    """GSI-20: submit, answer Google, send the quota request, then App Review after verification."""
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
    """GSI-25: the quota request lists the Dashboard's calls and costs; the quota asked is a placeholder."""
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
    """GSI-26: developer-only values are placeholders; the public client ID is written out; no secrets."""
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
    """GSI-21, GSI-22: YouTube moderation claims only the user's own stream; the video bans, then unbans."""
    assert "moderates" not in _step(4)
    video = _step(5)
    shots = [video.index(button) for button in ("**Ban**", "**Unban**", "**Timeout 5m**")]
    assert shots == sorted(shots)
    assert "moderator" not in _flat(QUOTA_REQUEST.read_text(encoding="utf-8"))


# -- Public documents (public-docs capability): PRF-57..62, DMG-22..24. ------------------


REPORT = "https://github.com/smitht06/red-chattersyn/security/advisories/new"


def _read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def _blocks(form: str) -> dict[str, str]:
    """Issue-form body items keyed by id (each `- type:` block's text)."""
    blocks = {}
    for block in re.split(r"\n  - type: ", form)[1:]:
        match = re.search(r"\n    id: (\S+)", block)
        if match:
            blocks[match.group(1)] = block
    return blocks


def _required(block: str) -> bool:
    return re.search(r"\n      required: true", block) is not None


def test_kofi_in_readme_and_site():
    """MAS-72."""
    for path in ("README.md", "site/index.html"):
        assert "https://ko-fi.com/redcyberdragon" in _read(path), path


def test_funding_yml():
    """MAS-73: GitHub's Sponsor button leads to Ko-fi."""
    assert re.search(r"^ko_fi: redcyberdragon$", _read(".github/FUNDING.yml"), re.MULTILINE)


def test_security_policy():
    """PRF-57."""
    policy = _read("SECURITY.md")
    assert REPORT in policy
    assert "public issue" in policy.lower()


def test_bug_form_requires_the_basics():
    """PRF-58."""
    blocks = _blocks(_read(".github/ISSUE_TEMPLATE/bug.yml"))
    for field in ("version", "os", "install", "what-happened"):
        assert field in blocks and _required(blocks[field]), field
    install = blocks["install"]
    assert install.startswith("dropdown")
    for option in ("Homebrew", "APT", "Flatpak", "Windows zip", "macOS DMG", "Mac App Store", "From source"):
        assert f"- {option}" in install, option
    assert "log" in blocks and not _required(blocks["log"])
    assert "Open Diagnostic Log Folder" in blocks["log"]


def test_no_blank_issues():
    """PRF-59."""
    config = _read(".github/ISSUE_TEMPLATE/config.yml")
    assert "blank_issues_enabled: false" in config
    assert REPORT in config
    feature = _blocks(_read(".github/ISSUE_TEMPLATE/feature.yml"))
    assert any(_required(block) for block in feature.values())


def test_privacy_policy_covers_this_release():
    """PRF-60."""
    text = re.sub(r"<[^>]+>", " ", _read("site/privacy.html"))
    text = re.sub(r"\s+", " ", text)
    assert "browser source" in text.lower() and "only to your own computer" in text
    assert "new version" in text.lower() and "GitHub" in text and "Settings → General" in text
    assert "Disconnect" in text and "revoke" in text.lower() and "every computer" in text
    assert REPORT in _read("site/privacy.html")
    updated = re.search(r"Last updated: ([^<]+)<", _read("site/privacy.html")).group(1).strip()
    assert updated != "1 November 2026"


def test_privacy_app_store_section():
    """MAS-71: the App Store section names the update check, the container and the Keychain."""
    page = _read("site/privacy.html")
    match = re.search(r"<h2>([^<]*App Store[^<]*)</h2>(.*?)(?=<h2>)", page, flags=re.DOTALL)
    assert match, "no App Store section"
    section = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(2)))
    assert "update check" in section
    assert "~/Library/Containers/net.redcyberdragon.ChatterSyn" in section
    assert "Keychain" in section and "net.redcyberdragon.ChatterSyn" in section.replace(
        "~/Library/Containers/net.redcyberdragon.ChatterSyn", "")
    updated = re.search(r"Last updated: ([^<]+)<", page).group(1).strip()
    assert updated not in ("1 November 2026", "30 November 2026", "10 December 2026", "20 December 2026")


def test_privacy_names_the_relay_host():
    """The privacy page names Cloudflare as the relay's host, its encryption, and links its policy."""
    page = _read("site/privacy.html")
    match = re.search(r"<h2>The Google sign-in relay</h2>(.*?)(?=<h2>)", page, flags=re.DOTALL)
    assert match, "no relay section"
    section = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(1)))
    for words in ("Cloudflare", "HTTPS", "IP address"):
        assert words in section, words
    assert 'href="https://www.cloudflare.com/privacypolicy/"' in match.group(1)
    flat = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    sent_to = re.search(r"The only services it sends anything to[^.]*\.", flat).group(0)
    assert "Cloudflare" in sent_to
    assert re.search(r"Last updated: ([^<]+)<", page).group(1).strip() != "12 December 2026"


def test_youtube_daily_limit_note():
    """PRF-61."""
    for path in ("README.md", "site/index.html"):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _read(path)))
        assert "daily" in text and "limit" in text, path
        assert "API key" in text and "Settings → Accounts" in text, path


def test_settings_folders_per_os():
    """PRF-62."""
    readme = _read("README.md")
    section = readme.split("## Settings and files", 1)[1].split("\n## ", 1)[0]
    for folder in ("~/Library/Preferences/ChatterSyn/chattersyn",
                   r"%LOCALAPPDATA%\ChatterSyn\chattersyn",
                   "~/.config/ChatterSyn/chattersyn",
                   "~/.var/app/net.redcyberdragon.ChatterSyn/config/ChatterSyn/chattersyn"):
        assert folder in section, folder


def test_pytest_asyncio_loop_scope_is_set():
    assert 'asyncio_default_fixture_loop_scope = "function"' in _read("pyproject.toml")


# The Mac download first (mac-download change): DMG-22, DMG-23, DMG-24.

DMG_URL = "https://github.com/smitht06/red-chattersyn/releases/latest/download/ChatterSyn.dmg"
MAC_NEEDS = "Apple silicon, macOS 14.4 or later"
BREW = "brew install --cask chattersyn"


def _readme_macos() -> str:
    install = _read("README.md").split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
    return install.split("**macOS**", 1)[1].split("**Linux**", 1)[0]


def _site_card() -> str:
    return _read("site/index.html").split('<h2 id="install">', 1)[1].split("</div>", 1)[0]


def test_mac_download_first():
    """DMG-22: the README's macOS part links ChatterSyn.dmg first, then the drag step, then brew."""
    macos = _readme_macos()
    order = [macos.index(MAC_NEEDS), macos.index(f"({DMG_URL})"),
             macos.index("drag chattersyn to Applications"), macos.index(BREW)]
    assert order == sorted(order)
    assert "right-click" not in macos.lower() and "gatekeeper" not in macos.lower()


def test_site_download_for_mac():
    """DMG-23: the site's Download for Mac links ChatterSyn.dmg via /releases/latest/, never an rc."""
    card = _site_card()
    button = f'<a class="download" href="{DMG_URL}">Download for Mac</a>'
    assert card.count(button) == 1
    assert "/releases/latest/download/" in DMG_URL
    order = [card.index(MAC_NEEDS), card.index(button), card.index("drag chattersyn to Applications"),
             card.index(BREW)]
    assert order == sorted(order)
    assert "right-click" not in card.lower() and "gatekeeper" not in card.lower()


def _css_vars(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-f]{6})", block))


def _contrast(first: str, second: str) -> float:
    def luminance(colour: str) -> float:
        channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    bright, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (bright + 0.05) / (dark + 0.05)


def test_download_button_style():
    """DMG-23: the button is a filled accent block, readable in both schemes (WCAG AA, 4.5:1)."""
    css = _read("site/style.css")
    rule = re.search(r"^\.download \{([^}]*)\}", css, flags=re.MULTILINE).group(1)
    for declaration in ("display: inline-block", "background: var(--accent)", "color: var(--on-accent)",
                        "font-weight: bold", "border-radius: 8px", "text-decoration: none"):
        assert declaration in rule, declaration
    light = _css_vars(css.split("@media (prefers-color-scheme: dark)", 1)[0])
    dark = {**light, **_css_vars(css.split("@media (prefers-color-scheme: dark)", 1)[1].split("\n}\n", 1)[0])}
    assert light["on-accent"] == "#ffffff"
    for scheme in (light, dark):
        assert _contrast(scheme["on-accent"], scheme["accent"]) >= 4.5, scheme


def test_bug_form_install_methods():
    """DMG-24: someone who installed from the DMG can say so; the zip is gone."""
    install = _blocks(_read(".github/ISSUE_TEMPLATE/bug.yml"))["install"]
    assert "- macOS DMG" in install
    assert "macOS zip" not in install


SUPPORT = "support@redcyberdragon.net"
ISSUES = "https://github.com/smitht06/red-chattersyn/issues"


def _flat_page(path: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _read(path)))


def test_contact_on_site_AVF_93():
    for path in ("site/index.html", "site/privacy.html"):
        page = _read(path)
        assert f'href="mailto:{SUPPORT}"' in page and SUPPORT in _flat_page(path), path
        assert f'href="{ISSUES}"' in page and "GitHub Issues" in _flat_page(path), path


def test_policy_chat_safety_AVF_94():
    page = _read("site/privacy.html")
    match = re.search(r"<h2>Chat safety</h2>(.*?)(?=<h2>)", page, flags=re.DOTALL)
    assert match, "no chat safety section"
    section = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(1)))
    for words in ("ignore list", "hidden words", "stay on your computer", "blocks them",
                  "Twitch account", "block list"):
        assert words in section, words
    assert SUPPORT in _flat_page("site/privacy.html")
    updated = re.search(r"Last updated: ([^<]+)<", page).group(1).strip()
    assert updated != "20 December 2026"


def test_policy_app_store_youtube_AVF_95():
    page = _read("site/privacy.html")
    match = re.search(r"<h2>([^<]*App Store[^<]*)</h2>(.*?)(?=<h2>)", page, flags=re.DOTALL)
    section = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(2)))
    for words in ("public YouTube chats", "its own YouTube Data API key", "without a Google account",
                  "doesn't use ChatterSyn's Google sign-in", "sign-in relay", "own Google client"):
        assert words in section, words


def test_bug_form_mac_app_store_AVF_96():
    install = _blocks(_read(".github/ISSUE_TEMPLATE/bug.yml"))["install"]
    assert "- Mac App Store" in install


# -- The Code signing policy page, site/code-signing.html (windows-signing). -------------

POLICY = "site/code-signing.html"
CREDIT = "Free code signing provided by SignPath.io, certificate by SignPath Foundation"


def test_policy_page_WSP_17():
    page = _read(POLICY)
    assert "<title>Code signing policy · ChatterSyn</title>" in page
    assert "<h1>Code signing policy</h1>" in page
    flat = re.sub(r" ([,.:])", r"\1", _flat_page(POLICY))
    assert CREDIT in flat
    assert 'href="https://signpath.io"' in page and 'href="https://signpath.org"' in page
    assert "only chattersyn.exe" in flat and "Windows download" in flat
    assert "built by GitHub Actions from the public repository" in flat


def test_policy_roles_and_privacy_WSP_20():
    flat = _flat_page(POLICY)
    for role in ("Authors", "Reviewer", "Approver"):
        assert role in flat, role
    assert "AI coding assistant" in flat
    assert "ChatterSyn sends data only as its privacy policy describes" in flat
    assert re.search(r'<a href="privacy">[^<]*privacy policy[^<]*</a>', _read(POLICY))


def test_footer_link_WSP_18():
    footer = _read("site/index.html").split("<footer>", 1)[1].split("</footer>", 1)[0]
    terms = footer.index('<a href="terms">Terms of use</a>')
    link = footer.index('<a href="code-signing">Code signing policy</a>')
    contact = footer.index("Contact:")
    assert terms < link < contact


def test_readme_link_WSP_19():
    assert "[Code signing policy](https://chattersyn.redcyberdragon.net/code-signing)" in _read("README.md")


SIGNING_DOC = "docs/windows-signing-setup.md"


def test_setup_steps_in_order_WSP_14():
    doc = _read(SIGNING_DOC)
    steps = re.findall(r"^### (\d+)\. (.+)$", doc, flags=re.MULTILINE)
    assert [int(n) for n, _ in steps] == list(range(1, len(steps) + 1))
    titles = [title.lower() for _, title in steps]
    wanted = ("multi-factor authentication", "apply to signpath foundation", "signpath project",
              "secret and the variables", "approve each release", "install notes")
    at = [next(i for i, title in enumerate(titles) if words in title) for words in wanted]
    assert at == sorted(at) and len(set(at)) == len(at), titles
    flat = " ".join(doc.split())
    assert "chattersyn.exe" in flat and "artifact configuration" in flat
    for name in ("SIGNPATH_API_TOKEN", "SIGNPATH_ORGANIZATION_ID", "SIGNPATH_PROJECT_SLUG",
                 "SIGNPATH_SIGNING_POLICY_SLUG"):
        assert f"`{name}`" in doc, name
    assert "60 minutes" in flat and "Re-run failed jobs" in flat and "Re-run all jobs" in flat
    # No value that looks like a token, an id or a key.
    assert not re.search(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", doc)
    assert not re.search(r"[A-Za-z0-9+/=_-]{32,}", doc)


def test_install_notes_unchanged_WSP_16():
    readme = " ".join(_read("README.md").split())
    assert ("run `chattersyn.exe`. On first launch SmartScreen may warn you: More info → Run anyway."
            in readme)
    assert ('<p><strong>Windows</strong> and every other download: the <a href="https://github.com/'
            'smitht06/red-chattersyn/releases/latest">latest release</a> on GitHub.</p>'
            in _read("site/index.html"))


def test_download_page_mentions_signpath():
    """SignPath Foundation's rule: the download page says the project uses it for code signing."""
    install = _read("site/index.html").split('<h2 id="install">', 1)[1].split("</div>", 1)[0]
    flat = re.sub(r" ([,.:])", r"\1", " ".join(re.sub(r"<[^>]+>", " ", install).split()))
    assert CREDIT in flat
    assert '<a href="code-signing">Code signing policy</a>' in install


SIGNING_STATUS = "The Windows download isn't signed yet"


def test_site_says_windows_is_not_signed_yet():
    """Until SignPath approves the project, the home page and the policy page say the
    Windows download is unsigned and that ChatterSyn is waiting for SignPath Foundation."""
    for path in ("site/index.html", POLICY):
        flat = _flat_page(path)
        assert SIGNING_STATUS in flat, path
        assert "waiting for SignPath Foundation" in flat, path
