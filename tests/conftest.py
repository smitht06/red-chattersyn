# NOTE: no QT_QPA_PLATFORM override here. Tests run on the native platform;
# most widgets under test are never shown, but the dashboard tests show real
# windows (the dock, the detached window).

import contextlib
import inspect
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


@pytest.fixture(autouse=True)
def _memory_keyring():
    """Tests never read or write the developer's real Keychain. A test that builds a
    real (non-demo) window reads its sign-ins through keyring; macOS asked the
    developer for access to the App Store build's items, and the suite waited until
    they answered. Every test gets an empty in-memory keyring instead."""
    import keyring
    import keyring.backend
    import keyring.errors

    class _MemoryKeyring(keyring.backend.KeyringBackend):
        priority = 1

        def __init__(self):
            super().__init__()
            self._data: dict[tuple[str, str], str] = {}

        def get_password(self, service, username):
            return self._data.get((service, username))

        def set_password(self, service, username, password):
            self._data[(service, username)] = password

        def delete_password(self, service, username):
            if self._data.pop((service, username), None) is None:
                raise keyring.errors.PasswordDeleteError(username)

    previous = keyring.get_keyring()
    keyring.set_keyring(_MemoryKeyring())
    yield
    keyring.set_keyring(previous)


@pytest.fixture
def app_store(monkeypatch):
    """Run as the App Store build: the switch its bundle's runtime hook sets."""
    from chattersyn import edition

    monkeypatch.setattr(edition, "APP_STORE", True)


@pytest.fixture(autouse=True)
def _restore_app_look(qapp):
    """theme.apply sets the style, palette and font for the whole app, and many tests
    apply the dark theme without undoing it. On macOS the dark theme makes some
    windows taller, so a later size check depended on test order. Put the app's
    look back after each test."""
    style, palette, font = qapp.style().name(), qapp.palette(), qapp.font()
    yield
    if qapp.style().name() != style:
        qapp.setStyle(style)
    if qapp.palette() != palette:
        qapp.setPalette(palette)
    if qapp.font() != font:
        qapp.setFont(font)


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


@pytest.fixture
def qsettings(tmp_path):
    """A temp-file QSettings, so a window's geometry never touches the real preferences."""
    from PySide6.QtCore import QSettings

    return QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat)


@pytest.fixture
async def make_window(qsettings):
    """`make_window(tabs=None, settings=None)`: a demo MainWindow on the test's QSettings,
    its demo feeds stopped; `tabs` goes into the settings. Closed at teardown, with a
    Helix client a test gave it."""
    import shiboken6

    from chattersyn.config import Settings
    from chattersyn.ui.main_window import MainWindow

    windows = []

    def make(tabs: list[dict] | None = None, settings: dict | None = None) -> MainWindow:
        data = dict(settings or {})
        if tabs is not None:
            data["tabs"] = tabs
        window = MainWindow(Settings(data), demo=True, qsettings=qsettings)
        for feed in list(window.feeds):
            feed.stop()
        window.feeds.clear()
        windows.append(window)
        return window

    yield make
    for window in windows:
        if not shiboken6.isValid(window):
            continue
        for feed in list(window.feeds):
            feed.stop()
        close = getattr(getattr(window.twitch, "helix", None), "close", None)
        if inspect.iscoroutinefunction(close):
            await close()
        window.close()


@pytest.fixture
async def win(make_window):
    """A demo window with one Twitch tab, alice."""
    return make_window([{"twitch_channel": "alice"}])


@pytest.fixture
def bridge_slot():
    """Connect a slot to a bridge signal for one test: `bridge_slot(signal, fn)`.
    The bridge lives for the whole run, so a slot a test leaves connected (a
    lambda above all, which nothing else can disconnect) runs in every later
    test that emits the signal. Disconnect them all after the test."""
    connected = []

    def connect(signal, slot):
        signal.connect(slot)
        connected.append((signal, slot))
        return slot

    yield connect
    for signal, slot in connected:
        with contextlib.suppress(RuntimeError, TypeError):
            signal.disconnect(slot)
