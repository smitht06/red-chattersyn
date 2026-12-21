"""The build job's macOS leg in .github/workflows/build.yml (mac-download capability):
Developer ID signing and notarizing on pushed v* tags, ad hoc signing otherwise, the
DMG always. Text checks (the lock has no YAML parser); the keychain step's script runs
under bash with stand-ins for macOS's tools."""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
from pathlib import Path

import appstore_ci
import pytest
from mac_download import REQUIRED_SECRETS
from test_appstore_check import DEVID_CN, DEVID_PASSWORD, _devid_p12
from test_appstore_workflow import (
    FAKE_OPENSSL,
    FAKE_SECURITY,
    TAG,
    WORKFLOW,
    _job_header,
    _jobs,
    _run_script,
    _step_if,
    _steps,
)

MAC = "runner.os == 'macOS'"
DMG = "dist/chattersyn-${{ env.APP_VERSION }}-${{ matrix.artifact }}.dmg"
TAG_TOOLS = re.compile(r"mac_download\.py (check-secrets|sign|notarize|gatekeeper)")
CLEANUP = "Remove the Developer ID keychain and files"


def _build() -> str:
    return _jobs()["build"]


def _named(name: str) -> str:
    [step] = [step for step in _steps(_build()) if step.startswith(f"name: {name}\n")]
    return step


def _index(name: str) -> int:
    steps = _steps(_build())
    return steps.index(_named(name)) if not name.startswith("uses: ") else \
        next(i for i, step in enumerate(steps) if step.startswith(name))


def test_tag_steps_only_on_pushed_tags():
    """DMG-11: Apple secrets, Developer ID signing, notarizing and the Gatekeeper check
    run only on a pushed v* tag; every other run signs ad hoc and still builds the DMG."""
    tag_steps = 0
    for step in _steps(_build()):
        if step.startswith(f"name: {CLEANUP}\n"):
            continue
        if TAG_TOOLS.search(step) or "DEVELOPER_ID_" in step or "secrets." in step:
            assert _step_if(step) == f"{MAC} && {TAG}", step
            tag_steps += 1
    assert tag_steps == 6  # secrets, keychain, sign, notarize app, sign + notarize DMG, Gatekeeper
    assert _step_if(_named(CLEANUP)) == f"always() && {MAC} && {TAG}"
    adhoc = _named("Sign (macOS ad-hoc)")
    assert _step_if(adhoc) == f"{MAC} && !({TAG})"
    assert "codesign --force --deep --sign - dist/chattersyn.app" in adhoc
    assert _step_if(_named("Package (macOS DMG)")) == MAC
    assert _step_if(_named("Fixed-name copy (macOS)")) == MAC


def test_tag_step_order():
    """DMG-6, DMG-1: the smoke test runs the signed app (ad hoc or Developer ID); then the
    app is notarized and stapled before it goes into the DMG, the DMG is signed and
    notarized, Gatekeeper checks both, and only then is ChatterSyn.dmg copied and uploaded."""
    smoke = _index("Smoke test (12s --demo, must stay alive)")
    assert _index("Sign (macOS ad-hoc)") < smoke
    assert _index("Developer ID secrets") < _index("Developer ID keychain") < _index("Sign (Developer ID)") < smoke
    order = [smoke, _index("Notarize the app"), _index("Package (macOS DMG)"), _index("Sign and notarize the DMG"),
             _index("Gatekeeper check"), _index("Fixed-name copy (macOS)"), _index("uses: actions/upload-artifact"),
             _index(CLEANUP)]
    assert order == sorted(order)
    dmg_step = _named("Sign and notarize the DMG")
    assert dmg_step.index("mac_download.py sign") < dmg_step.index("mac_download.py notarize")
    assert "mac_download.py sign dist/chattersyn.app --identity \"$DEVID_CN\"" in _named("Sign (Developer ID)")


def test_only_these_secrets():
    """DMG-7: the build job reads the Developer ID certificate, its password and the App
    Store Connect API key, nothing else."""
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", _build())) == set(REQUIRED_SECRETS)
    assert "check-secrets" in _named("Developer ID secrets")
    for name in REQUIRED_SECRETS:
        assert f"{name}: ${{{{ secrets.{name} }}}}" in _named("Developer ID secrets"), name


def test_no_macos_zip_and_both_dmgs_uploaded():
    """DMG-1, DMG-2: the macOS leg makes the versioned DMG and ChatterSyn.dmg, a copy of
    it, and uploads both; the zip is gone."""
    assert "ditto -c -k" not in _build()
    assert f'mac_download.py dmg dist/chattersyn.app "{DMG}"' in _named("Package (macOS DMG)")
    assert f'cp "{DMG}" dist/ChatterSyn.dmg' in _named("Fixed-name copy (macOS)")
    [upload] = [step for step in _steps(_build()) if step.startswith("uses: actions/upload-artifact")]
    assert "dist/chattersyn-*" in upload and "dist/ChatterSyn.dmg" in upload


def test_macos_tag_timeout():
    """D15: a tag's macOS leg may take 120 minutes (two notary waits); everything else 45."""
    assert ("    timeout-minutes: ${{ matrix.artifact == 'macos-arm64' && github.event_name == 'push' "
            "&& startsWith(github.ref, 'refs/tags/v') && 120 || 45 }}\n") in _job_header(_build()) + "\n"


def test_cleanup_removes_every_file():
    """The Developer ID .p12, the API key and the intermediates live in RUNNER_TEMP only
    during the run: the last step deletes every one and the keychain."""
    written = set(re.findall(r'> "\$RUNNER_TEMP/([^"]+)"', _build()))
    written |= set(re.findall(r'-o "\$RUNNER_TEMP/([^"]+)"', _build()))
    assert {"developer-id.p12", "notary_key.p8", "DeveloperIDG2CA.cer", "DeveloperIDCA.cer"} <= written
    cleanup = _named(CLEANUP)
    for name in written:
        assert f'"$RUNNER_TEMP/{name}"' in cleanup, name
    assert 'security delete-keychain "$RUNNER_TEMP/developer-id.keychain-db"' in cleanup


def test_cert_name_reads_the_developer_id_certificate(tmp_path, monkeypatch, capsys):
    """The keychain step names the signing identity with the App Store job's cert-name."""
    p12 = tmp_path / "developer-id.p12"
    _devid_p12(p12)
    monkeypatch.setenv("P12_PASSWORD", DEVID_PASSWORD)
    assert appstore_ci.main(["cert-name", str(p12)]) == 0
    assert capsys.readouterr().out.strip() == DEVID_CN


# The keychain step, run as GitHub does (bash -e). A stand-in .p12 or .cer is the text
# "key=<key> cert=<name>" (see FAKE_SECURITY).
FAKE_UV = r"""#!/bin/bash
echo "uv $* P12_PASSWORD=$P12_PASSWORD" >> "$FAKE_STATE/calls"
[ "$3 $4" = "scripts/appstore_ci.py cert-name" ] || exit 2
echo "Developer ID Application: Red (TEAM123456)"
"""
FAKE_CURL = r"""#!/bin/bash
echo "curl $*" >> "$FAKE_STATE/calls"
url="" out=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; https://*) url="$1" ;; esac
  shift
done
[ -n "$url" ] && [ -n "$out" ] || exit 22
name="${url##*/}"
[ "$name" = "${FAKE_CURL_FAIL:-}" ] && exit 22
echo "cert=${name%.cer}" > "$out"
"""
P8 = "-----BEGIN PRIVATE KEY-----\nnot-a-real-key\n-----END PRIVATE KEY-----"
P12_TEXT = "key=K9 cert=developer-id"


def _keychain(tmp_path: Path, curl_fail: str = "") -> tuple[subprocess.CompletedProcess, Path]:
    if shutil.which("bash") is None or shutil.which("base64") is None:
        pytest.skip("needs bash and base64")
    tools, state, temp = tmp_path / "bin", tmp_path / "state", tmp_path / "runner_temp"
    for folder in (tools, state, temp):
        folder.mkdir()
    for name, text in (("security", FAKE_SECURITY), ("uv", FAKE_UV), ("curl", FAKE_CURL),
                       ("openssl", FAKE_OPENSSL)):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(_run_script(_named("Developer ID keychain")))
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "RUNNER_TEMP": str(temp),
           "GITHUB_ENV": str(tmp_path / "github_env"), "FAKE_STATE": str(state),
           "DEVELOPER_ID_CERT_P12": base64.b64encode(P12_TEXT.encode()).decode(),
           "DEVELOPER_ID_CERT_PASSWORD": "devid-pw", "APPSTORE_API_KEY_P8": P8,
           "FAKE_CURL_FAIL": curl_fail}
    result = subprocess.run(["bash", "-e", str(script)], env=env, cwd=tmp_path, capture_output=True, text=True)
    return result, state


def test_keychain_step(tmp_path):
    """DMG-8 context: the step decodes the .p12 and imports it for codesign with both
    Developer ID intermediates (G2 and the previous sub-CA), writes the API key for
    notarytool and hands the identity and keychain to later steps, printing no secret."""
    result, state = _keychain(tmp_path)
    assert result.returncode == 0, result.stderr
    calls = (state / "calls").read_text().splitlines()
    imports = [call for call in calls if call.startswith("security import ")]
    assert [call.split()[2].rsplit("/", 1)[1] for call in imports] == [
        "developer-id.p12", "DeveloperIDG2CA.cer", "DeveloperIDCA.cer"]
    assert "-f pkcs12 -P devid-pw -T /usr/bin/codesign" in imports[0]
    assert (state / "certs").read_text().split() == ["developer-id", "DeveloperIDG2CA", "DeveloperIDCA"]
    assert "curl -fsSL --retry 2 --retry-all-errors https://www.apple.com/certificateauthority/DeveloperIDG2CA.cer" in "\n".join(calls)
    assert "curl -fsSL --retry 2 --retry-all-errors https://www.apple.com/certificateauthority/DeveloperIDCA.cer" in "\n".join(calls)
    assert any(call.startswith("uv run python scripts/appstore_ci.py cert-name") and "P12_PASSWORD=devid-pw" in call
               for call in calls)
    github_env = (tmp_path / "github_env").read_text().splitlines()
    assert "DEVID_CN=Developer ID Application: Red (TEAM123456)" in github_env
    assert f"DEVID_KEYCHAIN={tmp_path / 'runner_temp' / 'developer-id.keychain-db'}" in github_env
    assert (tmp_path / "runner_temp" / "notary_key.p8").read_text() == P8 + "\n"
    printed = result.stdout + result.stderr
    for secret in ("devid-pw", "not-a-real-key", base64.b64encode(P12_TEXT.encode()).decode()):
        assert secret not in printed


def test_release_only_on_pushed_tags():
    """DMG-28: a run started by hand on a tag rebuilds the DMG ad hoc; only a pushed tag
    may publish, so the release keeps its notarized DMGs."""
    assert re.search(r"^    if: (.*)$", _job_header(_jobs()["release"]), flags=re.MULTILINE).group(1) == TAG


def test_homebrew_hashes_the_remote_dmg():
    """DMG-12: the homebrew job finds the version from the DMG artifact, then waits for
    and hashes the DMG on GitHub, the very file brew downloads."""
    homebrew = _jobs()["homebrew"]
    [locate] = [step for step in _steps(homebrew) if step.startswith("name: Locate macOS DMG\n")]
    assert "id: dmg" in locate and "'chattersyn-*-macos-arm64.dmg'" in locate
    urls = re.findall(r'url="([^"]+)"', homebrew)
    assert len(urls) == 2
    for url in urls:
        assert url.endswith("/releases/download/v${ver}/chattersyn-${ver}-macos-arm64.dmg"), url
    assert '"$RUNNER_TEMP/remote/chattersyn.dmg"' in homebrew
    assert "steps.dmg.outputs.ver" in homebrew and "steps.zip" not in homebrew
    assert ".zip" not in homebrew


# -- app-store-view-only-and-fixes 7.2 ----------------------------------------------------


def test_intermediate_downloads_retry_AVF_108():
    """AVF-108: every download of an Apple intermediate retries a failed try."""
    text = WORKFLOW.read_text(encoding="utf-8")
    downloads = [line for line in text.splitlines() if "certificateauthority/" in line]
    assert len(downloads) == 3
    for line in downloads:
        assert "curl -fsSL --retry 2 --retry-all-errors https://www.apple.com/certificateauthority/" in line


def test_older_intermediate_optional_AVF_109(tmp_path):
    """AVF-109: the older Developer ID intermediate gone → a notice, the step goes on."""
    result, state = _keychain(tmp_path, curl_fail="DeveloperIDCA.cer")
    assert result.returncode == 0, result.stderr
    assert "::notice" in result.stdout and "DeveloperIDCA.cer" in result.stdout
    assert (state / "certs").read_text().split() == ["developer-id", "DeveloperIDG2CA"]


def test_g2_intermediate_still_required(tmp_path):
    result, _ = _keychain(tmp_path, curl_fail="DeveloperIDG2CA.cer")
    assert result.returncode != 0


def _cleanup_calls(tmp_path: Path, step: str) -> list[str]:
    tools, state = tmp_path / "bin", tmp_path / "state"
    for folder in (tools, state):
        folder.mkdir(exist_ok=True)
    (tools / "security").write_text(FAKE_SECURITY)
    (tools / "security").chmod(0o755)
    script = tmp_path / "cleanup.sh"
    script.write_text(_run_script(step))
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "RUNNER_TEMP": "/rt",
           "FAKE_STATE": str(state)}  # no *KEYCHAIN variable: the keychain step failed early
    result = subprocess.run(["bash", "-e", str(script)], env=env, cwd=tmp_path,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return (state / "calls").read_text().splitlines()


def test_cleanup_deletes_keychain_by_path_AVF_110(tmp_path):
    """AVF-110: each cleanup deletes its keychain by its fixed path, even when the
    keychain step failed before handing the path on."""
    if shutil.which("bash") is None:
        pytest.skip("needs bash")
    calls = _cleanup_calls(tmp_path, _named(CLEANUP))
    assert "security delete-keychain /rt/developer-id.keychain-db" in calls
    [appstore] = [s for s in _steps(_jobs()["app-store"]) if "Remove the keychain" in s]
    (tmp_path / "a").mkdir()
    calls = _cleanup_calls(tmp_path / "a", appstore)
    assert "security delete-keychain /rt/appstore.keychain-db" in calls
    for step in (_named(CLEANUP), appstore):
        assert _step_if(step).startswith("always()")
