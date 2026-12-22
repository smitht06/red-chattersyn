"""Release helpers: version bumps, CI watch loop, published-package checks
(all network calls faked)."""

import re
from pathlib import Path

import pytest
from release_tools import (
    APT_PACKAGES,
    CASK,
    EXPECTED_ASSETS,
    FIXED_ASSETS,
    REPO_API,
    SUBMIT_REMINDER,
    annotations_url,
    appstore_report,
    apt_version,
    bump,
    cask_version,
    latest_tag,
    missing_assets,
    set_pyproject_version,
    verify,
    verify_report,
    watch,
)

# -- versions -------------------------------------------------------------------------


def test_bump_defaults_to_patch():
    assert bump("0.6.0") == "0.6.1"
    assert bump("v0.6.9", "patch") == "0.6.10"
    assert bump("0.6.3", "minor") == "0.7.0"
    assert bump("0.6.3", "major") == "1.0.0"
    with pytest.raises(ValueError):
        bump("0.6")


def test_latest_tag_orders_by_version_not_text():
    tags = ["v0.5.3", "v0.10.0", "v0.9.1", "v0.3.2 2", "nightly"]
    assert latest_tag(tags) == "v0.10.0"
    assert latest_tag([]) is None


def test_set_pyproject_version_only_touches_project_table():
    text = ('[build-system]\nrequires = ["x"]\n\n[project]\nname = "chattersyn"\n'
            'version = "0.6.0"\n\n[tool.other]\nversion = "9.9.9"\n')
    out = set_pyproject_version(text, "0.6.1")
    assert 'version = "0.6.1"' in out and 'version = "9.9.9"' in out
    assert out.count('"0.6.0"') == 0
    with pytest.raises(ValueError):
        set_pyproject_version(text, "nope")


# -- CI watch ---------------------------------------------------------------------------


def _fake_ci(states):
    """fetch() that walks the tag run through `states` (one per runs poll)."""
    calls = {"n": 0}

    def fetch(url):
        if "/jobs" in url:
            status, conclusion = states[min(calls["n"], len(states)) - 1]
            return {"jobs": [{"name": "build (ubuntu-latest)", "status": status,
                              "conclusion": conclusion}]}
        calls["n"] += 1
        status, conclusion = states[min(calls["n"], len(states)) - 1]
        return {"workflow_runs": [
            {"id": 1, "head_branch": "main", "event": "push", "status": "completed",
             "conclusion": "success"},
            {"id": 7, "head_branch": "v0.6.1", "event": "push", "status": status,
             "conclusion": conclusion, "html_url": "https://example/run/7"},
        ]}
    return fetch


def test_watch_follows_tag_run_until_success():
    out: list[str] = []
    code = watch("v0.6.1", fetch=_fake_ci([("in_progress", None), ("completed", "success")]),
                 sleep=lambda s: None, out=out.append)
    assert code == 0
    assert "run 7 pending" in out[0] and "run 7 success" in out[-1]
    assert "build (ubuntu-latest): success" in out[-1]


def test_watch_reports_failure_and_timeout():
    assert watch("v0.6.1", fetch=_fake_ci([("completed", "failure")]),
                 sleep=lambda s: None, out=lambda s: None) == 1
    ticks = iter(range(0, 10_000, 100))
    assert watch("v0.6.1", fetch=_fake_ci([("in_progress", None)]), timeout=250,
                 sleep=lambda s: None, clock=lambda: next(ticks), out=lambda s: None) == 3


def test_watch_waits_for_run_to_appear():
    polls = {"n": 0}

    def fetch(url):
        if "/jobs" in url:
            return {"jobs": []}
        polls["n"] += 1
        runs = [] if polls["n"] < 3 else [
            {"id": 9, "head_branch": "v0.6.1", "event": "push", "status": "completed",
             "conclusion": "success"}]
        return {"workflow_runs": runs}

    out: list[str] = []
    assert watch("v0.6.1", fetch=fetch, sleep=lambda s: None, out=out.append) == 0
    assert "no CI run yet" in out[0]  # printed once, not every poll
    assert polls["n"] == 3


# -- published packages -------------------------------------------------------------------


def test_apt_and_cask_version_parsing():
    packages = "Package: other\nVersion: 1\n\nPackage: chattersyn\nVersion: 0.6.1\nArchitecture: amd64\n"
    assert apt_version(packages) == "0.6.1"
    assert apt_version("") is None
    assert cask_version('cask "chattersyn" do\n  version "0.6.1"\n  sha256 "x"\n') == "0.6.1"


def _all_assets(version: str) -> list[dict]:
    """Every asset a complete release carries: the versioned files and the fixed names."""
    return ([{"name": f"chattersyn-{version}-{suffix}"} for suffix in EXPECTED_ASSETS]
            + [{"name": name} for name in FIXED_ASSETS])


def test_missing_assets_lists_absent_builds():
    """DMG-15: a release without ChatterSyn.dmg names it among the missing files."""
    release = {"assets": [{"name": "chattersyn-0.6.1-linux-x86_64.deb"},
                          {"name": "chattersyn-0.6.1-macos-arm64.dmg"}]}
    assert missing_assets(release, "0.6.1") == [
        "chattersyn-0.6.1-linux-x86_64.tar.gz", "chattersyn-0.6.1-linux-x86_64.flatpak",
        "chattersyn-0.6.1-windows-x86_64.zip", "ChatterSyn.dmg"]


def test_rc_expects_both_dmgs():
    """DMG-2: a pre-release needs the versioned DMG and ChatterSyn.dmg too."""
    version = "0.10.18rc1"
    release = {"assets": [asset for asset in _all_assets(version) if not asset["name"].endswith(".dmg")]}
    assert missing_assets(release, version) == ["chattersyn-0.10.18rc1-macos-arm64.dmg", "ChatterSyn.dmg"]


def test_verify_all_published_and_stale_packages():
    """DMG-16: both DMGs, every other expected file and no macOS zip: nothing missing."""
    full = {"assets": _all_assets("0.6.1")}
    assert not any(asset["name"].endswith("macos-arm64.zip") for asset in full["assets"])

    def json_ok(url):
        assert url == f"{REPO_API}/releases/tags/v0.6.1"
        return full

    def text(version):
        return lambda url: (f"Package: chattersyn\nVersion: {version}\n" if "Packages" in url
                            else f'  version "{version}"\n')

    assert verify("0.6.1", fetch_json=json_ok, fetch_text=text("0.6.1")) == []
    problems = verify("0.6.1", fetch_json=json_ok, fetch_text=text("0.6.0"))
    assert problems == ["APT index is at 0.6.0, expected 0.6.1",
                        "Homebrew cask is at 0.6.0, expected 0.6.1"]


# -- release candidates -------------------------------------------------------------------


def test_next_prerelease_counts_up_per_version():
    from release_tools import next_prerelease

    assert next_prerelease(["v0.6.0", "v0.7.0"]) == "0.7.1rc1"
    assert next_prerelease(["v0.7.0", "v0.7.1rc1", "v0.7.1rc2"]) == "0.7.1rc3"
    assert next_prerelease(["v0.7.0", "v0.7.1rc4"], "minor") == "0.8.0rc1"
    # A released rc'd version moves the base on: rc tags never count as stable.
    assert next_prerelease(["v0.7.0", "v0.7.1rc1", "v0.7.1"]) == "0.7.2rc1"


def test_latest_tag_and_next_version_ignore_release_candidates():
    from release_tools import latest_tag

    assert latest_tag(["v0.7.0", "v0.7.1rc2"]) == "v0.7.0"
    assert bump(latest_tag(["v0.7.0", "v0.7.1rc2"])) == "0.7.1"  # rc -> final


def test_set_version_accepts_release_candidates():
    text = '[project]\nname = "chattersyn"\nversion = "0.7.0"\n'
    assert 'version = "0.7.1rc1"' in set_pyproject_version(text, "0.7.1rc1")
    with pytest.raises(ValueError):
        set_pyproject_version(text, "0.7.1-beta")


def test_verify_release_candidate_expects_debian_form_and_prerelease_flag():
    version = "0.7.1rc1"
    assets = {"assets": _all_assets(version)}

    def text(url):
        return ("Package: chattersyn\nVersion: 0.7.1~rc1\n" if "Packages" in url
                else f'  version "{version}"\n')

    assert verify(version, fetch_json=lambda url: {**assets, "prerelease": True},
                  fetch_text=text) == []
    problems = verify(version, fetch_json=lambda url: {**assets, "prerelease": False},
                      fetch_text=text)
    assert problems == ["GitHub release v0.7.1rc1 should be marked as a pre-release"]


# -- AppStream metainfo (PRF-55) ----------------------------------------------------------

METAINFO = Path(__file__).resolve().parent.parent / "packaging" / "linux" / \
    "net.redcyberdragon.ChatterSyn.metainfo.xml"


def _newest_release(text):
    import re
    return re.search(r'<release version="([^"]+)" date="([^"]+)"', text).groups()


def test_add_metainfo_release_puts_it_first(tmp_path):
    """PRF-55: the release script adds the version with its date as the newest entry."""
    from release_tools import add_metainfo_release

    # The input is the live file, so the versions must be ones no real release will
    # ever add to it (0.10.13 broke this test the moment v0.10.13 was released).
    copy = tmp_path / "meta.xml"
    copy.write_text(METAINFO.read_text())
    add_metainfo_release(copy, "99.0.0", "2026-12-01")
    assert _newest_release(copy.read_text()) == ("99.0.0", "2026-12-01")
    add_metainfo_release(copy, "99.0.0", "2026-12-02")  # already listed: unchanged
    assert copy.read_text().count('version="99.0.0"') == 1
    add_metainfo_release(copy, "99.0.1rc1", "2026-12-03")
    assert 'version="99.0.1rc1" date="2026-12-03" type="development"' in copy.read_text()


def test_set_version_updates_the_metainfo(tmp_path, monkeypatch):
    import release_tools

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "chattersyn"\nversion = "0.10.12"\n')
    meta = tmp_path / "packaging" / "linux" / METAINFO.name
    meta.parent.mkdir(parents=True)
    meta.write_text(METAINFO.read_text())
    monkeypatch.setattr(release_tools, "ROOT", tmp_path)
    assert release_tools.main(["set-version", "99.0.0"]) == 0
    version, date = _newest_release(meta.read_text())
    assert version == "99.0.0" and len(date) == 10


def test_repo_metainfo_names_the_current_version():
    import tomllib

    pyproject = tomllib.loads((METAINFO.parents[2] / "pyproject.toml").read_text())
    assert _newest_release(METAINFO.read_text())[0] == pyproject["project"]["version"]


# -- App Store job (MAS-59..62) --------------------------------------------------------------

CHECK_RUN = f"{REPO_API}/check-runs/77"


def _store_job(status="completed", conclusion="success", steps=20):
    return {"name": "app-store", "status": status, "conclusion": conclusion,
            "check_run_url": CHECK_RUN, "html_url": "https://example/job/77",
            "steps": [{"status": "completed"}] * steps}


def _notice(title, message):
    return {"annotation_level": "notice", "title": title, "message": message, "path": ".github"}


UPLOAD = _notice("App Store upload", "Uploaded 0.10.17 build 530.1 (TestFlight)")
PREPARED = _notice("App Store version", "Prepared 0.10.17")


def _github(version, job, notes, *, tag_run=True):
    """fetch_json for verify: the release, the tag's run, its jobs (`job` among them
    unless None) and the app-store job's annotations."""
    release = {"assets": _all_assets(version),
               "prerelease": "rc" in version}

    def fetch(url):
        if url == f"{REPO_API}/releases/tags/v{version}":
            return release
        if url.endswith("/annotations"):
            assert url == annotations_url(job) == f"{CHECK_RUN}/annotations"
            return notes
        if url == f"{REPO_API}/actions/runs/530/jobs":
            other = {"name": "release", "status": "completed", "conclusion": "success"}
            return {"jobs": [other] + ([job] if job else [])}
        assert url.startswith(f"{REPO_API}/actions/runs?"), url
        return {"workflow_runs": [{"id": 530, "head_branch": f"v{version}" if tag_run else "main",
                                   "event": "push", "status": "completed",
                                   "conclusion": "success"}]}
    return fetch


def _packages(apt, cask):
    """fetch_text for verify, remembering which URLs it served."""
    def fetch(url):
        fetch.seen.append(url)
        return f"Package: chattersyn\nVersion: {apt}\n" if url == APT_PACKAGES else f'  version "{cask}"\n'
    fetch.seen = []
    return fetch


def test_watch_lists_app_store_job():
    """MAS-59: the app-store job's state next to the other jobs, then its notices."""
    polls = {"n": 0}

    def fetch(url):
        done = polls["n"] >= 2
        if url.endswith("/annotations"):
            return [UPLOAD, PREPARED] if done else []
        if "/jobs" in url:
            return {"jobs": [
                {"name": "build (ubuntu-latest)", "status": "completed", "conclusion": "success"},
                _store_job() if done else _store_job("in_progress", None, 3),
                {"name": "release", "status": "completed", "conclusion": "success"}]}
        polls["n"] += 1
        done = polls["n"] >= 2
        return {"workflow_runs": [{"id": 530, "head_branch": "v0.10.17", "event": "push",
                                   "status": "completed" if done else "in_progress",
                                   "conclusion": "success" if done else None}]}

    out: list[str] = []
    assert watch("v0.10.17", fetch=fetch, sleep=lambda s: None, out=out.append) == 0
    first, last = out[0].splitlines(), out[-1].splitlines()
    assert "  build (ubuntu-latest): success" in first and "  app-store: in_progress" in first
    assert not [line for line in first if line.startswith("    ")]  # no notices yet
    at = last.index("  app-store: success")
    assert last[at + 1:at + 4] == ["    App Store upload: Uploaded 0.10.17 build 530.1 (TestFlight)",
                                   "    App Store version: Prepared 0.10.17",
                                   "  release: success"]


def test_watch_fetches_notices_only_when_the_job_changes():
    """MAS-59: notices are re-read only when the job's state or steps change (60 calls/h)."""
    calls = {"runs": 0, "notes": 0}
    jobs = [_store_job("in_progress", None, 3)] * 3 + [_store_job("in_progress", None, 9)] * 2

    def fetch(url):
        if url.endswith("/annotations"):
            calls["notes"] += 1
            return []
        if "/jobs" in url:
            return {"jobs": [jobs[min(calls["runs"], len(jobs)) - 1]]}
        calls["runs"] += 1
        done = calls["runs"] > len(jobs)
        return {"workflow_runs": [{"id": 530, "head_branch": "v0.10.17", "event": "push",
                                   "status": "completed" if done else "in_progress",
                                   "conclusion": "failure" if done else None}]}

    watch("v0.10.17", fetch=fetch, sleep=lambda s: None, out=lambda s: None)
    assert calls["runs"] == 6 and calls["notes"] == 2


def test_verify_stable_done():
    """MAS-60: upload and version both reported, then the Submit for Review reminder."""
    out: list[str] = []
    code = verify_report("0.10.17", fetch_json=_github("0.10.17", _store_job(), [UPLOAD, PREPARED]),
                         fetch_text=_packages("0.10.17", "0.10.17"), out=out.append)
    assert code == 0
    assert "App Store upload: Uploaded 0.10.17 build 530.1 (TestFlight)" in out
    assert "App Store version: Prepared 0.10.17" in out
    assert out[-1] == SUBMIT_REMINDER


def test_verify_rc():
    """MAS-61: an rc reports its TestFlight upload, never the Submit reminder."""
    upload = _notice("App Store upload", "Uploaded 0.10.17 build 531.1 (TestFlight)")
    out: list[str] = []
    code = verify_report("0.10.17rc1", fetch_json=_github("0.10.17rc1", _store_job(), [upload, PREPARED]),
                         fetch_text=_packages("0.10.17~rc1", "0.10.17rc1"), out=out.append)
    assert code == 0
    assert "App Store upload: Uploaded 0.10.17 build 531.1 (TestFlight)" in out
    assert SUBMIT_REMINDER not in out


def test_verify_app_store_failed():
    """MAS-62: a failed job exits 1; the release, APT and Homebrew are still reported."""
    packages = _packages("0.10.16", "0.10.17")
    out: list[str] = []
    code = verify_report("0.10.17", fetch_json=_github("0.10.17", _store_job("completed", "failure"), [UPLOAD]),
                         fetch_text=packages, out=out.append)
    assert code == 1
    assert any(line.startswith("- App Store job failed") for line in out)
    assert "- APT index is at 0.10.16, expected 0.10.17" in out
    assert packages.seen == [APT_PACKAGES, CASK]
    assert SUBMIT_REMINDER not in out


def test_verify_skipped_secrets():
    """MAS-21: with Apple secrets missing the job succeeds; its notice is information."""
    skipped = _notice("App Store skipped", "Missing Apple secrets: APPSTORE_API_KEY_ID")
    out: list[str] = []
    code = verify_report("0.10.17", fetch_json=_github("0.10.17", _store_job(), [skipped]),
                         fetch_text=_packages("0.10.17", "0.10.17"), out=out.append)
    assert code == 0
    assert "App Store skipped: Missing Apple secrets: APPSTORE_API_KEY_ID" in out
    assert SUBMIT_REMINDER not in out


def test_verify_job_running_or_missing():
    """MAS-20: a running, absent or missing App Store job is information, never a problem."""
    for job, tag_run, line in ((_store_job("in_progress", None), True, "App Store job still running"),
                               (None, True, "No App Store job in this run"),
                               (_store_job(), False, "No CI run found for v0.10.17")):
        out: list[str] = []
        code = verify_report("0.10.17", fetch_json=_github("0.10.17", job, [UPLOAD], tag_run=tag_run),
                             fetch_text=_packages("0.10.17", "0.10.17"), out=out.append)
        assert code == 0, line
        assert line in out
    info, problems = appstore_report("0.10.17", fetch_json=_github("0.10.17", None, []))
    assert (info, problems) == (["No App Store job in this run"], [])


def test_verify_notices_skip_warnings():
    """MAS-59..62: only notices are reported, not GitHub's warnings."""
    warning = {"annotation_level": "warning", "title": "", "message": "Node.js 20 is deprecated"}
    info, problems = appstore_report("0.10.17", fetch_json=_github("0.10.17", _store_job(), [warning, UPLOAD]))
    assert info == ["App Store upload: Uploaded 0.10.17 build 530.1 (TestFlight)"] and problems == []


def test_notice_titles_match_the_ci_job():
    """The titles release_tools reads are the ones the app-store job writes."""
    import appstore_ci
    import release_tools

    assert release_tools.VERSION_NOTICE == appstore_ci.VERSION_NOTICE
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build.yml").read_text()
    assert "::notice title=App Store upload::" in workflow


def test_release_skills_name_the_app_store_step():
    """The requirement of MAS-59: /release and /prerelease name the App Store step."""
    skills = Path(__file__).resolve().parent.parent / ".claude" / "skills"
    release = re.sub(r"\s+", " ", (skills / "release" / "SKILL.md").read_text(encoding="utf-8"))
    prerelease = re.sub(r"\s+", " ", (skills / "prerelease" / "SKILL.md").read_text(encoding="utf-8"))
    for text in (release, prerelease):
        assert "app-store job" in text and "TestFlight" in text
    assert "Submit for Review" in release and "about 80 minutes" in release


# -- The Windows build job's signing notice (windows-signing). ---------------------------

WINDOWS = "build (windows-latest, windows-x86_64)"
WIN_CHECK_RUN = "https://api.github.com/repos/smitht06/red-chattersyn/check-runs/88"
SIGNED = _notice("Windows signing", "signed by SignPath Foundation")


def _windows_job(status="completed", conclusion="success", steps=20):
    return {"name": WINDOWS, "status": status, "conclusion": conclusion,
            "check_run_url": WIN_CHECK_RUN, "steps": [{"status": "completed"}] * steps}


def _run_with_windows(notes):
    """fetch for watch/verify: a finished tag run whose jobs are the Windows build and
    release; the Windows job's annotations are `notes`."""
    def fetch(url):
        if url == f"{REPO_API}/releases/tags/v0.10.23":
            return {"assets": _all_assets("0.10.23"), "prerelease": False}
        if url.endswith("/annotations"):
            assert url == f"{WIN_CHECK_RUN}/annotations"
            return notes
        if "/jobs" in url:
            return {"jobs": [_windows_job(), {"name": "release", "status": "completed",
                                              "conclusion": "success"}]}
        return {"workflow_runs": [{"id": 530, "head_branch": "v0.10.23", "event": "push",
                                   "status": "completed", "conclusion": "success"}]}
    return fetch


def test_watch_prints_the_windows_notice_WSP_13():
    out: list[str] = []
    assert watch("v0.10.23", fetch=_run_with_windows([SIGNED]), sleep=lambda s: None, out=out.append) == 0
    lines = out[-1].splitlines()
    at = lines.index(f"  {WINDOWS}: success")
    assert lines[at + 1] == "    Windows signing: signed by SignPath Foundation"
    assert lines[at + 2] == "  release: success"


def test_verify_prints_the_windows_notice_WSP_13():
    out: list[str] = []
    code = verify_report("0.10.23", fetch_json=_run_with_windows([SIGNED]),
                         fetch_text=_packages("0.10.23", "0.10.23"), out=out.append)
    assert code == 0
    assert "Windows signing: signed by SignPath Foundation" in out
    assert out.index("Windows signing: signed by SignPath Foundation") < out.index("No App Store job in this run")


def test_no_windows_notice_WSP_22():
    out: list[str] = []
    assert watch("v0.10.23", fetch=_run_with_windows([]), sleep=lambda s: None, out=out.append) == 0
    assert out[-1].splitlines()[1:] == [f"  {WINDOWS}: success", "  release: success"]
    report: list[str] = []
    verify_report("0.10.23", fetch_json=_run_with_windows([]),
                  fetch_text=_packages("0.10.23", "0.10.23"), out=report.append)
    assert not [line for line in report if "Windows signing" in line]
    assert report == ["No App Store job in this run", "all published"]


SKILLS = Path(__file__).resolve().parent.parent / ".claude" / "skills"
SIGNPATH_REMINDER = "If Windows signing is set up, approve the SignPath signing request within 60 minutes"


@pytest.mark.parametrize("skill", ["release", "prerelease"])
def test_skills_remind_about_signpath_WSP_15(skill):
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    track = text.split("Track CI", 1)[1].split("\n## ", 1)[0]
    step_one = " ".join(track.split("\n2. ", 1)[0].split())
    assert "release_tools.py watch" in step_one and SIGNPATH_REMINDER in step_one
    flat = " ".join(track.split())
    assert "timed out waiting for the SignPath approval" in flat and "Re-run failed jobs" in flat
