"""One running copy (app-lifecycle capability): PRF-36, PRF-37, PRF-38."""

import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QWidget

from chattersyn import app as app_module
from chattersyn.core.single_instance import SingleInstance, raise_window


def _pump(until, seconds=3.0):
    """Process Qt events (the test loop is plain asyncio) until `until()` holds."""
    deadline = time.monotonic() + seconds
    while not until() and time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def test_second_launch_hands_over(qapp, tmp_path):
    """PRF-36: the second copy can't take the lock; its notice reaches the first."""
    first = SingleInstance(tmp_path / "chattersyn.lock")
    assert first.acquire()
    raised = []
    first.activation_requested.connect(lambda: raised.append(True))
    second = SingleInstance(tmp_path / "chattersyn.lock")
    try:
        assert not second.acquire()
        assert second.notify_running()
        _pump(lambda: raised)
        assert raised
    finally:
        first.release()


def test_raise_restores_a_minimized_window(qapp):
    """PRF-37."""
    window = QWidget()
    window.show()
    window.setWindowState(Qt.WindowState.WindowMinimized)
    raise_window(window)
    assert not (window.windowState() & Qt.WindowState.WindowMinimized)
    assert window.isVisible()
    window.close()


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_lock_of_a_killed_copy_does_not_block(qapp, tmp_path):
    """PRF-38: a copy that was killed leaves its lock file; the next launch starts."""
    lock = tmp_path / "chattersyn.lock"
    script = textwrap.dedent(f"""
        import sys, time
        from PySide6.QtCore import QCoreApplication, QLockFile
        app = QCoreApplication([])
        f = QLockFile({str(lock)!r})
        f.setStaleLockTime(0)
        assert f.tryLock(0)
        print("locked", flush=True)
        time.sleep(60)
    """)
    child = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "locked"
        os.kill(child.pid, signal.SIGKILL)
        child.wait(10)
    finally:
        if child.poll() is None:
            child.kill()
    assert lock.exists()
    instance = SingleInstance(lock)
    try:
        assert instance.acquire()
    finally:
        instance.release()


def test_run_exits_before_touching_settings(qapp, tmp_path, monkeypatch):
    """Review Focus 2: with a copy running, run() returns 0 before Settings or the window."""
    monkeypatch.setattr(app_module, "config_dir", lambda: tmp_path)
    holder = SingleInstance(tmp_path / "chattersyn.lock")
    assert holder.acquire()

    def forbidden(*args, **kwargs):
        raise AssertionError("must not run with another copy running")

    monkeypatch.setattr(app_module, "MainWindow", forbidden)
    monkeypatch.setattr(app_module.Settings, "load", forbidden)
    monkeypatch.setattr(app_module, "setup_logging", forbidden)
    try:
        assert app_module.run([]) == 0
    finally:
        holder.release()


@pytest.mark.skipif(sys.platform == "win32", reason="Unix PID namespaces")
def test_leftover_lock_with_our_own_pid_does_not_block(qapp, tmp_path):
    """Final review (Flatpak): every sandbox runs the app as the same PID, so a
    crashed copy's lock names a PID that is alive (ours). Nobody holds it, though."""
    from PySide6.QtCore import QLockFile

    probe = QLockFile(str(tmp_path / "probe.lock"))
    assert probe.tryLock(0)
    content = (tmp_path / "probe.lock").read_bytes()  # our PID, app name, host
    probe.unlock()
    lock = tmp_path / "chattersyn.lock"
    lock.write_bytes(content)  # left behind, not held by anyone
    instance = SingleInstance(lock)
    try:
        assert instance.acquire()
    finally:
        instance.release()


def test_live_copy_still_blocks_after_the_stale_check(qapp, tmp_path):
    """The stale-lock removal must never take a lock a running copy holds."""
    first = SingleInstance(tmp_path / "chattersyn.lock")
    assert first.acquire()
    try:
        assert not SingleInstance(tmp_path / "chattersyn.lock").acquire()
        assert (tmp_path / "chattersyn.lock").exists()
    finally:
        first.release()


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="POSIX permissions")
def test_unusable_lock_folder_still_starts(qapp, tmp_path):
    """Final review: a lock that can't be written (permissions, full disk) is not
    "another copy is running" — start without the lock instead of silently quitting."""
    folder = tmp_path / "readonly"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        instance = SingleInstance(folder / "chattersyn.lock")
        assert instance.acquire()
        instance.release()
    finally:
        folder.chmod(0o700)


def test_second_launch_lets_the_first_take_the_foreground_on_windows(qapp, tmp_path, monkeypatch):
    """Final review (Windows): only the process the user just launched may take the
    foreground; it must pass that right on, or the running window only flashes."""
    import ctypes
    import types

    calls = []
    fake = types.SimpleNamespace(user32=types.SimpleNamespace(
        AllowSetForegroundWindow=lambda pid: calls.append(pid) or 1))
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    instance = SingleInstance(tmp_path / "chattersyn.lock")
    assert instance.notify_running()
    assert calls == [-1]  # ASFW_ANY


def test_legacy_settings_migrate_before_the_lock(qapp, tmp_path, monkeypatch):
    """Final review: taking the lock creates the config folder, and the v0.1.x
    migration only runs while that folder doesn't exist — so it must come first."""
    order = []
    monkeypatch.setattr(app_module, "config_dir", lambda: tmp_path / "cfg")
    monkeypatch.setattr(app_module, "_migrate_legacy_config",
                        lambda old, new: order.append("migrate"))

    def acquire(self):
        order.append("lock")
        return False  # another copy runs: run() returns right after

    monkeypatch.setattr(SingleInstance, "acquire", acquire)
    monkeypatch.setattr(SingleInstance, "notify_running", lambda self: True)
    assert app_module.run([]) == 0
    assert order == ["migrate", "lock"]
