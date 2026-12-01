"""THIRD-PARTY-NOTICES.txt for a ChatterSyn build (distribution capability).

Lists every Python package the build ships — ChatterSyn's own requirements,
followed recursively, with environment markers evaluated for this platform — with
its name, version, licence and full licence text. Qt for Python (PySide6,
shiboken6) ships no licence text, so its entry carries the LGPL-3.0 and GPL-3.0
texts kept in packaging/licenses/ (LGPL-3.0 builds on the GPL-3.0 text).

Usage: python scripts/gen_notices.py <output file>
Exit code 1 (naming the packages) when a bundled package has no licence text.
"""

from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LICENSES = ROOT / "packaging" / "licenses"
QT_TEXTS = ("LGPL-3.0.txt", "GPL-3.0.txt")
QT_PACKAGES = re.compile(r"^(pyside6|shiboken6)", re.IGNORECASE)
LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|notice|authors)", re.IGNORECASE)
RULE = "=" * 78


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement(text: str) -> tuple[str, bool]:
    """(name, applies here) of a Requires-Dist line. Extras are never requested."""
    try:
        from packaging.requirements import Requirement  # PyInstaller and pytest bring it
    except ImportError:  # fall back: keep it unless it only serves an extra
        name = re.split(r"[\s;<>=!~\[(]", text.strip(), maxsplit=1)[0]
        return name, "extra ==" not in text and "extra==" not in text
    requirement = Requirement(text)
    applies = requirement.marker is None or requirement.marker.evaluate({"extra": ""})
    return requirement.name, applies


def runtime_distributions(root: str = "chattersyn") -> list[metadata.Distribution]:
    """Every installed distribution `root` needs at runtime on this platform.
    Raises PackageNotFoundError when `root` itself isn't installed: the list
    would otherwise come out empty and the notices silently incomplete."""
    metadata.distribution(root)
    seen: dict[str, metadata.Distribution] = {}
    queue = [root]
    while queue:
        name = queue.pop()
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue  # not installed here (another platform's dependency)
        key = _canonical(dist.metadata["Name"] or name)
        if key in seen:
            continue
        seen[key] = dist
        for line in dist.requires or []:
            requirement, applies = _requirement(line)
            if applies:
                queue.append(requirement)
    seen.pop(_canonical(root), None)
    return sorted(seen.values(), key=lambda d: _canonical(d.metadata["Name"]))


def _licence_name(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return expression
    licence = (meta.get("License") or "").strip()
    if licence and "\n" not in licence and len(licence) < 80:
        return licence
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or []
                   if c.startswith("License ::")]
    return ", ".join(classifiers) or "see licence text"


def _licence_texts(dist: metadata.Distribution) -> list[str]:
    texts = []
    for file in dist.files or []:
        path = Path(str(file))
        in_dist_info = any(part.endswith((".dist-info", ".egg-info")) for part in path.parts)
        if in_dist_info and (LICENSE_FILE.match(path.name) or "licenses" in path.parts):
            try:
                text = Path(dist.locate_file(file)).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if text.strip():
                texts.append(text.strip())
    if not texts:  # some packages put the whole licence in the metadata
        licence = (dist.metadata.get("License") or "").strip()
        if "\n" in licence and len(licence) > 200:
            texts.append(licence)
    return texts


def _entry(title: str, licence: str, texts: list[str]) -> str:
    return f"{RULE}\n{title}\nLicence: {licence}\n{RULE}\n\n" + "\n\n".join(texts) + "\n"


def render(dists: list[metadata.Distribution]) -> tuple[str, list[str]]:
    """(notices text, names of packages without licence text)."""
    qt_versions: list[str] = []
    entries: list[str] = []
    missing: list[str] = []
    for dist in dists:
        name, version = dist.metadata["Name"], dist.version
        if QT_PACKAGES.match(name):
            qt_versions.append(f"{name} {version}")
            continue
        texts = _licence_texts(dist)
        if not texts:
            missing.append(name)
            continue
        entries.append(_entry(f"{name} {version}", _licence_name(dist), texts))
    qt_texts = [(LICENSES / file).read_text(encoding="utf-8").strip() for file in QT_TEXTS]
    qt_title = "Qt for Python: " + (", ".join(qt_versions) or "PySide6, shiboken6")
    qt_entry = _entry(qt_title, "LGPL-3.0-only (Qt is used as replaceable shared libraries)",
                      qt_texts)
    header = ("ChatterSyn includes the following third-party software. Each is "
              "distributed under its own licence, reproduced below.\n\n")
    return header + "\n".join([qt_entry, *entries]), missing


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__.strip().splitlines()[-2], file=sys.stderr)
        return 2
    try:
        dists = runtime_distributions()
    except metadata.PackageNotFoundError as exc:
        print(f"chattersyn is not installed here ({exc}); can't list its packages",
              file=sys.stderr)
        return 1
    text, missing = render(dists)
    out = Path(args[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    if missing:
        print("no licence text for: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
