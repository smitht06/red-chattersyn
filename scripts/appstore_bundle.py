"""The Mac App Store bundle (app-store spec): Info.plist values, version numbers,
entitlements, inside-out signing, and the checks run on every build.

chattersyn.spec builds dist/appstore/ChatterSyn.app when CHATTERSYN_APP_STORE=1, with
the build number in CHATTERSYN_BUILD_NUMBER (scripts/build.py --app-store sets 0; CI
sets <run number>.<run attempt>). Then, on macOS::

    uv run python scripts/appstore_bundle.py sign-adhoc dist/appstore/ChatterSyn.app
    uv run python scripts/appstore_bundle.py sign-distribution dist/appstore/ChatterSyn.app \\
        --identity "Apple Distribution: …" --profile ChatterSyn.provisionprofile
    uv run python scripts/appstore_bundle.py check dist/appstore/ChatterSyn.app

The ad-hoc signature (local and CI test builds) carries only the sandbox entitlements:
the app and team identifiers need the provisioning profile, which only the
distribution signature has. No hardened runtime: the App Store doesn't use it.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "ChatterSyn.app"
# Equal to chattersyn.edition.BUNDLE_ID (a test keeps them equal). Not imported: the
# build tools must not depend on importing the app package.
BUNDLE_ID = "net.redcyberdragon.ChatterSyn"
ENTITLEMENTS = ROOT / "packaging" / "appstore" / "ChatterSyn.entitlements"
RUNTIME_HOOK = ROOT / "packaging" / "appstore" / "rthook_app_store.py"
NOTICES = ("THIRD-PARTY-NOTICES.txt", "LICENSE")
SANDBOX = "com.apple.security.app-sandbox"

_VERSION_KEYS = ("CFBundleShortVersionString", "CFBundleVersion")
_IDENTITY_KEYS = ("com.apple.application-identifier", "com.apple.developer.team-identifier")
# The first four bytes of a Mach-O file, read big-endian: 64-bit thin (either byte
# order) and universal ("fat", either byte order).
_MACHO_MAGIC = {0xFEEDFACF, 0xCFFAEDFE, 0xCAFEBABE, 0xBEBAFECA}


def bundle_version(version: str) -> str:
    """CFBundleShortVersionString: the release's X.Y.Z, or a release candidate's
    numeric base (0.10.17rc2 → 0.10.17)."""
    match = re.match(r"\d+(?:\.\d+)*", version)
    if match is None:
        raise ValueError(f"not a release version: {version!r}")
    return match.group(0)


def ci_build_number(run_number: str, run_attempt: str) -> str:
    """CFBundleVersion of a CI build: <run number>.<run attempt>, so every upload has a
    higher build number than the one before, re-runs included."""
    return f"{int(run_number)}.{int(run_attempt)}"


def info_plist(version: str, build_number: str) -> dict:
    """The App Store build's Info.plist entries (chattersyn.spec passes them to BUNDLE)."""
    return {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": "ChatterSyn",
        "CFBundleDisplayName": "ChatterSyn",
        "CFBundleShortVersionString": bundle_version(version),
        "CFBundleVersion": build_number,
        "LSApplicationCategoryType": "public.app-category.social-networking",
        "ITSAppUsesNonExemptEncryption": False,
        # Qt 6.12 (PySide6) runs on macOS 14.4+, as for the Homebrew build.
        "LSMinimumSystemVersion": "14.4",
        "NSHighResolutionCapable": True,
    }


def distribution_entitlements(profile: dict) -> dict:
    """The distribution signature's entitlements: the sandbox ones plus the provisioning
    profile's app and team identifiers (`profile` is the decoded profile)."""
    entitlements = plistlib.loads(ENTITLEMENTS.read_bytes())
    granted = profile.get("Entitlements", {})
    for key in _IDENTITY_KEYS:
        if key not in granted:
            raise ValueError(f"the provisioning profile has no {key}")
        entitlements[key] = granted[key]
    return entitlements


def _is_macho(path: Path) -> bool:
    with path.open("rb") as file:
        head = file.read(4)
    return len(head) == 4 and int.from_bytes(head, "big") in _MACHO_MAGIC


def nested_code(app: Path) -> list[Path]:
    """Code inside the app that gets its own signature, deepest first: every Mach-O file
    under Contents/ except the main executable, and every .framework. Symlinks are left
    out: what they point at is signed where it lives."""
    contents = app / "Contents"
    executable = plistlib.loads((contents / "Info.plist").read_bytes()).get("CFBundleExecutable")
    main = contents / "MacOS" / executable if executable else None
    found = []
    for folder, dirnames, filenames in os.walk(contents):  # never enters symlinked folders
        here = Path(folder)
        found += [here / name for name in dirnames
                  if name.endswith(".framework") and not (here / name).is_symlink()]
        found += [here / name for name in filenames
                  if here / name != main and not (here / name).is_symlink() and _is_macho(here / name)]
    return sorted(found, key=lambda path: (-len(path.relative_to(app).parts), str(path)))


def sign(app: Path, identity: str, entitlements: Path, run=subprocess.run) -> None:
    """Sign inside out: nested code without entitlements, then the app with them.
    `identity` "-" signs ad hoc. Raises CalledProcessError when codesign fails."""
    # Copied files can carry extended attributes (Finder info, provenance) that codesign
    # refuses as "detritus"; best effort, as in scripts/build.py.
    run(["xattr", "-cr", str(app)], check=False)
    for item in nested_code(app):
        run(["codesign", "--force", "--sign", identity, str(item)], check=True)
    run(["codesign", "--force", "--sign", identity, "--entitlements", str(entitlements), str(app)],
        check=True)


def check(app: Path, run=subprocess.run) -> list[str]:
    """What keeps `app` from being the App Store build, [] when nothing: the Info.plist
    declarations (not the two version keys), an arm64-only main executable, the App
    Sandbox entitlement in its signature, and the licence notices in Contents/Resources."""
    contents = app / "Contents"
    try:
        plist = plistlib.loads((contents / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException) as exc:
        return [f"can't read {contents / 'Info.plist'}: {exc}"]
    problems = []
    for key, wanted in info_plist("0", "0").items():
        if key in _VERSION_KEYS:
            continue
        if key not in plist:
            problems.append(f"Info.plist has no {key} (expected {wanted!r})")
        elif plist[key] != wanted:
            problems.append(f"Info.plist {key} is {plist[key]!r}, expected {wanted!r}")

    executable = plist.get("CFBundleExecutable")
    if not executable:
        problems.append("Info.plist has no CFBundleExecutable")
    else:
        lipo = run(["lipo", "-archs", str(contents / "MacOS" / executable)],
                   capture_output=True, text=True)
        archs = lipo.stdout.strip()
        if lipo.returncode != 0:
            problems.append(f"lipo can't read the main executable: {lipo.stderr.strip()}")
        elif archs != "arm64":
            problems.append(f"the main executable is {archs}, expected arm64 only")

    signature = run(["codesign", "-d", "--entitlements", "-", "--xml", str(app)], capture_output=True)
    if signature.returncode != 0:
        problems.append(f"the app isn't signed: {signature.stderr.decode(errors='replace').strip()}")
    else:
        entitlements = plistlib.loads(signature.stdout) if signature.stdout.strip() else {}
        if entitlements.get(SANDBOX) is not True:
            problems.append(f"the signature lacks the App Sandbox entitlement ({SANDBOX})")

    problems += [f"Contents/Resources/{name} is missing" for name in NOTICES
                 if not (contents / "Resources" / name).is_file()]
    return problems


def _sign_distribution(app: Path, identity: str, profile: Path, run=subprocess.run) -> None:
    """Embed the provisioning profile, then sign with its app and team identifiers."""
    shutil.copyfile(profile, app / "Contents" / "embedded.provisionprofile")
    decoded = run(["security", "cms", "-D", "-i", str(profile)], capture_output=True, check=True)
    entitlements = distribution_entitlements(plistlib.loads(decoded.stdout))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "distribution.entitlements"
        path.write_bytes(plistlib.dumps(entitlements))
        sign(app, identity, path, run=run)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sign and check the Mac App Store bundle.")
    commands = parser.add_subparsers(dest="command", required=True)
    adhoc = commands.add_parser("sign-adhoc", help="sign ad hoc with the sandbox entitlements")
    adhoc.add_argument("app", type=Path)
    distribution = commands.add_parser(
        "sign-distribution", help="embed the provisioning profile and sign for the App Store")
    distribution.add_argument("app", type=Path)
    distribution.add_argument("--identity", required=True,
                              help='the "Apple Distribution: …" certificate name')
    distribution.add_argument("--profile", required=True, type=Path,
                              help="the Mac App Store provisioning profile")
    checker = commands.add_parser("check", help="print what keeps it from being the App Store build")
    checker.add_argument("app", type=Path)
    args = parser.parse_args(argv)

    if args.command == "check":
        problems = check(args.app)
        for problem in problems:
            print(f"problem: {problem}")
        if problems:
            return 1
        print(f"{args.app}: App Store bundle checks passed")
        return 0
    try:
        if args.command == "sign-adhoc":
            sign(args.app, "-", ENTITLEMENTS)
        else:
            _sign_distribution(args.app, args.identity, args.profile)
    except (subprocess.CalledProcessError, ValueError) as exc:
        print(f"signing failed: {exc}", file=sys.stderr)
        return 1
    print(f"signed {args.app}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
