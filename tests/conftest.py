# NOTE: no QT_QPA_PLATFORM override here. Tests run on the native platform;
# most widgets under test are never shown, but the dashboard tests show real
# windows (the dock, the detached window).

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from _venv_fix import unhide_venv_files  # noqa: E402

unhide_venv_files()

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def qapp():
    """Session QApplication. Autouse: the cocoa platform plugin aborts
    intermittently if the first QApplication is created late in a process
    where asyncio/httpx/grpc threads already ran — initialize Qt first."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def app_store(monkeypatch):
    """Run as the App Store build: the switch its bundle's runtime hook sets."""
    from chattersyn import edition

    monkeypatch.setattr(edition, "APP_STORE", True)


@pytest.fixture(autouse=True)
def _delete_leftover_windows(qapp):
    """Tests close() their MainWindows but never delete them, and lambdas on
    child signals keep them alive; every live window is restyled on each
    theme/zoom change and has an app-wide event filter, so leaked windows make
    the suite slower and slower. Delete them after each test."""
    yield
    from PySide6.QtCore import QCoreApplication, QEvent

    for w in qapp.topLevelWidgets():
        if type(w).__name__ in ("MainWindow", "DetachedWindow"):
            w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
