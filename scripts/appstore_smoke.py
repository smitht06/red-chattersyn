"""Smoke test of the App Store build under the App Sandbox (CI job app-store).

    uv run python scripts/appstore_smoke.py dist/appstore/ChatterSyn.app

Runs the ad-hoc-signed app with --demo and fails when:
1. it quits within 12 seconds (MAS-32);
2. it wrote outside its container, or left no lock or diagnostic log inside it (MAS-7);
3. a second copy doesn't hand over to the first and exit (MAS-6);
4. with the OBS browser source turned on, http://localhost:17830/chat doesn't answer:
   loopback listeners, which sign-in redirects also use, must work in the sandbox
   (MAS-5, MAS-4).

For a clean machine (CI): on a Mac that has run ChatterSyn outside the App Store build,
~/Library/Preferences/ChatterSyn already exists and check 2 reports it.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CONTAINER_ID = "net.redcyberdragon.ChatterSyn"
OVERLAY_URL = "http://localhost:17830/chat"
# Where the other builds keep settings, logs and caches: the App Store build must not.
OUTSIDE = ("Library/Preferences/ChatterSyn", "Library/Application Support/ChatterSyn",
           "Library/Caches/ChatterSyn")
LOCK = "chattersyn.lock"


def stays_up(cmd: list[str], seconds: float, env: dict) -> subprocess.Popen | None:
    """Start the app; the process when it still runs after `seconds`, else None."""
    process = subprocess.Popen(cmd, env=env)
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        return process
    return None


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _find(folder: Path, name: str, *, directory: bool) -> Path | None:
    for here, dirnames, filenames in os.walk(folder):  # never enters symlinked folders
        if name in (dirnames if directory else filenames):
            return Path(here) / name
    return None


def container_problems(home: Path) -> list[str]:
    """What shows the app didn't keep to its container under `home`."""
    container = home / "Library" / "Containers" / CONTAINER_ID
    problems = [f"~/{outside} exists: the App Store build wrote outside its container"
                for outside in OUTSIDE if (home / outside).exists()]
    if _find(container, LOCK, directory=False) is None:
        problems.append(f"no {LOCK} under {container}: the app didn't keep its settings there")
    if _find(container, "diagnostics", directory=True) is None:
        problems.append(f"no diagnostics folder under {container}: the app didn't log there")
    return problems


def second_copy_exits(cmd: list[str], env: dict, timeout: float = 15.0) -> bool:
    """True when a second copy exits with status 0 within `timeout`; otherwise it is
    killed and the answer is False."""
    process = subprocess.Popen(cmd, env=env)
    try:
        return process.wait(timeout=timeout) == 0
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        return False


def enable_overlay(settings_path: Path) -> None:
    """Turn the OBS browser source on in settings.json, keeping every other setting.
    Also agree to the terms (`terms.agreed`, the key the app saves on Agree): the App
    Store build stops at the terms window until then, and the source never starts."""
    settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    settings.setdefault("browser_source", {})["enabled"] = True
    settings.setdefault("terms", {})["agreed"] = True
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def overlay_answers(url: str, timeout: float = 20.0) -> bool:
    """Whether `url` answers 200 within `timeout` seconds (asked every half second)."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def main(argv: list[str] | None = None, *, seconds: float = 12.0, home: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke-test the App Store build under the sandbox.")
    parser.add_argument("app", type=Path, help="ChatterSyn.app, signed with its sandbox entitlements")
    args = parser.parse_args(argv)
    home = home or Path.home()
    cmd = [str(args.app / "Contents" / "MacOS" / "chattersyn"), "--demo"]
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "HOME": str(home)}

    first = stays_up(cmd, seconds, env)
    if first is None:
        print("app exited early")
        return 1
    try:
        problems = container_problems(home)
        for problem in problems:
            print(problem)
        if problems:
            return 1
        if not second_copy_exits(cmd, env):
            print("a second copy kept running")
            return 1
        if first.poll() is not None:
            print("the first copy quit when a second one started")
            return 1
    finally:
        _stop(first)

    lock = _find(home / "Library" / "Containers" / CONTAINER_ID, LOCK, directory=False)
    enable_overlay(lock.parent / "settings.json")
    again = subprocess.Popen(cmd, env=env)
    try:
        if not overlay_answers(OVERLAY_URL):
            print("OBS browser source didn't answer")
            return 1
    finally:
        _stop(again)
    print("smoke OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
