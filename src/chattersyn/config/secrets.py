"""OAuth token storage: keyring (macOS Keychain / Windows Credential Manager /
Linux Secret Service) with a 0600-permission JSON file fallback."""

from __future__ import annotations

import contextlib
import json
import logging
import os
from collections.abc import Callable
from pathlib import Path

from .. import edition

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
        """Move a leftover plaintext secrets.json into a keyring that works
        again, then delete the file. Every entry is read back from the keyring
        first; if any can't be stored or read back, the file stays untouched.
        True when the file was moved and deleted."""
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
