"""Sandbox smoke test of the App Store build (app-store capability): MAS-5, MAS-6, MAS-7,
MAS-32. Fake apps are /bin/sh scripts at APP/Contents/MacOS/chattersyn, so these tests
run on Linux CI too."""

from __future__ import annotations

import http.server
import json
import os
import socket
import threading

import appstore_smoke
import pytest
from appstore_smoke import (
    CONTAINER_ID,
    container_problems,
    enable_overlay,
    overlay_answers,
    second_copy_exits,
)


def _fake_app(tmp_path, script: str):
    app = tmp_path / "ChatterSyn.app"
    binary = app / "Contents" / "MacOS" / "chattersyn"
    binary.parent.mkdir(parents=True)
    binary.write_text(f"#!/bin/sh\n{script}\n")
    binary.chmod(0o755)
    return app, [str(binary), "--demo"]


def _container(home):
    return home / "Library" / "Containers" / CONTAINER_ID / "Data" / "Library"


def _ran_in_container(home):
    config = _container(home) / "Preferences" / "ChatterSyn" / "chattersyn"
    config.mkdir(parents=True)
    (config / "chattersyn.lock").write_text("1234")
    (_container(home) / "Application Support" / "ChatterSyn" / "chattersyn" / "diagnostics").mkdir(parents=True)


def test_early_exit_fails(tmp_path, capsys):
    """MAS-32."""
    app, _ = _fake_app(tmp_path, "exit 3")
    assert appstore_smoke.main([str(app)], seconds=0.5, home=tmp_path / "home") == 1
    assert "app exited early" in capsys.readouterr().out


def test_container_problems(tmp_path):
    """MAS-7."""
    home = tmp_path / "home"
    _ran_in_container(home)
    assert container_problems(home) == []

    for outside in ("Library/Preferences/ChatterSyn", "Library/Application Support/ChatterSyn",
                    "Library/Caches/ChatterSyn"):
        (home / outside).mkdir(parents=True)
        [problem] = container_problems(home)
        assert outside in problem
        (home / outside).rmdir()


def test_container_needs_the_lock_and_log(tmp_path):
    """MAS-7: an app that didn't run in its container leaves no lock or log there."""
    home = tmp_path / "home"
    _ran_in_container(home)
    (_container(home) / "Preferences" / "ChatterSyn" / "chattersyn" / "chattersyn.lock").unlink()
    [problem] = container_problems(home)
    assert "chattersyn.lock" in problem
    assert len(container_problems(tmp_path / "empty-home")) == 2


def test_second_copy_that_stays_fails(tmp_path):
    """MAS-6: a second copy must hand over to the first and exit 0; one that stays is
    killed."""
    pid_file = tmp_path / "pid"
    _, staying = _fake_app(tmp_path / "a", f'echo $$ > "{pid_file}"; exec sleep 30')
    assert second_copy_exits(staying, dict(os.environ), timeout=0.5) is False
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)

    _, leaving = _fake_app(tmp_path / "b", "exit 0")
    assert second_copy_exits(leaving, dict(os.environ)) is True
    _, failing = _fake_app(tmp_path / "c", "exit 2")
    assert second_copy_exits(failing, dict(os.environ)) is False


def test_enable_overlay_keeps_other_settings(tmp_path):
    """MAS-5."""
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"theme": "light", "browser_source": {"port": 17830}}))
    enable_overlay(settings)
    assert json.loads(settings.read_text()) == {
        "theme": "light", "browser_source": {"port": 17830, "enabled": True},
        "terms": {"agreed": True}}

    missing = tmp_path / "new" / "settings.json"
    enable_overlay(missing)
    assert json.loads(missing.read_text()) == {"browser_source": {"enabled": True},
                                               "terms": {"agreed": True}}


def test_overlay_launch_has_agreed_to_the_terms(tmp_path):
    """v0.10.19's CI: the App Store build stops at the terms window until they're agreed
    to, so the browser-source launch never started the source. The smoke test agrees
    for it, as a user did at the first launch; the app reads the same key."""
    from chattersyn.config.settings import Settings
    from chattersyn.ui import terms_window

    path = tmp_path / "settings.json"
    enable_overlay(path)
    settings = Settings(json.loads(path.read_text()))
    assert settings.get(terms_window.AGREED_KEY) is True


class _Chat(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server's name)
        self.send_response(200 if self.path == "/chat" else 404)
        self.end_headers()
        self.wfile.write(b"<html></html>")

    def log_message(self, *args):
        pass


def test_overlay_answers(tmp_path):
    """MAS-5: the browser source answers on localhost."""
    server = http.server.HTTPServer(("127.0.0.1", 0), _Chat)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        assert overlay_answers(f"http://localhost:{port}/chat") is True
        assert overlay_answers(f"http://localhost:{port}/other", timeout=0.5) is False
    finally:
        server.shutdown()
        server.server_close()

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed = probe.getsockname()[1]
    assert overlay_answers(f"http://localhost:{closed}/chat", timeout=0.5) is False
