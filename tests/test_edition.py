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
