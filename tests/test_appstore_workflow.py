"""The App Store job in .github/workflows/build.yml (app-store capability): MAS-18..21,
MAS-32, MAS-33. Text checks: the lock has no YAML parser."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build.yml"
TAG = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"
READY = "steps.secrets.outputs.ready == 'true'"
# What only a pushed tag may run: Apple secrets, signing, packaging, uploading, preparing.
TAG_ONLY = ("check-secrets", "keychain", "cert-name", "cert-der", "sign-distribution", "productbuild",
            "altool", "prepare-version")


def _jobs() -> dict[str, str]:
    text = WORKFLOW.read_text(encoding="utf-8")
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _job_header(job: str) -> str:
    return job.split("\n    steps:\n", 1)[0]


def _steps(job: str) -> list[str]:
    return re.split(r"^      - ", job.split("\n    steps:\n", 1)[1], flags=re.MULTILINE)[1:]


def _step_if(step: str) -> str:
    """The step's `if:` expression ('' without one); `>-` blocks are joined."""
    match = re.search(r"^        if: (.*(?:\n {10,}.*)*)", step, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", match.group(1).replace(">-", "")).strip() if match else ""


def _app_store() -> str:
    return _jobs()["app-store"]


def test_app_store_job_runs_on_every_ci_run():
    """MAS-33."""
    header = _job_header(_app_store())
    assert re.search(r"^    runs-on: macos-15$", header, flags=re.MULTILINE)
    assert not re.search(r"^    if:", header, flags=re.MULTILINE)
    for command in ("pyinstaller", "sign-adhoc", "scripts/appstore_smoke.py"):
        [step] = [s for s in _steps(_app_store()) if command in s]
        assert _step_if(step) == "", command


def test_upload_only_on_pushed_tags():
    """MAS-18, MAS-19, MAS-21: every Apple step runs only on a pushed v* tag; all but the
    secrets check and the clean-up also need every secret; only stable tags prepare."""
    found = set()
    for step in _steps(_app_store()):
        hits = [word for word in TAG_ONLY if word in step]
        if not hits:
            continue
        found.update(hits)
        condition = _step_if(step)
        assert TAG in condition, step
        if "check-secrets" not in step and "always()" not in condition:
            assert READY in condition, step
        if "prepare-version" in step:
            assert "!contains(github.ref_name, 'rc')" in condition
    assert found == set(TAG_ONLY)


def test_secrets_check_needs_only_the_tag():
    """MAS-21: the check itself runs on every tag, so missing secrets leave a notice."""
    [step] = [s for s in _steps(_app_store()) if "check-secrets" in s]
    assert _step_if(step) == TAG
    assert "id: secrets" in step


def test_no_job_needs_app_store():
    """MAS-20."""
    for name, job in _jobs().items():
        for needs in re.findall(r"^    needs: (.*)$", job, flags=re.MULTILINE):
            assert "app-store" not in needs, name
        # block-list form: "    needs:" then "      - job" lines
        for block in re.findall(r"^    needs:\n((?:      - .*\n)+)", job, flags=re.MULTILINE):
            assert "app-store" not in block, name


def test_no_job_needs_app_store_sees_block_lists(monkeypatch):
    jobs = {"x": "    runs-on: y\n    needs:\n      - build\n      - app-store\n    steps:\n"}
    import sys
    monkeypatch.setattr(sys.modules[__name__], "_jobs", lambda: jobs)
    with pytest.raises(AssertionError):
        test_no_job_needs_app_store()


def test_smoke_runs_after_adhoc_signing():
    """MAS-32."""
    job = _app_store()
    sign = job.index("appstore_bundle.py sign-adhoc")
    check = job.index("appstore_bundle.py check", sign)
    smoke = job.index("scripts/appstore_smoke.py", check)
    assert sign < check < smoke


def test_build_number_from_the_run():
    """MAS-2, MAS-3: CFBundleVersion is <run number>.<run attempt>."""
    job = _app_store()
    assert "${{ github.run_number }}.${{ github.run_attempt }}" in job
    assert "CHATTERSYN_APP_STORE" in job and "--distpath dist/appstore" in job


def test_listing_push_not_in_ci():
    """ALP-2: the listing push runs only by hand on the developer's Mac; no job runs it,
    so CI still writes only What's New."""
    assert "appstore_listing" not in WORKFLOW.read_text(encoding="utf-8")


# The keychain step's own script, run by bash with stand-ins for macOS's security, curl,
# openssl and uv. A stand-in .p12 or .cer file is the text "key=<key> cert=<name>".
FAKE_SECURITY = r"""#!/bin/bash
echo "security $*" >> "$FAKE_STATE/calls"
case "$1" in
  import)
    name="${2##*/}"
    if [ "$name" = "${FAKE_FAIL:-}" ]; then
      echo "security: SecKeychainItemImport: MAC verification failed during PKCS12 import (wrong password?)" >&2
      exit 1
    fi
    content="$(cat "$2")"
    key="$(sed -n 's/.*key=\([^ ]*\).*/\1/p' <<< "$content")"
    cert="$(sed -n 's/.*cert=\([^ ]*\).*/\1/p' <<< "$content")"
    duplicate="security: SecKeychainItemImport: The specified item already exists in the keychain."
    if [ -n "$key" ]; then
      # macOS 15: a private key the keychain already holds stops the import before its certificate
      if grep -qx "$key" "$FAKE_STATE/keys" 2>/dev/null; then echo "$duplicate" >&2; exit 1; fi
      echo "$key" >> "$FAKE_STATE/keys"
    elif grep -qx "$cert" "$FAKE_STATE/certs" 2>/dev/null; then
      echo "$duplicate" >&2; exit 1
    fi
    grep -qx "$cert" "$FAKE_STATE/certs" 2>/dev/null || echo "$cert" >> "$FAKE_STATE/certs"
    if [ -z "$key" ]; then echo "1 certificate imported."; fi  # a .p12 import prints nothing
    ;;
  list-keychains)
    case " $* " in *" -s "*) ;; *) echo '    "/Users/runner/Library/Keychains/login.keychain-db"' ;; esac
    ;;
esac
exit 0
"""
FAKE_UV = r"""#!/bin/bash
echo "uv $* P12_PASSWORD=$P12_PASSWORD" >> "$FAKE_STATE/calls"
[ "$3 $4" = "scripts/appstore_ci.py cert-der" ] || exit 2
sed -n 's/.*\(cert=[^ ]*\).*/\1/p' "$5" > "$6"
"""
FAKE_CURL = r"""#!/bin/bash
echo "curl $*" >> "$FAKE_STATE/calls"
while [ $# -gt 0 ]; do
  if [ "$1" = "-o" ]; then echo "cert=wwdr-g3" > "$2"; exit 0; fi
  shift
done
exit 22
"""
FAKE_OPENSSL = "#!/bin/bash\necho 0123456789abcdef\n"


def _run_script(step: str) -> str:
    """The step's `run: |` block, unindented."""
    lines = []
    for line in step.split("        run: |\n", 1)[1].splitlines():
        if line.strip() and not line.startswith(" " * 10):
            break
        lines.append(line[10:])
    return "\n".join(lines) + "\n"


def _keychain_step(tmp_path: Path, installer_key: str, fail: str = "") -> tuple[subprocess.CompletedProcess, Path]:
    """Run the keychain step as GitHub does (bash -e) with dist.p12 holding key K1."""
    if shutil.which("bash") is None:
        pytest.skip("needs bash")
    tools, state, temp = tmp_path / "bin", tmp_path / "state", tmp_path / "runner_temp"
    for folder in (tools, state, temp):
        folder.mkdir()
    for name, text in (("security", FAKE_SECURITY), ("uv", FAKE_UV), ("curl", FAKE_CURL),
                       ("openssl", FAKE_OPENSSL)):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    (temp / "dist.p12").write_text("key=K1 cert=dist")
    (temp / "installer.p12").write_text(f"key={installer_key} cert=installer")
    [step] = [s for s in _steps(_app_store()) if "Temporary keychain" in s]
    script = tmp_path / "step.sh"
    script.write_text(_run_script(step))
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "RUNNER_TEMP": str(temp),
           "GITHUB_ENV": str(tmp_path / "github_env"), "FAKE_STATE": str(state), "FAKE_FAIL": fail,
           "APPSTORE_DIST_CERT_PASSWORD": "dist-pw", "APPSTORE_INSTALLER_CERT_PASSWORD": "installer-pw"}
    result = subprocess.run(["bash", "-e", str(script)], env=env, cwd=tmp_path, capture_output=True, text=True)
    return result, state


def _imports(state: Path) -> list[str]:
    calls = (state / "calls").read_text().splitlines()
    return [call.split()[2].rsplit("/", 1)[1] for call in calls if call.startswith("security import ")]


def test_keychain_takes_certificates_that_share_a_key(tmp_path):
    """Both certificates made from one certificate request hold the same private key. macOS
    15 refuses the installer .p12's copy of it (run 48976391827); the step goes on and
    imports the installer certificate on its own, so the keychain has both certificates."""
    result, state = _keychain_step(tmp_path, installer_key="K1")
    assert result.returncode == 0, result.stderr
    assert _imports(state) == ["dist.p12", "installer.p12", "installer.cer", "AppleWWDRCAG3.cer"]
    assert (state / "keys").read_text().split() == ["K1"]
    assert (state / "certs").read_text().split() == ["dist", "installer", "wwdr-g3"]
    assert "uv run python scripts/appstore_ci.py cert-der" in (state / "calls").read_text()
    assert "P12_PASSWORD=installer-pw" in (state / "calls").read_text()
    assert f"KEYCHAIN={tmp_path / 'runner_temp' / 'appstore.keychain-db'}" in (tmp_path / "github_env").read_text()


def test_keychain_takes_certificates_with_their_own_keys(tmp_path):
    """With two keys the installer .p12 brings its certificate, and importing it again on
    its own finds it already there: that's fine."""
    result, state = _keychain_step(tmp_path, installer_key="K2")
    assert result.returncode == 0, result.stderr
    assert (state / "keys").read_text().split() == ["K1", "K2"]
    assert (state / "certs").read_text().split() == ["dist", "installer", "wwdr-g3"]
    assert "already in the keychain: installer.cer" in result.stdout


def test_keychain_stops_on_other_import_errors(tmp_path):
    """Only "already exists" is accepted: a wrong password still fails the step, with
    security's message in the log."""
    result, state = _keychain_step(tmp_path, installer_key="K2", fail="installer.p12")
    assert result.returncode != 0
    assert "MAC verification failed" in result.stderr
    assert _imports(state) == ["dist.p12", "installer.p12"]
    assert not (tmp_path / "github_env").exists()


def test_cleanup_removes_every_apple_file():
    """The last step deletes every file the job writes into RUNNER_TEMP."""
    [step] = [s for s in _steps(_app_store()) if "Remove the keychain" in s]
    written = set(re.findall(r'> "\$RUNNER_TEMP/([^"]+)"', _app_store()))
    written |= set(re.findall(r'-o "\$RUNNER_TEMP/([^"]+)"', _app_store()))
    written |= set(re.findall(r'cert-der "\$RUNNER_TEMP/[^"]+" "\$RUNNER_TEMP/([^"]+)"', _app_store()))
    assert {"dist.p12", "installer.p12", "ChatterSyn.provisionprofile", "AppleWWDRCAG3.cer",
            "installer.cer"} <= written
    for name in written:
        assert f'"$RUNNER_TEMP/{name}"' in step, name


# -- the built-in YouTube key (app-store-view-only-and-fixes 7.1) ------------------------


def test_only_app_store_job_has_key_AVF_41():
    """AVF-41: only the App Store job names the secret; its build step gets it."""
    for name, job in _jobs().items():
        if name != "app-store":
            assert "APPSTORE_YOUTUBE_API_KEY" not in job, name
            assert "CHATTERSYN_APPSTORE_YOUTUBE_KEY" not in job, name
    [build] = [s for s in _steps(_app_store()) if s.startswith("name: Build (App Store)")]
    assert "CHATTERSYN_APPSTORE_YOUTUBE_KEY: ${{ secrets.APPSTORE_YOUTUBE_API_KEY }}" in build


def test_key_check_runs_every_time_before_upload_AVF_39_AVF_40():
    steps = _steps(_app_store())
    names = [s.split("\n", 1)[0] for s in steps]
    [key] = [s for s in steps if s.startswith("name: Built-in YouTube key")]
    assert _step_if(key) == ""
    assert "youtube-key --would-upload" in key
    assert f"{TAG} && {READY} && 'yes' || 'no'" in re.sub(r"\s+", " ", key)
    index = names.index("name: Built-in YouTube key")
    assert names.index("name: Apple secrets") < index
    assert index < next(i for i, s in enumerate(steps) if "altool" in s)


def test_signing_files_ignored_AVF_43():
    """AVF-43: dist.p12 and ChatterSyn.provisionprofile in the repo root are ignored."""
    if shutil.which("git") is None:
        pytest.skip("needs git")
    root = WORKFLOW.parent.parent.parent
    for name in ("dist.p12", "ChatterSyn.provisionprofile"):
        result = subprocess.run(["git", "check-ignore", "-q", name], cwd=root)
        assert result.returncode == 0, name
