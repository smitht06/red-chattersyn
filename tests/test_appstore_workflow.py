"""The App Store job in .github/workflows/build.yml (app-store capability): MAS-18..21,
MAS-32, MAS-33. Text checks: the lock has no YAML parser."""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build.yml"
TAG = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"
READY = "steps.secrets.outputs.ready == 'true'"
# What only a pushed tag may run: Apple secrets, signing, packaging, uploading, preparing.
TAG_ONLY = ("check-secrets", "keychain", "cert-name", "sign-distribution", "productbuild",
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
