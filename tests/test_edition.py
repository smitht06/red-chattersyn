"""edition: the App Store switch, its storefront and where Ko-fi may show."""

import sys

import pytest

from chattersyn import edition
from chattersyn import edition as storefront

# -- The App Store switch: off in every build but the App Store bundle. ------------------


def test_edition_defaults():
    """A source run is not the App Store build; the App Store bundle ID (MAS-1)."""
    assert edition.is_app_store() is False
    assert edition.BUNDLE_ID == "net.redcyberdragon.ChatterSyn"


def test_switch_is_read_when_asked(monkeypatch):
    """The bundle's runtime hook sets APP_STORE after import; callers must see it."""
    monkeypatch.setattr(edition, "APP_STORE", True)
    assert edition.is_app_store() is True


def test_app_store_key_only_in_the_app_store_build(monkeypatch):
    """AVF-28: the built-in YouTube key is read only in the App Store build."""
    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "BUILTIN")
    assert edition.app_store_youtube_key() == ""
    monkeypatch.setattr(edition, "APP_STORE", True)
    assert edition.app_store_youtube_key() == "BUILTIN"


def test_app_store_key_empty_by_default(monkeypatch):
    """The source never holds a key: CI's App Store job writes it at build time."""
    assert edition.APP_STORE_YOUTUBE_KEY == ""
    monkeypatch.setattr(edition, "APP_STORE", True)
    assert edition.app_store_youtube_key() == ""


def test_light_modules_import_no_qt():
    """edition and sandbox_fix load before Qt, so neither may import PySide6."""
    import subprocess
    import sys
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "src"
    code = (f"import sys; sys.path.insert(0, {str(src)!r}); import chattersyn.edition, "
            "chattersyn.core.sandbox_fix; "
            "print(sorted(m for m in sys.modules if m.startswith('PySide6')))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


# -- The App Store storefront and where the Ko-fi link may show: MAS-67..70. -------------


def _no_read():
    pytest.fail("the storefront was read")


def test_not_macos_is_unknown(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(storefront, "_storekit_country", _no_read)
    assert storefront.country_code() is None


def test_failure_is_unknown(monkeypatch):
    def broken():
        raise OSError("StoreKit unavailable")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(storefront, "_storekit_country", broken)
    assert storefront.country_code() is None


def test_storekit_answer_is_the_country(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(storefront, "_storekit_country", lambda: "USA")
    assert storefront.country_code() == "USA"


@pytest.mark.skipif(sys.platform != "darwin", reason="StoreKit is macOS-only")
def test_real_storekit_call_returns_a_code_or_none():
    """The ctypes calls into StoreKit run without crashing on a real Mac."""
    code = storefront.country_code()
    assert code is None or (len(code) == 3 and code.isalpha())


def test_kofi_allowed_outside_app_store(monkeypatch):
    """MAS-67: every build but the App Store build shows Ko-fi, wherever it runs."""
    monkeypatch.setattr(storefront, "country_code", _no_read)
    assert storefront.kofi_allowed() is True


@pytest.mark.parametrize(("country", "allowed"), [("USA", True), ("GBR", False), (None, False)],
                         ids=["MAS-68-usa", "MAS-69-gbr", "MAS-70-unknown"])
def test_kofi_app_store(monkeypatch, app_store, country, allowed):
    """MAS-68..70: the App Store build shows Ko-fi on the US storefront only."""
    monkeypatch.setattr(storefront, "country_code", lambda: country)
    assert storefront.kofi_allowed() is allowed
