"""The App Store switch: off in every build but the App Store bundle."""

from chattersyn import edition


def test_edition_defaults():
    """A source run is not the App Store build; the App Store bundle ID (MAS-1)."""
    assert edition.is_app_store() is False
    assert edition.BUNDLE_ID == "net.redcyberdragon.ChatterSyn"


def test_switch_is_read_when_asked(monkeypatch):
    """The bundle's runtime hook sets APP_STORE after import; callers must see it."""
    monkeypatch.setattr(edition, "APP_STORE", True)
    assert edition.is_app_store() is True


def test_app_store_key_only_in_the_app_store_build(monkeypatch):
    """AVF-28: the built-in YouTube key is read only in the App Store build, even if
    the constant were set in another build."""
    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "BUILTIN")
    assert edition.app_store_youtube_key() == ""
    monkeypatch.setattr(edition, "APP_STORE", True)
    assert edition.app_store_youtube_key() == "BUILTIN"


def test_app_store_key_empty_by_default(monkeypatch):
    """The source never holds a key: CI's App Store job writes it at build time."""
    assert edition.APP_STORE_YOUTUBE_KEY == ""
    monkeypatch.setattr(edition, "APP_STORE", True)
    assert edition.app_store_youtube_key() == ""
