"""Licence notices (distribution capability): PRF-50, PRF-52."""

import sys
from email.message import Message as Metadata

import pytest
from gen_notices import _requirement, main, render, runtime_distributions


def _names(dists):
    return {d.metadata["Name"].lower().replace("_", "-") for d in dists}


def test_runtime_packages_have_licence_texts():
    """PRF-50 / PRF-52 on this environment: every runtime package has a licence text,
    Qt for Python carries the LGPL-3.0 and GPL-3.0 texts, dev-only tools are left out."""
    dists = runtime_distributions()
    names = _names(dists)
    assert {"httpx", "keyring", "qasync"} <= names
    assert "chattersyn" not in names
    assert not {"pytest", "ruff", "respx", "pyinstaller"} & names
    text, missing = render(dists)
    assert missing == []
    assert "Qt for Python: " in text and "PySide6" in text
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text
    assert "GNU GENERAL PUBLIC LICENSE" in text
    assert "httpx " in text


def test_markers_are_evaluated_for_this_platform():
    """Review Focus 4: a requirement for another platform is left out."""
    assert _requirement('pywin32-ctypes>=0.2.0; sys_platform == "win32"') == (
        "pywin32-ctypes", sys.platform == "win32")
    assert _requirement('socksio==1.*; extra == "socks"') == ("socksio", False)
    assert _requirement("httpcore==1.*") == ("httpcore", True)
    if sys.platform != "win32":
        assert "pywin32-ctypes" not in _names(runtime_distributions())


class _FakeDist:
    def __init__(self, name):
        self.metadata = Metadata()
        self.metadata["Name"] = name
        self.version = "1.0"
        self.files = []
        self.requires = []

    def locate_file(self, path):  # pragma: no cover - no files
        raise AssertionError


def test_package_without_licence_fails_the_check(tmp_path, monkeypatch, capsys):
    """PRF-52."""
    fake = _FakeDist("nolicence-pkg")
    text, missing = render([fake])
    assert missing == ["nolicence-pkg"]
    import gen_notices
    monkeypatch.setattr(gen_notices, "runtime_distributions", lambda: [fake])
    assert main([str(tmp_path / "notices.txt")]) == 1
    assert "nolicence-pkg" in capsys.readouterr().err


def test_main_writes_the_file(tmp_path):
    out = tmp_path / "build" / "THIRD-PARTY-NOTICES.txt"
    assert main([str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("ChatterSyn includes")


@pytest.mark.parametrize("argv", [[], ["a", "b"]])
def test_usage(argv):
    assert main(argv) == 2


def test_builds_ship_the_notices():
    """PRF-50: the PyInstaller spec and the Flatpak manifest generate and ship them."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    spec = (root / "chattersyn.spec").read_text()
    assert "from gen_notices import main as write_notices" in spec
    assert '"Contents" / "Resources"' in spec and "THIRD-PARTY-NOTICES.txt" in spec
    manifest = (root / "packaging/flatpak/net.redcyberdragon.ChatterSyn.yml").read_text()
    assert "scripts/gen_notices.py ${FLATPAK_DEST}/share/licenses/${FLATPAK_ID}/" in manifest
    assert "install -Dm644 LICENSE -t ${FLATPAK_DEST}/share/licenses/${FLATPAK_ID}" in manifest


def test_fails_when_chattersyn_itself_is_missing(tmp_path, monkeypatch, capsys):
    """Final review: without ChatterSyn's own metadata the list would hold only the
    Qt entry and still pass — e.g. a wrong PYTHONPATH in the Flatpak build."""
    import gen_notices

    real = gen_notices.metadata.distribution

    def distribution(name):
        if name == "chattersyn":
            raise gen_notices.metadata.PackageNotFoundError(name)
        return real(name)

    monkeypatch.setattr(gen_notices.metadata, "distribution", distribution)
    assert main([str(tmp_path / "notices.txt")]) == 1
    assert "chattersyn" in capsys.readouterr().err
