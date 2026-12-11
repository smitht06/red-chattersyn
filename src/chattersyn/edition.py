"""Which build this is: ChatterSyn.app from the Mac App Store, or any other.

``APP_STORE`` is False everywhere except inside the App Store bundle, whose
PyInstaller runtime hook (packaging/appstore/rthook_app_store.py) sets it to True
before the app starts. Nothing at run time (environment, settings) changes it.

Ask ``is_app_store()`` where the answer is needed; never copy ``APP_STORE`` with
``from chattersyn.edition import APP_STORE``, which would keep the import-time value.
"""

from __future__ import annotations

APP_STORE = False
BUNDLE_ID = "net.redcyberdragon.ChatterSyn"


def is_app_store() -> bool:
    """True in the App Store build (App Store, TestFlight, CI smoke and local test builds)."""
    return APP_STORE
