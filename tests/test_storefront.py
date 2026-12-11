"""The App Store storefront and where the Ko-fi link may show: MAS-67..70."""

import sys

import pytest

from chattersyn import storefront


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
