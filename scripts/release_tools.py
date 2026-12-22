#!/usr/bin/env python3
"""Release helpers for the /release and /release-notes skills. They read only public
endpoints (no gh, no App Store Connect key); GitHub allows 60 unauthenticated calls an
hour, so watch polls slowly. Set GITHUB_TOKEN to raise the cap.

Usage::

    release_tools.py next-version [patch|minor|major]   # last stable v* tag, bumped
    release_tools.py next-prerelease [patch|minor|major]  # next vX.Y.ZrcN
    release_tools.py set-version X.Y.Z[rcN]             # pyproject [project].version
    release_tools.py watch vX.Y.Z [--interval S] [--timeout S]  # exit 0 ok, 1 failed, 3 timeout
    release_tools.py verify X.Y.Z  # release assets, APT, Homebrew and the App Store job
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from build_deb import debian_version  # same directory: the .deb's own version mapping

ROOT = Path(__file__).resolve().parent.parent
REPO_API = "https://api.github.com/repos/smitht06/red-chattersyn"
APT_PACKAGES = "https://chattersyn-apt.pages.dev/dists/stable/main/binary-amd64/Packages"
CASK = "https://raw.githubusercontent.com/smitht06/homebrew-chattersyn/main/Casks/chattersyn.rb"
RUNS = f"{REPO_API}/actions/runs?event=push&per_page=20"
# The Mac App Store job of build.yml and the notice title of a prepared version
# (scripts/appstore_ci.py writes it; tests keep the two equal).
APP_STORE_JOB = "app-store"
WINDOWS_JOB_PREFIX = "build (windows"  # its notices say whether chattersyn.exe is signed
VERSION_NOTICE = "App Store version"
SUBMIT_REMINDER = "Next: press Submit for Review in App Store Connect — https://appstoreconnect.apple.com/apps"
# Artifact suffixes the release job attaches (chattersyn-<version>-<suffix>).
EXPECTED_ASSETS = (
    "linux-x86_64.deb", "linux-x86_64.tar.gz", "linux-x86_64.flatpak",
    "macos-arm64.dmg", "windows-x86_64.zip")
# Attached under a fixed name too, so /releases/latest/download/<name> always works.
FIXED_ASSETS = ("ChatterSyn.dmg",)

_VERSION_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_PRERELEASE_RE = re.compile(r"v?(\d+\.\d+\.\d+)rc(\d+)")


# -- versions ------------------------------------------------------------------------


def parse_version(text: str) -> tuple[int, int, int]:
    """(major, minor, patch) from X.Y.Z or vX.Y.Z."""
    match = _VERSION_RE.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"not a version: {text!r} (expected X.Y.Z or vX.Y.Z)")
    return int(match[1]), int(match[2]), int(match[3])


def bump(version: str, part: str = "patch") -> str:
    """'0.6.0' -> '0.6.1' (patch) / '0.7.0' (minor) / '1.0.0' (major)."""
    major, minor, patch = parse_version(version)
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "major":
        return f"{major + 1}.0.0"
    raise ValueError(f"unknown bump part: {part!r}")


def latest_tag(tags: list[str]) -> str | None:
    """Highest vX.Y.Z tag by version order (ignores anything else)."""
    versions = [tag for tag in tags if _VERSION_RE.fullmatch(tag) and tag.startswith("v")]
    return max(versions, key=parse_version, default=None)


def is_prerelease(version: str) -> bool:
    """Whether a version is a release candidate (X.Y.ZrcN)."""
    return _PRERELEASE_RE.fullmatch(version.strip()) is not None


def next_prerelease(tags: list[str], part: str = "patch") -> str:
    """'X.Y.ZrcN' for the next release (last stable bumped by `part`): rc1,
    or one past the highest rc already tagged for that version."""
    base = bump(latest_tag(tags) or "v0.0.0", part)
    numbers = [int(m[2]) for tag in tags
               if (m := _PRERELEASE_RE.fullmatch(tag)) and m[1] == base]
    return f"{base}rc{max(numbers, default=0) + 1}"


def git_tags() -> list[str]:
    """The repository's v* tags."""
    out = subprocess.run(["git", "tag", "--list", "v*"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    return out.split()


def set_pyproject_version(pyproject: str, version: str) -> str:
    """`pyproject` text with [project].version replaced (first `version =`
    line inside the [project] table only). Accepts X.Y.Z or X.Y.ZrcN."""
    if not is_prerelease(version):
        parse_version(version)
    match = re.search(r'(?ms)^\[project\]\s*$.*?^version\s*=\s*"([^"]*)"', pyproject)
    if match is None:
        raise ValueError("no [project] version in pyproject.toml")
    start, end = match.span(1)
    return pyproject[:start] + version + pyproject[end:]


# -- GitHub Actions -------------------------------------------------------------------


def http_get(url: str) -> bytes:
    """GET a URL, with GITHUB_TOKEN if set."""
    headers = {"User-Agent": "chattersyn-release-tools", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
        return resp.read()


def get_json(url: str):
    """GET a URL as JSON."""
    return json.loads(http_get(url))


def get_text(url: str) -> str:
    """GET a URL as text."""
    return http_get(url).decode()


def find_tag_run(runs: list[dict], tag: str) -> dict | None:
    """Newest push-triggered run for `tag` (a tag push's head_branch is the tag)."""
    for run in runs:
        if run.get("head_branch") == tag and run.get("event") == "push":
            return run
    return None


def run_outcome(run: dict) -> str:
    """'pending' until the run completes, then 'success' or 'failure'."""
    if run.get("status") != "completed":
        return "pending"
    return "success" if run.get("conclusion") == "success" else "failure"


def job_lines(jobs: list[dict], notices: Mapping[str, Sequence[str]] | None = None) -> list[str]:
    """One line per job; each job's `notices` (keyed by job name) go under its line."""
    lines = []
    for job in jobs:
        state = job.get("conclusion") or job.get("status") or "?"
        lines.append(f"  {job.get('name', '?')}: {state}")
        lines += [f"    {notice}" for notice in (notices or {}).get(job.get("name"), ())]
    return lines


def app_store_job(jobs: list[dict]) -> dict | None:
    """The app-store job among a run's jobs, or None."""
    return next((job for job in jobs if job.get("name") == APP_STORE_JOB), None)


def windows_build_job(jobs: list[dict]) -> dict | None:
    """The build matrix's Windows leg among a run's jobs, or None."""
    return next((job for job in jobs if str(job.get("name", "")).startswith(WINDOWS_JOB_PREFIX)), None)


def annotations_url(job: dict) -> str:
    """The job's annotations: its ::notice:: lines, which the public API serves
    (job summaries it doesn't)."""
    return job["check_run_url"] + "/annotations"


def notice_lines(annotations: list[dict]) -> list[str]:
    """'<title>: <message>' for each notice, in order; GitHub's warnings are left out."""
    return [f"{note['title']}: {note.get('message', '')}" if note.get("title") else note.get("message", "")
            for note in annotations if note.get("annotation_level") == "notice"]


def _job_progress(job: dict) -> tuple:
    """What changes when the job moves on: its state and how many steps finished."""
    done = sum(1 for step in job.get("steps") or [] if step.get("status") == "completed")
    return job.get("status"), job.get("conclusion"), done


def watch(tag: str, *, interval: float = 180, timeout: float = 4 * 3600,
          fetch: Callable[[str], object] = get_json,
          sleep: Callable[[float], None] = time.sleep,
          clock: Callable[[], float] = time.monotonic,
          out=print) -> int:
    """Follow a tag's CI run until it ends; 0 success, 1 failure, 3 timeout."""
    deadline = clock() + timeout
    last: list[str] | None = None
    progress: dict[str, tuple] = {}  # each noticed job's progress when its notices were read
    notices: dict[str, list[str]] = {}
    while True:
        try:
            runs = fetch(RUNS)["workflow_runs"]
            run = find_tag_run(runs, tag)
            if run is None:
                lines = [f"{tag}: no CI run yet (waiting for GitHub to start it)"]
            else:
                jobs = fetch(f"{REPO_API}/actions/runs/{run['id']}/jobs")["jobs"]
                for job in (app_store_job(jobs), windows_build_job(jobs)):
                    if job is not None and _job_progress(job) != progress.get(job["name"]):
                        notices[job["name"]] = notice_lines(fetch(annotations_url(job)))
                        progress[job["name"]] = _job_progress(job)
                lines = [f"{tag}: run {run['id']} {run_outcome(run)} — {run.get('html_url', '')}"]
                lines += job_lines(jobs, notices)
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            run, lines = None, [f"{tag}: GitHub API error ({exc}); retrying"]
        if lines != last:
            out("\n".join(lines))
            last = lines
        if run is not None and run_outcome(run) != "pending":
            return 0 if run_outcome(run) == "success" else 1
        if clock() >= deadline:
            out(f"{tag}: timed out waiting for CI")
            return 3
        sleep(interval)


# -- published packages -----------------------------------------------------------------


def apt_version(packages: str) -> str | None:
    """The chattersyn version in an APT Packages file, or None."""
    for stanza in packages.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in stanza.splitlines() if ": " in line)
        if fields.get("Package") == "chattersyn":
            return fields.get("Version")
    return None


def cask_version(cask: str) -> str | None:
    """The version in a Homebrew cask, or None."""
    match = re.search(r'^\s*version\s+"([^"]+)"', cask, re.M)
    return match[1] if match else None


def missing_assets(release: dict, version: str) -> list[str]:
    """The expected files the release lacks: the versioned ones, then the fixed names."""
    names = {asset.get("name") for asset in release.get("assets", [])}
    wanted = [f"chattersyn-{version}-{suffix}" for suffix in EXPECTED_ASSETS] + list(FIXED_ASSETS)
    return [name for name in wanted if name not in names]


def verify(version: str, *, fetch_json: Callable[[str], object] = get_json,
           fetch_text: Callable[[str], str] = get_text) -> list[str]:
    """Problems found (empty = the release is fully published)."""
    problems: list[str] = []
    prerelease = is_prerelease(version)
    try:
        release = fetch_json(f"{REPO_API}/releases/tags/v{version}")
        missing = missing_assets(release, version)
        if missing:
            problems.append(f"GitHub release v{version} is missing: {', '.join(missing)}")
        if bool(release.get("prerelease")) != prerelease:
            want = "marked" if prerelease else "not marked"
            problems.append(f"GitHub release v{version} should be {want} as a pre-release")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        problems.append(f"GitHub release v{version} not found ({exc})")
    for label, url, parse, expected in (
            ("APT index", APT_PACKAGES, apt_version, debian_version(version)),
            ("Homebrew cask", CASK, cask_version, version)):
        try:
            found = parse(fetch_text(url))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            problems.append(f"{label}: fetch failed ({exc})")
            continue
        if found != expected:
            problems.append(f"{label} is at {found or 'unknown'}, expected {expected}")
    return problems


def appstore_report(version: str, *, fetch_json: Callable[[str], object] = get_json
                    ) -> tuple[list[str], list[str]]:
    """(information, problems) about the tag run's app-store job. Its notices are
    information; a job still running, absent or not found never holds a release up,
    while a job that ended without success is a problem."""
    tag = f"v{version}"
    try:
        run = find_tag_run(fetch_json(RUNS)["workflow_runs"], tag)
        if run is None:
            return [f"No CI run found for {tag}"], []
        job = app_store_job(fetch_json(f"{REPO_API}/actions/runs/{run['id']}/jobs")["jobs"])
        if job is None:
            return ["No App Store job in this run"], []
        info = notice_lines(fetch_json(annotations_url(job)))
    except (urllib.error.URLError, OSError, KeyError, TypeError, ValueError) as exc:
        return [], [f"App Store job: GitHub API error ({exc})"]
    if job.get("status") != "completed":
        return [*info, "App Store job still running"], []
    conclusion = job.get("conclusion") or "unknown"
    if conclusion != "success":
        state = "failed" if conclusion == "failure" else conclusion.replace("_", " ")
        return info, [f"App Store job {state} — {job.get('html_url', '')}"]
    return info, []


def windows_report(version: str, *, fetch_json: Callable[[str], object] = get_json) -> list[str]:
    """The tag run's Windows build notices (whether chattersyn.exe is signed); information
    only, so a missing run, job or API answer gives no lines."""
    try:
        run = find_tag_run(fetch_json(RUNS)["workflow_runs"], f"v{version}")
        job = run and windows_build_job(fetch_json(f"{REPO_API}/actions/runs/{run['id']}/jobs")["jobs"])
        return notice_lines(fetch_json(annotations_url(job))) if job else []
    except (urllib.error.URLError, OSError, KeyError, TypeError, ValueError):
        return []


def verify_report(version: str, *, fetch_json: Callable[[str], object] = get_json,
                  fetch_text: Callable[[str], str] = get_text, out=print) -> int:
    """`verify` for the CLI: the Windows signing and App Store information, every problem, the
    verdict, and on a stable tag with a prepared version the Submit reminder last.
    0 when nothing is wrong, else 1."""
    problems = verify(version, fetch_json=fetch_json, fetch_text=fetch_text)
    info, store_problems = appstore_report(version, fetch_json=fetch_json)
    problems += store_problems
    for line in windows_report(version, fetch_json=fetch_json) + info:
        out(line)
    for problem in problems:
        out(f"- {problem}")
    out("all published" if not problems else "not fully published yet")
    if not is_prerelease(version) and any(line.startswith(f"{VERSION_NOTICE}: Prepared") for line in info):
        out(SUBMIT_REMINDER)
    return 0 if not problems else 1


# -- CLI -------------------------------------------------------------------------------


METAINFO = Path("packaging") / "linux" / "net.redcyberdragon.ChatterSyn.metainfo.xml"


def add_metainfo_release(path: Path, version: str, date: str) -> None:
    """List `version` (released on `date`) first in the AppStream metainfo, so
    software centres show the current version. A version already listed is left
    alone; a release candidate is marked type="development"."""
    text = path.read_text(encoding="utf-8")
    if f'<release version="{version}"' in text:
        return
    kind = ' type="development"' if "rc" in version else ""
    entry = f'<release version="{version}" date="{date}"{kind}/>'
    if "<releases>" not in text:
        raise ValueError(f"{path} has no <releases> element")
    path.write_text(text.replace("<releases>", f"<releases>\n    {entry}", 1), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    nv = sub.add_parser("next-version")
    nv.add_argument("part", nargs="?", default="patch", choices=("patch", "minor", "major"))
    np = sub.add_parser("next-prerelease")
    np.add_argument("part", nargs="?", default="patch", choices=("patch", "minor", "major"))
    sv = sub.add_parser("set-version")
    sv.add_argument("version")
    wa = sub.add_parser("watch")
    wa.add_argument("tag")
    wa.add_argument("--interval", type=float, default=180)
    wa.add_argument("--timeout", type=float, default=4 * 3600)
    ve = sub.add_parser("verify")
    ve.add_argument("version")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "next-version":
            tag = latest_tag(git_tags())
            print("v" + bump(tag or "v0.0.0", args.part))
            return 0
        if args.cmd == "next-prerelease":
            print("v" + next_prerelease(git_tags(), args.part))
            return 0
        if args.cmd == "set-version":
            path = ROOT / "pyproject.toml"
            version = args.version.removeprefix("v")
            path.write_text(set_pyproject_version(path.read_text(), version))
            print(f"pyproject.toml version -> {version}")
            add_metainfo_release(ROOT / METAINFO, version, time.strftime("%Y-%m-%d"))
            print(f"{METAINFO.name}: {version} listed as the newest release")
            return 0
        if args.cmd == "watch":
            return watch(args.tag if args.tag.startswith("v") else f"v{args.tag}",
                         interval=args.interval, timeout=args.timeout)
        return verify_report(args.version.removeprefix("v"))
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
