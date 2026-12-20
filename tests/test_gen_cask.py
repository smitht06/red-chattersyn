"""Cask-generation tests (template substitution, no brew required)."""

from pathlib import Path

import pytest
from gen_cask import generate

SHA = "0" * 64


def test_generate_substitutes_and_copies_readme(tmp_path: Path):
    """DMG-12, DMG-13: the cask downloads the release's DMG and installs the same
    chattersyn.app the zip did, so `brew upgrade` replaces a zip-installed copy."""
    out = tmp_path / "tap"
    generate("0.4.1", SHA, out)

    cask = (out / "Casks" / "chattersyn.rb").read_text()
    assert 'version "0.4.1"' in cask
    assert f'sha256 "{SHA}"' in cask
    assert "__" not in cask  # no placeholders left
    # brew interpolates #{version} into the url at install time, so the
    # literal stays in the cask and the version lands only in the stanza.
    assert ('url "https://github.com/smitht06/red-chattersyn/releases/download/v#{version}/'
            'chattersyn-#{version}-macos-arm64.dmg"') in cask
    assert ".zip" not in cask
    assert '  app "chattersyn.app"\n' in cask

    readme = (out / "README.md").read_text()
    assert "brew tap smitht06/chattersyn" in readme


def test_generate_rejects_bad_sha256(tmp_path: Path):
    with pytest.raises(ValueError, match="invalid sha256"):
        generate("0.4.1", "not-a-hash", tmp_path / "tap")


def test_generate_rejects_leftover_placeholders(tmp_path: Path, monkeypatch):
    tpl = tmp_path / "tpl"
    (tpl / "Casks").mkdir(parents=True)
    (tpl / "Casks" / "chattersyn.rb").write_text('cask "__OTHER__"')
    (tpl / "README.md").write_text("readme")
    monkeypatch.setattr("gen_cask.TEMPLATE_DIR", tpl)
    with pytest.raises(ValueError, match="placeholders remain"):
        generate("0.4.1", SHA, tmp_path / "tap")


def test_zap_removes_every_folder(tmp_path: Path):
    """PRF-56: zap trashes Preferences, Application Support and Caches."""
    generate("0.4.1", SHA, tmp_path / "tap")
    cask = (tmp_path / "tap" / "Casks" / "chattersyn.rb").read_text()
    for folder in ("~/Library/Application Support/ChatterSyn", "~/Library/Caches/ChatterSyn",
                   "~/Library/Preferences/ChatterSyn"):
        assert f'"{folder}"' in cask


def test_tap_readme_says_notarized(tmp_path: Path):
    """DMG-14: the tap's README says the app is signed with a Developer ID and notarized,
    and gives no right-click → Open or other Gatekeeper step."""
    generate("0.4.1", SHA, tmp_path / "tap")
    readme = (tmp_path / "tap" / "README.md").read_text().lower()
    assert "signed with a developer id" in readme and "notarized by apple" in readme
    for gone in ("ad-hoc", "right-click", "gatekeeper", "not notarized"):
        assert gone not in readme, gone


def test_app_targets_apple_silicon_like_the_cask(tmp_path: Path):
    """The cask installs only on Apple silicon, so every Mac build names arm64 instead
    of taking the build machine's chip (PyInstaller's default): on an Intel machine the
    build then fails instead of making an Intel-only app the cask can't install."""
    generate("0.4.1", SHA, tmp_path / "tap")
    cask = (tmp_path / "tap" / "Casks" / "chattersyn.rb").read_text()
    assert "  depends_on arch: :arm64\n" in cask
    spec = (Path(__file__).resolve().parent.parent / "chattersyn.spec").read_text()
    assert 'target_arch="arm64" if sys.platform == "darwin" else None,' in spec
