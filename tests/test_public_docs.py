"""Public documents (public-docs capability): PRF-57..62, DMG-22..24."""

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
    """MAS-71: the App Store section names the update check, the container and the
    Keychain, and no longer says that version skips the sign-in relay."""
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
    """Google's verification checklist asks a privacy policy to name the hosting services
    that handle Google user data and the safeguards in transit: the page says Cloudflare
    hosts the sign-in relay, that its traffic is encrypted and what Cloudflare sees, and
    links Cloudflare's privacy policy."""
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
    """DMG-22: the README's macOS part says what it needs, links ChatterSyn.dmg from the
    latest release first, says to drag chattersyn to Applications, then gives brew."""
    macos = _readme_macos()
    order = [macos.index(MAC_NEEDS), macos.index(f"({DMG_URL})"),
             macos.index("drag chattersyn to Applications"), macos.index(BREW)]
    assert order == sorted(order)
    assert "right-click" not in macos.lower() and "gatekeeper" not in macos.lower()


def test_site_download_for_mac():
    """DMG-23: the site's "Download for Mac" button links ChatterSyn.dmg through
    /releases/latest/, which GitHub resolves to the newest release that isn't a
    pre-release, so an rc never replaces the stable download."""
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
    """DMG-23: the button is a filled accent block with bold text, readable in both the
    light and the dark scheme (WCAG AA, 4.5:1)."""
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
