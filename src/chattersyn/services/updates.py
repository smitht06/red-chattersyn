"""Update notice rules (update-notice capability). No Qt; the network call and the
daily schedule live next to these rules.

Versions are X.Y.Z or X.Y.ZrcN, with an optional leading "v"; a release candidate
sorts before its final version. A stable build hears only about newer stable
releases; a release-candidate build also hears about newer candidates.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from .. import version

log = logging.getLogger(__name__)

_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:rc(\d+))?$")
_FINAL = 1 << 30  # sorts after every release candidate number

UPDATE_URL = "https://api.github.com/repos/smitht06/red-chattersyn/releases"
CHECK_INTERVAL = 24 * 3600  # at most one request a day, counted across restarts
START_DELAY = 10.0  # after start-up, so the check never competes with sign-in
WAKE_CHECK_SECONDS = 900  # the longest single wait: a check due during sleep runs soon after

APT_DIR = Path("/opt/chattersyn")  # where the .deb installs the app
CASKROOM = Path("/opt/homebrew/Caskroom/chattersyn")


@dataclass(frozen=True)
class Release:
    version: str
    url: str


def parse_version(text: str) -> tuple[int, int, int, int] | None:
    """(major, minor, patch, rc) — rc is _FINAL for a final release; None when
    `text` isn't a ChatterSyn version."""
    match = _VERSION.match(text.strip()) if isinstance(text, str) else None
    if match is None:
        return None
    major, minor, patch, rc = match.groups()
    return int(major), int(minor), int(patch), int(rc) if rc is not None else _FINAL


def is_release_candidate(version: tuple[int, int, int, int]) -> bool:
    return version[3] != _FINAL


def pick_release(releases: object, current: str) -> Release | None:
    """The newest release that counts for `current`, or None. Malformed answers
    (not a list, entries without a version tag, drafts) are skipped."""
    mine = parse_version(current)
    if mine is None or not isinstance(releases, list):
        return None
    candidates_count = is_release_candidate(mine)
    best: tuple[tuple[int, int, int, int], Release] | None = None
    for entry in releases:
        if not isinstance(entry, dict) or entry.get("draft"):
            continue
        tag = entry.get("tag_name")
        url = entry.get("html_url")
        version = parse_version(tag) if isinstance(tag, str) else None
        if version is None or not isinstance(url, str) or not url.startswith("https://"):
            continue
        if is_release_candidate(version) and not candidates_count:
            continue
        if version <= mine:
            continue
        if best is None or version > best[0]:
            best = (version, Release(tag.lstrip("v"), url))
    return best[1] if best else None


def install_method(*, executable: Path, is_macos: bool, caskroom: Path = CASKROOM) -> str:
    """"apt" (the .deb), "homebrew" (the cask) or "download" (zip, Flatpak, source)."""
    if Path(executable).is_relative_to(APT_DIR):
        return "apt"
    if is_macos and Path(caskroom).is_dir():
        return "homebrew"
    return "download"


def notice_text(version: str, method: str) -> str:
    text = f"ChatterSyn {version} is available"
    if method == "apt":
        return text + " — sudo apt update && sudo apt upgrade"
    if method == "homebrew":
        return text + " — brew upgrade --cask chattersyn"
    return text


def due(last_check: float, now: float) -> bool:
    """A check is due 24 h after the last one (or when the clock went back)."""
    return now - last_check >= CHECK_INTERVAL or last_check > now


async def fetch_releases(client: httpx.AsyncClient) -> object:
    """GitHub's release list (decoded JSON), or None on any failure. The request
    carries only "ChatterSyn/<version>" as its User-Agent."""
    try:
        response = await client.get(
            UPDATE_URL, params={"per_page": 30},
            headers={"User-Agent": f"ChatterSyn/{version()}",
                     "Accept": "application/vnd.github+json"})
        if response.status_code != 200:
            log.info("update check answered %s", response.status_code)
            return None
        return response.json()
    except Exception as exc:  # offline, a captive portal's HTML …: try again tomorrow
        log.info("update check failed: %r", exc)
        return None
