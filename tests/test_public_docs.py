"""Public documents (public-docs capability): PRF-57..62."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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
    for option in ("Homebrew", "APT", "Flatpak", "Windows zip", "macOS zip", "From source"):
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
    """MAS-71."""
    page = _read("site/privacy.html")
    match = re.search(r"<h2>([^<]*App Store[^<]*)</h2>(.*?)(?=<h2>)", page, flags=re.DOTALL)
    assert match, "no App Store section"
    section = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", match.group(2)))
    assert "update check" in section
    assert "~/Library/Containers/net.redcyberdragon.ChatterSyn" in section
    assert "Keychain" in section and "net.redcyberdragon.ChatterSyn" in section.replace(
        "~/Library/Containers/net.redcyberdragon.ChatterSyn", "")
    assert "relay" in section
    updated = re.search(r"Last updated: ([^<]+)<", page).group(1).strip()
    assert updated not in ("1 November 2026", "30 November 2026")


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
