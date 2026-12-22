"""config: Settings (defaults, deep merge, saving) and the SecretsStore."""

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from chattersyn.config import DEFAULTS, SecretsStore, Settings

# -- Settings: M4 defaults, deep-merge of old files, set_batch persistence. --------------


def test_m4_defaults_present():
    assert DEFAULTS["highlight_color"] == "#7a5cff"
    assert DEFAULTS["favourites"] == {"emotes": [], "emojis": []}
    assert DEFAULTS["autocomplete"] == {"emotes": True, "users": True, "commands": True}
    assert DEFAULTS["logging"]["path"] == ""


def test_deep_merge_supplies_new_defaults_to_old_files():
    settings = Settings({"logging": {"enabled": False}, "theme": "light"})
    assert settings.get("logging.enabled") is False  # old value kept
    assert settings.get("logging.path") == ""  # new default supplied
    assert settings.get("logging.format") == "[HH:mm:ss] {name}: {msg}"
    assert settings.get("highlight_color") == "#7a5cff"
    assert settings.get("autocomplete.emotes") is True


def test_set_batch_persists_and_emits_once_per_key(tmp_path):
    settings = Settings(path=tmp_path / "settings.json")
    events = []
    settings.changed.connect(lambda: events.append(1))
    settings.set_batch({
        "highlight_color": "#ff0000",
        "logging.path": str(tmp_path / "logs"),
    })
    assert len(events) == 2
    reloaded = Settings.load(tmp_path)
    assert reloaded.get("highlight_color") == "#ff0000"
    assert reloaded.get("logging.path") == str(tmp_path / "logs")
    # unrelated defaults survived the round-trip
    assert reloaded.get("logging.enabled") is True


# -- backup and recovery (LD-1..LD-4) ------------------------------------------------------

import datetime as dt  # noqa: E402

from chattersyn import config as settings_mod  # noqa: E402

RESTORED = "Your settings file was damaged — restored the last good copy."
NO_BACKUP = ("Your settings file was damaged and no backup could be read — "
             "started with default settings.")
FIXED_NOW = dt.datetime(2026, 11, 11, 9, 30, 15)


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def test_save_keeps_previous_as_bak(tmp_path):
    """LD-1."""
    _write(tmp_path / "settings.json", {"tabs": [{"twitch_channel": "old"}]})
    s = Settings.load(tmp_path)
    s.set("tabs", [{"twitch_channel": "new"}])
    s.save()
    bak = json.loads((tmp_path / "settings.json.bak").read_text(encoding="utf-8"))
    assert bak["tabs"] == [{"twitch_channel": "old"}]
    now = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert now["tabs"] == [{"twitch_channel": "new"}]


def test_corrupt_restored_from_bak(tmp_path):
    """LD-2."""
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    _write(tmp_path / "settings.json.bak", {"tabs": [{"twitch_channel": "kept"}]})
    s = Settings.load(tmp_path, now=lambda: FIXED_NOW)
    assert s.get("tabs") == [{"twitch_channel": "kept"}]
    assert s.load_problem == RESTORED
    corrupt = tmp_path / "settings.json.corrupt-20261111-093015"
    assert corrupt.read_text(encoding="utf-8") == "{not json"
    assert not (tmp_path / "settings.json").exists()


def test_corrupt_without_bak_uses_defaults(tmp_path):
    """LD-3."""
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    s = Settings.load(tmp_path, now=lambda: FIXED_NOW)
    assert s.load_problem == NO_BACKUP
    assert s.get("tabs") == DEFAULTS.get("tabs", s.get("tabs"))
    assert (tmp_path / "settings.json.corrupt-20261111-093015").exists()


def test_corrupt_with_damaged_bak_uses_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "settings.json.bak").write_text("also bad", encoding="utf-8")
    s = Settings.load(tmp_path, now=lambda: FIXED_NOW)
    assert s.load_problem == NO_BACKUP


def test_first_launch_no_message(tmp_path):
    """LD-4."""
    s = Settings.load(tmp_path)
    assert s.load_problem == ""


def test_good_file_no_message(tmp_path):
    _write(tmp_path / "settings.json", {"tabs": []})
    assert Settings.load(tmp_path).load_problem == ""


def test_bak_written_before_replace(tmp_path, monkeypatch):
    """A save that fails at the replace leaves settings.json as it was, the .bak written."""
    _write(tmp_path / "settings.json", {"tabs": [{"twitch_channel": "old"}]})
    s = Settings.load(tmp_path)
    s.set("tabs", [{"twitch_channel": "new"}])

    real_replace = settings_mod.Path.replace

    def boom(self, target):
        if str(target).endswith("settings.json"):
            raise OSError("disk full")
        return real_replace(self, target)
    monkeypatch.setattr(settings_mod.Path, "replace", boom)
    with pytest.raises(OSError):
        s.save()
    monkeypatch.undo()
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["tabs"] == [
        {"twitch_channel": "old"}]
    assert (tmp_path / "settings.json.bak").exists()


def test_damaged_file_is_not_copied_over_a_good_bak(tmp_path):
    """Saving after a recovery must not turn the good .bak into a copy of nothing."""
    _write(tmp_path / "settings.json.bak", {"tabs": [{"twitch_channel": "kept"}]})
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    s = Settings.load(tmp_path, now=lambda: FIXED_NOW)
    s.save()
    bak = json.loads((tmp_path / "settings.json.bak").read_text(encoding="utf-8"))
    assert bak["tabs"] == [{"twitch_channel": "kept"}]


def test_failed_rename_still_never_overwrites_damaged_file(tmp_path, monkeypatch):
    """If renaming a damaged file fails it is copied aside, so no save destroys it."""
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    real_replace = settings_mod.Path.replace

    def no_rename(self, target):
        if "corrupt" in str(target):
            raise OSError("file in use")
        return real_replace(self, target)
    monkeypatch.setattr(settings_mod.Path, "replace", no_rename)
    s = Settings.load(tmp_path, now=lambda: FIXED_NOW)
    assert (tmp_path / "settings.json.corrupt-20261111-093015").read_text(
        encoding="utf-8") == "{not json"
    s.save()


def test_backup_failure_does_not_block_saving(tmp_path, monkeypatch):
    """Final review #6: a .bak that can't be written logs, and the save goes on."""
    _write(tmp_path / "settings.json", {"tabs": []})
    s = Settings.load(tmp_path)
    s.set("tabs", [{"twitch_channel": "new"}])

    def boom(*args, **kwargs):
        raise OSError("read-only")
    monkeypatch.setattr(settings_mod.shutil, "copyfile", boom)
    s.save()
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["tabs"] == [
        {"twitch_channel": "new"}]


def test_same_second_corrupt_names_do_not_collide(tmp_path):
    """Final review #7."""
    for _ in range(2):
        (tmp_path / "settings.json").write_text("{bad", encoding="utf-8")
        Settings.load(tmp_path, now=lambda: FIXED_NOW)
    names = sorted(p.name for p in tmp_path.glob("settings.json.corrupt-*"))
    assert len(names) == 2


def test_browser_source_defaults():
    """OBS-1 / OBS-15 defaults."""
    s = Settings({})
    assert s.get("browser_source") == {
        "enabled": False, "port": 17830, "font_family": "", "font_size": 20,
        "text_color": "#ffffff", "background": "#00000000",
        "background_fills_source": True, "outline": True,
        "show_platform_icons": True, "show_badges": True, "show_emotes": True,
        "show_timestamps": False, "fade_seconds": 30, "max_messages": 50,
    }


# -- SecretsStore: keyring first, an owner-only file fallback, a one-time warning. -------


class _BrokenKeyring:
    def get_password(self, service, key):
        raise RuntimeError("no keyring backend")

    def set_password(self, service, key, value):
        raise RuntimeError("no keyring backend")

    def delete_password(self, service, key):
        raise RuntimeError("no keyring backend")


class _MemoryKeyring:
    def __init__(self):
        self.data = {}

    def get_password(self, service, key):
        return self.data.get((service, key))

    def set_password(self, service, key, value):
        self.data[(service, key)] = value

    def delete_password(self, service, key):
        self.data.pop((service, key), None)


class _RecordingKeyring(_MemoryKeyring):
    """A memory keyring that also records (operation, service, key)."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def get_password(self, service, key):
        self.calls.append(("get", service, key))
        return super().get_password(service, key)

    def set_password(self, service, key, value):
        self.calls.append(("set", service, key))
        super().set_password(service, key, value)

    def delete_password(self, service, key):
        self.calls.append(("delete", service, key))
        super().delete_password(service, key)


def _store(tmp_path, keyring, reports):
    store = SecretsStore(tmp_path, on_fallback=reports.append)
    store._keyring = keyring
    return store


APP_STORE_SERVICE = "net.redcyberdragon.ChatterSyn"


def test_app_store_uses_its_own_keychain_service(tmp_path, app_store):
    """MAS-9."""
    keyring = _RecordingKeyring()
    store = _store(tmp_path, keyring, [])
    store.set("twitch_tokens", "abc")
    assert store.get("twitch_tokens") == "abc"
    store.delete("twitch_tokens")
    assert keyring.calls == [
        ("set", APP_STORE_SERVICE, "twitch_tokens"),
        ("get", APP_STORE_SERVICE, "twitch_tokens"),
        ("delete", APP_STORE_SERVICE, "twitch_tokens"),
    ]
    assert keyring.data == {}


def test_app_store_migrates_into_its_own_service(tmp_path, app_store):
    """MAS-9: a leftover secrets.json in the container moves into the App Store entries."""
    (tmp_path / "secrets.json").write_text(json.dumps({"twitch_tokens": "abc"}))
    keyring = _RecordingKeyring()
    assert _store(tmp_path, keyring, []).migrate_file_to_keyring()
    assert keyring.data == {(APP_STORE_SERVICE, "twitch_tokens"): "abc"}


def test_app_store_never_touches_red_chattersyn(tmp_path, app_store):
    """MAS-8."""
    keyring = _RecordingKeyring()
    keyring.data[("red-chattersyn", "twitch_tokens")] = "homebrew-login"
    store = _store(tmp_path, keyring, [])
    assert store.get("twitch_tokens") is None
    store.set("youtube_api_key", "key")
    store.delete("youtube_api_key")
    assert keyring.data == {("red-chattersyn", "twitch_tokens"): "homebrew-login"}
    assert [call for call in keyring.calls if call[1] == "red-chattersyn"] == []


def test_other_builds_keep_red_chattersyn(tmp_path):
    keyring = _RecordingKeyring()
    store = _store(tmp_path, keyring, [])
    store.set("twitch_tokens", "abc")
    assert keyring.data == {("red-chattersyn", "twitch_tokens"): "abc"}


def test_working_keyring_never_writes_the_file(tmp_path):
    reports = []
    store = _store(tmp_path, _MemoryKeyring(), reports)
    store.set("twitch_tokens", "abc")
    assert store.get("twitch_tokens") == "abc"
    assert not (tmp_path / "secrets.json").exists()
    assert reports == []


@pytest.mark.parametrize("keyring", [None, _BrokenKeyring()], ids=["no-keyring", "keyring-error"])
def test_fallback_file_is_used_and_reported_once(tmp_path, keyring):
    reports = []
    store = _store(tmp_path, keyring, reports)
    store.set("twitch_tokens", "abc")
    store.set("youtube_tokens", "def")
    assert store.get("twitch_tokens") == "abc"
    assert reports == [tmp_path / "secrets.json"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_fallback_file_is_never_readable_by_others(tmp_path, monkeypatch):
    leftover = tmp_path / "secrets.json.tmp"  # an older build's interrupted write
    leftover.write_text("{}")
    os.chmod(leftover, 0o644)
    modes = []
    real_replace = Path.replace

    def spy(self, target):
        modes.append(stat.S_IMODE(self.stat().st_mode))  # just before the rename
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", spy)
    _store(tmp_path, None, []).set("twitch_tokens", "abc")
    assert modes == [0o600]
    assert stat.S_IMODE((tmp_path / "secrets.json").stat().st_mode) == 0o600


# -- moving a leftover secrets.json into the keyring (LD-5, LD-6) --------------------------


class _RefusingKeyring(_MemoryKeyring):
    """Stores everything except one key."""

    def __init__(self, refuse):
        super().__init__()
        self.refuse = refuse

    def set_password(self, service, key, value):
        if key == self.refuse:
            raise RuntimeError("keyring refused")
        super().set_password(service, key, value)


class _ForgetfulKeyring(_MemoryKeyring):
    """Accepts writes but reads back nothing (a broken backend)."""

    def get_password(self, service, key):
        return None


def _plaintext(tmp_path, data):
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_file_moved_into_working_keyring(tmp_path):
    """LD-5."""
    path = _plaintext(tmp_path, {"twitch_token": "tok", "youtube_api_key": "key"})
    keyring = _MemoryKeyring()
    store = _store(tmp_path, keyring, [])
    assert store.migrate_file_to_keyring() is True
    assert not path.exists()
    assert store.get("twitch_token") == "tok"
    assert store.get("youtube_api_key") == "key"


def test_refused_entry_keeps_file(tmp_path):
    """LD-6: the file stays byte-identical."""
    path = _plaintext(tmp_path, {"twitch_token": "tok", "youtube_api_key": "key"})
    before = path.read_bytes()
    store = _store(tmp_path, _RefusingKeyring("youtube_api_key"), [])
    assert store.migrate_file_to_keyring() is False
    assert path.read_bytes() == before


def test_migration_verifies_by_reading_back(tmp_path):
    """Review Focus 2: a keyring that accepts but can't read back keeps the file."""
    path = _plaintext(tmp_path, {"twitch_token": "tok"})
    store = _store(tmp_path, _ForgetfulKeyring(), [])
    assert store.migrate_file_to_keyring() is False
    assert path.exists()


def test_no_file_no_change(tmp_path):
    store = _store(tmp_path, _MemoryKeyring(), [])
    assert store.migrate_file_to_keyring() is False
    assert not (tmp_path / "secrets.json").exists()


def test_no_keyring_keeps_file(tmp_path):
    path = _plaintext(tmp_path, {"twitch_token": "tok"})
    store = _store(tmp_path, None, [])
    assert store.migrate_file_to_keyring() is False
    assert path.exists()


def test_keyring_write_clears_stale_file_entry(tmp_path):
    """A keyring write drops the file's older copy, so no migration restores a stale token."""
    path = _plaintext(tmp_path, {"twitch_token": "old", "youtube_api_key": "key"})
    keyring = _MemoryKeyring()
    store = _store(tmp_path, keyring, [])
    store.set("twitch_token", "new")
    assert json.loads(path.read_text(encoding="utf-8")) == {"youtube_api_key": "key"}
    assert store.migrate_file_to_keyring() is True
    assert store.get("twitch_token") == "new"


def test_unreadable_file_is_not_deleted(tmp_path):
    """Final review #8: a secrets.json that can't be parsed is left alone."""
    path = tmp_path / "secrets.json"
    path.write_text("{not json", encoding="utf-8")
    store = _store(tmp_path, _MemoryKeyring(), [])
    assert store.migrate_file_to_keyring() is False
    assert path.exists()


def test_tests_never_touch_the_real_keychain():
    """Every test runs on an in-memory keyring, never the developer's Keychain."""
    import keyring

    assert type(keyring.get_keyring()).__name__ == "_MemoryKeyring"


@pytest.mark.parametrize("content", [pytest.param("{}", id="AVF-107"), pytest.param("", id="zero-bytes")])
def test_empty_secrets_file_deleted(tmp_path, content):
    """AVF-107: an empty secrets.json is deleted once the keyring works."""
    path = tmp_path / "secrets.json"
    path.write_text(content)
    store = _store(tmp_path, _MemoryKeyring(), [])
    assert store.migrate_file_to_keyring()
    assert not path.exists()


def test_unreadable_secrets_file_kept(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_text("{not json")
    store = _store(tmp_path, _MemoryKeyring(), [])
    assert not store.migrate_file_to_keyring()
    assert path.exists()
