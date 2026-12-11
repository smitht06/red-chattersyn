"""The Mac App Store storefront: the App Store country the Mac is signed in to.

Read from StoreKit (SKPaymentQueue.defaultQueue.storefront.countryCode) through
ctypes, so no new dependency. Only the App Store build asks: App Review guideline
3.1.1(a) allows its link to an outside payment page (Ko-fi) only on the United
States storefront. An unknown storefront counts as not the US.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys

from . import edition

log = logging.getLogger(__name__)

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
    if not edition.is_app_store():
        return True
    return country_code() == UNITED_STATES
