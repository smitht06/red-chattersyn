"""docs/developer-id-setup.md, the Developer ID checklist (mac-download capability):
DMG-17, DMG-30."""

from __future__ import annotations

import re
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "developer-id-setup.md"


def _text() -> str:
    return DOC.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_checklist_steps_in_order():
    """DMG-17: from creating the certificate (only the Account Holder can) through the
    setup checker to both Developer ID secrets, then an rc to try it."""
    headings = re.findall(r"^### (\d+)\. (.+)$", _text(), flags=re.MULTILINE)
    assert [number for number, _ in headings] == ["1", "2", "3", "4", "5"]
    for (_, heading), word in zip(headings, ("Create", "Export", "Check", "secrets", "release candidate"),
                                  strict=True):
        assert word in heading, heading
    text = _flat(_text())
    for needed in ("Account Holder", "Developer ID Application",
                   "uv run python scripts/appstore_check.py --developer-id-p12", "base64 -i",
                   "DEVELOPER_ID_CERT_P12", "DEVELOPER_ID_CERT_PASSWORD", "APPSTORE_API_KEY_P8",
                   "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID"):
        assert needed in text, needed
    assert text.index("Account Holder") < text.index("--developer-id-p12") < text.index("DEVELOPER_ID_CERT_PASSWORD")


def test_checklist_warnings():
    """DMG-30: release tags fail until both secrets exist; a failed tag is re-run; the
    site's link needs a stable release with the DMG; the certificate is renewed."""
    text = _flat(_text())
    assert "every release tag fails" in text
    assert "Re-run failed jobs" in text
    assert any("Download for Mac" in paragraph and "stable release" in paragraph
               for paragraph in map(_flat, _text().split("\n\n")))
    assert "expires" in text
    assert "## If a release tag fails" in _text() and "## Renewing the certificate" in _text()


def test_private_files_stay_outside_the_repository():
    """release.sh commits every untracked file: the .p12 must never sit in the repo."""
    assert "outside the repository" in _flat(_text())


def test_recovery_for_a_code_fix():
    """DMG-30: Re-run failed jobs runs the tagged commit again, so a fix in the code or
    the workflow needs a new tag; step 5 says how to add an entitlement when the hand
    test finds something the hardened runtime blocks."""
    text = _text()
    failing = _flat(text.split("## If a release tag fails", 1)[1].split("\n## ", 1)[0])
    assert "same commit" in failing and "next release candidate" in failing
    try_it = _flat(text.split("### 5.", 1)[1].split("\n## ", 1)[0])
    assert "--entitlements" in try_it and "Sign (Developer ID)" in try_it
    releasing = _flat((DOC.parent / "releasing.md").read_text(encoding="utf-8"))
    assert "same commit" in releasing and "next release candidate" in releasing
