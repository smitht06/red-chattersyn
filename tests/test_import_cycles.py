"""The dashboard modules' import graph (task 9.3): read with `ast`, imports at the
top level and inside functions alike, so an import moved into a function to
dodge a cycle still counts."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
PACKAGE = "chattersyn"


def _module_file(name: str) -> Path | None:
    base = SRC.joinpath(*name.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _imports(name: str) -> set[str]:
    """The chattersyn modules `name` imports anywhere in its file."""
    path = _module_file(name)
    if path is None:
        return set()
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - node.level + 1])
                stem = f"{base}.{node.module}" if node.module else base
            else:
                stem = node.module or ""
            # `from pkg import mod` names a module when pkg/mod.py exists.
            targets = [stem] + [f"{stem}.{alias.name}" for alias in node.names
                                if _module_file(f"{stem}.{alias.name}") is not None]
        else:
            continue
        found.update(t for t in targets if t.split(".")[0] == PACKAGE and _module_file(t))
    found.discard(name)
    return found


def _reaches(start: str) -> set[str]:
    seen: set[str] = set()
    todo = [start]
    while todo:
        for target in _imports(todo.pop()):
            if target not in seen:
                seen.add(target)
                todo.append(target)
    return seen


def test_no_import_cycles():
    """The Twitch dashboard rules don't pull in the YouTube service, and the three
    dashboard controllers don't import each other in a circle."""
    problems = []
    if "chattersyn.services.youtube.service" in _reaches("chattersyn.services.twitch.dashboard"):
        problems.append("services.twitch.dashboard reaches services.youtube.service")
    trio = {f"chattersyn.ui.{m}" for m in
            ("dashboard_controller", "youtube_dashboard_controller", "dashboard_actions")}
    edges = {m: _imports(m) & trio for m in trio}

    def cycle_from(node: str, path: tuple[str, ...]) -> tuple[str, ...] | None:
        for nxt in sorted(edges[node]):
            if nxt in path:
                return (*path[path.index(nxt):], nxt)
            found = cycle_from(nxt, (*path, nxt))
            if found:
                return found
        return None

    cycles = {frozenset(c): c for m in sorted(trio) if (c := cycle_from(m, (m,)))}
    problems += [" -> ".join(n.rpartition(".")[2] for n in c) for c in cycles.values()]
    assert problems == []
