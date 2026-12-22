"""Settings, secrets, folders and links: what ChatterSyn reads from settings.json,
the OS keyring and the system folders, and the web pages it links to."""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import json
import logging
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QStandardPaths, Signal

from . import edition


def config_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    return Path(base) if base else Path.home() / ".config" / "chattersyn"


def cache_dir() -> Path:
    """Disposable data (downloaded images); safe to delete at any time."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    return Path(base) if base else Path.home() / ".cache" / "chattersyn"


def diagnostics_dir() -> Path:
    """The app's own diagnostic log (core/applog.py). Chat logs are separate,
    under config_dir() / "logs"."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    return (Path(base) if base else Path.home() / ".local" / "share" / "chattersyn") / "diagnostics"


NOTICES_NAME = "THIRD-PARTY-NOTICES.txt"


def notices_path() -> Path | None:
    """The build's licence notices (distribution spec), or None when running
    from source: next to the executable (Windows zip, Linux tarball and .deb),
    in Contents/Resources (macOS app), or in /app/share/licenses (Flatpak)."""
    flatpak = os.environ.get("FLATPAK_ID")
    if flatpak:
        candidate = Path("/app/share/licenses") / flatpak / NOTICES_NAME
    elif getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if sys.platform == "darwin":
            candidate = exe_dir.parent / "Resources" / NOTICES_NAME
        else:
            candidate = exe_dir / NOTICES_NAME
    else:
        return None
    return candidate if candidate.is_file() else None


SITE = "https://chattersyn.redcyberdragon.net"
PRIVACY_POLICY = f"{SITE}/privacy"
TERMS = f"{SITE}/terms"
SOURCE = "https://github.com/smitht06/red-chattersyn"

# YouTube API Services require these in apps that use them.
YOUTUBE_TERMS = "https://www.youtube.com/t/terms"
GOOGLE_PRIVACY = "https://policies.google.com/privacy"

# Where users revoke ChatterSyn's access.
GOOGLE_CONNECTIONS = "https://myaccount.google.com/connections"
TWITCH_CONNECTIONS = "https://www.twitch.tv/settings/connections"

# Support ChatterSyn (Settings → About, README, site, GitHub's Sponsor button). The
# App Store build shows it only on the US storefront (App Review guideline 3.1.1(a)).
KOFI = "https://ko-fi.com/redcyberdragon"

# Contact (Settings → About, every build; App Review guideline 1.2 asks for it).
SUPPORT_EMAIL = "support@redcyberdragon.net"
ISSUES = f"{SOURCE}/issues"


# The terms agreement window in the App Store build (App Review guideline 1.2).
TWITCH_COMMUNITY_GUIDELINES = "https://safety.twitch.tv/s/article/Community-Guidelines"
YOUTUBE_COMMUNITY_GUIDELINES = "https://www.youtube.com/howyoutubeworks/policies/community-guidelines/"


log = logging.getLogger(__name__)

SERVICE = "red-chattersyn"
# The App Store build keeps its own Keychain entries: it never reads, writes or
# deletes the other builds' red-chattersyn entries (no Keychain prompt for them).
APP_STORE_SERVICE = "net.redcyberdragon.ChatterSyn"


def service_name() -> str:
    """The Keychain service this build stores its sign-ins under."""
    return APP_STORE_SERVICE if edition.is_app_store() else SERVICE


class SecretsStore:
    def __init__(self, config_dir: Path, on_fallback: Callable[[Path], None] | None = None):
        """``on_fallback`` is called once, with the file's path, the first time
        a credential has to go into the plaintext file instead of the keyring."""
        self._config_dir = config_dir
        self._fallback: Path | None = None
        self._on_fallback = on_fallback
        self._fallback_reported = False
        try:
            import keyring  # noqa: F401

            self._keyring = keyring
        except Exception:  # pragma: no cover - keyring absent
            self._keyring = None
            log.info("keyring unavailable — tokens will be stored in a local file")

    # -- keyring ------------------------------------------------------------

    def get(self, key: str) -> str | None:
        if self._keyring is not None:
            try:
                return self._keyring.get_password(service_name(), key)
            except Exception as exc:  # keyring errors -> fall through to file
                log.warning("keyring get failed for %s: %s", key, exc)
        return self._file_get(key)

    def set(self, key: str, value: str) -> None:
        if self._keyring is not None:
            try:
                self._keyring.set_password(service_name(), key, value)
            except Exception as exc:
                log.warning("keyring set failed for %s: %s — using file fallback", key, exc)
            else:
                # The keyring holds the newest value now: an older copy left in
                # the plaintext file must not be migrated over it later.
                if self._fallback_path().exists():
                    self._file_delete(key)
                return
        self._file_set(key, value)
        self._report_fallback()

    def _report_fallback(self) -> None:
        if self._fallback_reported:
            return
        self._fallback_reported = True
        path = self._fallback_path()
        log.warning("no usable system keyring — credentials are stored unencrypted in %s", path)
        if self._on_fallback is not None:
            self._on_fallback(path)

    def delete(self, key: str) -> None:
        if self._keyring is not None:
            with contextlib.suppress(Exception):
                self._keyring.delete_password(service_name(), key)
        self._file_delete(key)

    def migrate_file_to_keyring(self) -> bool:
        """Move a leftover plaintext secrets.json into a keyring that works again and
        delete it. The file stays unless every entry reads back from the keyring.
        True when the file was moved."""
        path = self._fallback_path()
        if self._keyring is None or not path.exists():
            return False
        entries = self._file_read_checked()
        if entries is None:
            log.warning("keeping %s: it could not be read", path)
            return False
        try:
            for key, value in entries.items():
                self._keyring.set_password(service_name(), key, value)
            for key, value in entries.items():
                if self._keyring.get_password(service_name(), key) != value:
                    raise RuntimeError(f"{key} did not read back from the keyring")
        except Exception as exc:
            log.warning("keeping %s: could not move it into the keyring (%s)", path, exc)
            return False
        try:
            path.unlink()
        except OSError as exc:
            log.warning("moved credentials into the keyring but could not delete %s: %s",
                        path, exc)
            return False
        log.info("moved %d credential(s) from %s into the keyring", len(entries), path)
        return True

    # -- JSON file fallback --------------------------------------------------

    def _fallback_path(self) -> Path:
        if self._fallback is None:
            self._fallback = self._config_dir / "secrets.json"
        return self._fallback

    def _file_read(self) -> dict[str, str]:
        return self._file_read_checked() or {}

    def _file_read_checked(self) -> dict[str, str] | None:
        """The file's entries ({} when missing or an empty object); None when it
        can't be read or isn't a JSON object, so callers never delete it."""
        path = self._fallback_path()
        if not path.exists():
            return {}
        try:
            text = path.read_text(encoding="utf-8")
            if not text.strip():
                return {}  # a zero-byte file holds nothing
            data = json.loads(text)
        except (json.JSONDecodeError, OSError):
            return None
        return data if isinstance(data, dict) else None

    def _file_write(self, data: dict[str, str]) -> None:
        path = self._fallback_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        # Owner-only from the first byte: writing first and chmod-ing after
        # left the tokens readable by other users for a moment.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        if hasattr(os, "fchmod"):  # a leftover tmp keeps its old mode
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data))
        tmp.replace(path)
        os.chmod(path, 0o600)

    def _file_get(self, key: str) -> str | None:
        return self._file_read().get(key)

    def _file_set(self, key: str, value: str) -> None:
        data = self._file_read()
        data[key] = value
        self._file_write(data)

    def _file_delete(self, key: str) -> None:
        data = self._file_read()
        if key in data:
            del data[key]
            self._file_write(data)



RESTORED_MESSAGE = "Your settings file was damaged — restored the last good copy."
NO_BACKUP_MESSAGE = ("Your settings file was damaged and no backup could be read — "
                     "started with default settings.")

DEFAULTS: dict[str, Any] = {
    "theme": "dark",
    "ui_scale": 1.0,
    "scrollback": 1000,
    "timestamps": {"enabled": True, "format": "HH:mm:ss"},
    "badges": {"enabled": True},
    # Chat rows for Twitch EventSub events (the dashboard feed keeps them all).
    "eventsub": {"show_follows": True, "show_redemptions": True, "show_hype_trains": True},
    # YouTube chat is plain text: emote names are dropped from the YouTube copy of a
    # send (emote-only messages go to Twitch only), or become emoji when `emoji` is on
    # (map None = DEFAULT_EMOJI; an edited map replaces it).
    "youtube_emotes": {"emoji": False, "map": None},
    # The OBS browser source (Settings → Browser Sources): the Stream tab's chat
    # on http://localhost:<port>/chat. font_family "" = the page's default font.
    "browser_source": {
        "enabled": False, "port": 17830, "font_family": "", "font_size": 20,
        "text_color": "#ffffff", "background": "#00000000",
        "background_fills_source": True, "outline": True,
        "show_platform_icons": True, "show_badges": True, "show_emotes": True,
        "show_timestamps": False, "fade_seconds": 30, "max_messages": 50,
    },
    "tabs": [],
    # jump_to_latest_when_idle: a chat scrolled up jumps back to the newest
    # messages after 15 s without activity in it (ChatView.IDLE_RESUME_MS).
    "general": {"restore_tabs": True, "jump_to_latest_when_idle": True},
    "send": {"truncate_mode": "highlight", "block_urls_for_youtube": True},
    "twitch": {"client_id": "", "redirect_ports": [17821, 17822, 17823]},
    "hotkeys": {
        "open_settings": "Ctrl+,",
        "new_tab": "Ctrl+T",
        "close_tab": "Ctrl+W",
        "next_tab": "Ctrl+Tab",
        "prev_tab": "Ctrl+Shift+Tab",
        "focus_input": "Ctrl+L",
        "toggle_search": "Ctrl+F",
        "toggle_theme": "",
        "emote_picker": "Ctrl+E",
        "zoom_in": "Ctrl+=",
        "zoom_out": "Ctrl+-",
        "zoom_reset": "Ctrl+0",
        "toggle_dashboard": "Ctrl+D",
    },
    # The YouTube API key lives in the keyring (SecretsStore); a legacy plain-text key
    # here moves there on first start. Twitch needs no secret (PKCE public client).
    "youtube": {},
    "emote_providers": {
        "twitch": True,
        "7tv": True,
        "bttv": True,
        "ffz": True,
        "emote_priority": ["twitch", "7tv", "bttv", "ffz"],
    },
    "highlights": [],
    "highlight_color": "#7a5cff",
    "favourites": {"emotes": [], "emojis": []},  # two names-only lists (legacy [] = emotes)
    "autocomplete": {"emotes": True, "users": True, "commands": True},
    "commands": [],
    "moderation_actions": [],
    "notifications": {"mentions": True, "sound": False, "live": False},
    "logging": {"enabled": True, "format": "[HH:mm:ss] {name}: {msg}", "path": ""},
    # Daily check for a newer ChatterSyn (Settings → General); the notice's ✕
    # stores the dismissed version.
    "updates": {"check": True, "last_check": 0.0, "dismissed": ""},
    # Chat safety (ChatSafety in services/moderation.py): ignored people as
    # {"platform", "user_id", "name", "blocked_for"}, and the hidden words.
    "safety": {"ignored": [], "hidden_words": []},
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Override nested dicts without dropping unknown keys."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Settings(QObject):
    """Application settings; emits `changed` whenever a value is set or saved."""

    changed = Signal()

    def __init__(self, data: dict[str, Any] | None = None, path: Path | None = None):
        super().__init__()
        self._data = _deep_merge(DEFAULTS, data or {})
        self._path = path
        # Set by load() when settings.json was damaged; shown once at start.
        self.load_problem = ""

    @classmethod
    def load(cls, config_dir: Path, *,
             now: Callable[[], dt.datetime] | None = None) -> Settings:
        """Read settings.json. A damaged file is never overwritten: it's kept as
        settings.json.corrupt-<time> and the last good copy (settings.json.bak)
        is loaded instead, or the defaults when that can't be read either."""
        path = config_dir / "settings.json"
        data: dict[str, Any] = {}
        problem = ""
        if path.exists():
            read = _read_json(path)
            if read is not None:
                data = read
            else:
                corrupt = _corrupt_name(path, (now or dt.datetime.now)())
                try:
                    path.replace(corrupt)
                except OSError as exc:
                    # Can't move it (e.g. open elsewhere on Windows): copy it
                    # aside so the next save can't destroy the only copy.
                    log.warning("could not move damaged %s aside (%s); copying it", path, exc)
                    try:
                        shutil.copyfile(path, corrupt)
                    except OSError as copy_exc:
                        log.warning("could not copy damaged %s: %s", path, copy_exc)
                backup = _read_json(path.with_name("settings.json.bak"))
                if backup is not None:
                    data, problem = backup, RESTORED_MESSAGE
                else:
                    problem = NO_BACKUP_MESSAGE
                log.warning("damaged %s kept as %s; %s", path, corrupt.name, problem)
        settings = cls(data, path)
        settings.load_problem = problem
        return settings

    @property
    def path(self) -> Path | None:
        return self._path

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self._data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError(f"{dotted!r}: {part} is not a mapping")
        node[parts[-1]] = copy.deepcopy(value)
        self.changed.emit()

    def set_batch(self, values: dict[str, Any]) -> None:
        """Set several keys and save once (mutations that must persist)."""
        for dotted, value in values.items():
            self.set(dotted, value)
        self.save()

    def save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Keep the previous good file first: if the write below fails,
        # settings.json is untouched and the backup is already there.
        if _read_json(self._path) is not None:
            backup = self._path.with_name("settings.json.bak")
            backup_tmp = self._path.with_name("settings.json.bak.tmp")
            try:
                shutil.copyfile(self._path, backup_tmp)
                backup_tmp.replace(backup)
            except OSError as exc:  # a missing backup must never block saving
                log.warning("could not update %s: %s", backup, exc)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)


def _read_json(path: Path) -> dict[str, Any] | None:
    """The file's JSON object, or None when it's missing or damaged."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _corrupt_name(path: Path, when: dt.datetime) -> Path:
    """settings.json.corrupt-<YYYYmmdd-HHMMSS>, with -2, -3 … if taken."""
    base = f"settings.json.corrupt-{when.strftime('%Y%m%d-%H%M%S')}"
    candidate = path.with_name(base)
    n = 2
    while candidate.exists():
        candidate = path.with_name(f"{base}-{n}")
        n += 1
    return candidate
