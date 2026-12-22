"""The Windows build's version data and SignPath signing (docs/windows-signing-setup.md):
the version resource, the SignPath settings check, the signature check and the
unchanged-files check around signing.

Usage: uv run python scripts/windows_signing.py version-file VERSION --out FILE
       uv run python scripts/windows_signing.py check-config
       uv run python scripts/windows_signing.py check-signature --status STATUS --subject SUBJECT
       uv run python scripts/windows_signing.py hash-tree FOLDER --out FILE
       uv run python scripts/windows_signing.py same-tree FOLDER FILE
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

PRODUCT = "ChatterSyn"
COMPANY = "RedCyberDragon"
COPYRIGHT = "Copyright (c) 2026, RedCyberDragon"
SETTINGS = ("SIGNPATH_API_TOKEN", "SIGNPATH_ORGANIZATION_ID", "SIGNPATH_PROJECT_SLUG",
            "SIGNPATH_SIGNING_POLICY_SLUG")
NOTICE = "Windows signing"
SIGNER = "SignPath Foundation"


def file_version(version: str) -> tuple[int, int, int, int]:
    """The version's first three numbers, padded with zeros, then 0."""
    numbers = [int(part) for part in re.match(r"\d+(?:\.\d+)*", version).group(0).split(".")[:3]]
    return (*numbers, *[0] * (3 - len(numbers)), 0)


def version_resource(version: str) -> str:
    """PyInstaller's version-file text for chattersyn.exe."""
    numbers = file_version(version)
    strings = {
        "CompanyName": COMPANY, "FileDescription": PRODUCT, "FileVersion": ".".join(map(str, numbers)),
        "InternalName": "chattersyn", "LegalCopyright": COPYRIGHT, "OriginalFilename": "chattersyn.exe",
        "ProductName": PRODUCT, "ProductVersion": version,
    }
    structs = ",\n".join(f"        StringStruct({name!r}, {value!r})" for name, value in strings.items())
    return (
        "VSVersionInfo(\n"
        f"  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0,\n"
        "                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),\n"
        "  kids=[\n"
        "    StringFileInfo([StringTable('040904B0', [\n"
        f"{structs}])]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])]),\n"
        "  ],\n"
        ")\n")


def signing_state(env: Mapping[str, str]) -> tuple[str, list[str]]:
    """"on", "off" or "partial", and the settings that are missing or empty."""
    missing = [name for name in SETTINGS if not env.get(name)]
    if not missing:
        return "on", []
    return ("off" if len(missing) == len(SETTINGS) else "partial"), missing


def _check_config() -> int:
    state, missing = signing_state(os.environ)
    if state == "partial":
        print(f"::error title={NOTICE}::SignPath is partly set up; missing: {', '.join(missing)} "
              "(docs/windows-signing-setup.md)")
        return 1
    if state == "off":
        print(f"::notice title={NOTICE}::unsigned (SignPath not set up)")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"sign={'true' if state == 'on' else 'false'}\n")
    return 0


def _common_name(subject: str) -> str | None:
    """The CN of an X.500 subject such as 'CN=Name, O=Org'; commas inside quotes don't split."""
    for part in re.findall(r'(?:[^,"]|"[^"]*")+', subject):
        key, _, value = part.strip().partition("=")
        if key.strip().upper() == "CN":
            return value.strip().strip('"')
    return None


def signature_problem(status: str, subject: str) -> str | None:
    """None when the signature is Valid and its signer is exactly SignPath Foundation.
    Surrounding whitespace (pwsh's CRLF) is ignored."""
    status, subject = status.strip(), subject.strip()
    if status != "Valid":
        return f"chattersyn.exe signature status is {status or 'empty'}, not Valid"
    name = _common_name(subject)
    if name != SIGNER:
        return f"chattersyn.exe is signed by {name or 'no signer'}, not {SIGNER}"
    return None


def tree_hashes(folder: Path, skip: str = "chattersyn.exe") -> dict[str, str]:
    """Every file's SHA-256 by its path inside `folder`, leaving out `skip`."""
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file() and path.relative_to(folder).as_posix() != skip}


def _same_tree(folder: Path, saved: Path) -> int:
    before = json.loads(saved.read_text(encoding="utf-8"))
    after = tree_hashes(folder)
    changed = sorted(name for name in before.keys() & after.keys() if before[name] != after[name])
    added, removed = sorted(after.keys() - before.keys()), sorted(before.keys() - after.keys())
    if changed or added or removed:
        parts = [f"{label}: {', '.join(names)}" for label, names in
                 (("changed", changed), ("added", added), ("removed", removed)) if names]
        print(f"::error title={NOTICE}::files other than chattersyn.exe differ after signing; {'; '.join(parts)}")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    version_file = commands.add_parser("version-file", help="write chattersyn.exe's version resource")
    version_file.add_argument("version")
    version_file.add_argument("--out", type=Path, required=True)
    commands.add_parser("check-config", help="decide whether this tag signs; fail on a partial setup")
    signature = commands.add_parser("check-signature", help="fail unless SignPath Foundation signed it")
    signature.add_argument("--status", required=True)
    signature.add_argument("--subject", required=True)
    hash_tree = commands.add_parser("hash-tree", help="save every file's hash but chattersyn.exe's")
    hash_tree.add_argument("folder", type=Path)
    hash_tree.add_argument("--out", type=Path, required=True)
    same_tree = commands.add_parser("same-tree", help="fail if a file but chattersyn.exe changed")
    same_tree.add_argument("folder", type=Path)
    same_tree.add_argument("saved", type=Path)
    args = parser.parse_args(argv)
    if args.command == "hash-tree":
        args.out.write_text(json.dumps(tree_hashes(args.folder), indent=1), encoding="utf-8")
        return 0
    if args.command == "same-tree":
        return _same_tree(args.folder, args.saved)
    if args.command == "check-signature":
        problem = signature_problem(args.status, args.subject)
        if problem:
            print(f"::error title={NOTICE}::{problem}")
            return 1
        print(f"::notice title={NOTICE}::signed by {SIGNER}")
        return 0
    if args.command == "check-config":
        return _check_config()
    if args.command == "version-file":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(version_resource(args.version), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
