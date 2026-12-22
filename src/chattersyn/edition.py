"""Which build this is (the Mac App Store bundle or any other) and its App Store
storefront. The bundle's runtime hook sets APP_STORE before the app starts: call
is_app_store(), never copy APP_STORE with `from chattersyn.edition import APP_STORE`."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys

APP_STORE = False
BUNDLE_ID = "net.redcyberdragon.ChatterSyn"
# The App Store build's YouTube API key: empty in the source; the App Store CI job's
# runtime hook sets it from the APPSTORE_YOUTUBE_API_KEY secret. Never commit a key.
APP_STORE_YOUTUBE_KEY = ""


def is_app_store() -> bool:
    """True in the App Store build (App Store, TestFlight, CI smoke and local test builds)."""
    return APP_STORE


def app_store_youtube_key() -> str:
    """The built-in YouTube key for public reads: "" in every build but the App Store one."""
    return APP_STORE_YOUTUBE_KEY if is_app_store() else ""


log = logging.getLogger(__name__)

# The App Store storefront, read from StoreKit with ctypes. App Review guideline 3.1.1(a)
# allows the Ko-fi link only on the United States storefront; unknown counts as not US.
UNITED_STATES = "USA"  # ISO 3166-1 alpha-3, as StoreKit reports it
_STOREKIT = "/System/Library/Frameworks/StoreKit.framework/StoreKit"


def _storekit_country() -> str | None:
    """SKPaymentQueue.defaultQueue.storefront.countryCode, or None when nil."""
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary(_STOREKIT)  # registers SKPaymentQueue with the runtime
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = objc.objc_msgSend  # every message below takes no argument, returns a pointer
    send.restype = ctypes.c_void_p
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    pointer = objc.objc_getClass(b"SKPaymentQueue")
    for selector in (b"defaultQueue", b"storefront", b"countryCode", b"UTF8String"):
        if not pointer:
            return None
        pointer = send(pointer, objc.sel_registerName(selector))
    return ctypes.string_at(pointer).decode("utf-8") if pointer else None


def country_code() -> str | None:
    """The storefront's ISO 3166-1 alpha-3 code ("USA"); None off macOS or unknown."""
    if sys.platform != "darwin":
        return None
    try:
        return _storekit_country()
    except Exception as exc:  # no StoreKit, a changed API …: unknown, so not the US
        log.debug("App Store storefront unavailable: %r", exc)
        return None


def kofi_allowed() -> bool:
    """Whether Settings → About may show the Ko-fi link: always outside the App
    Store build; inside it, only on the United States storefront."""
    if not is_app_store():
        return True
    return country_code() == UNITED_STATES
