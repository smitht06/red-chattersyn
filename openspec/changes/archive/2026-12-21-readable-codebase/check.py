"""Measures and stage gate for the readable-codebase change (design.md, D3 and D10).

Run from the repository root:
    env -u VIRTUAL_ENV uv run python openspec/changes/readable-codebase/check.py <command>

Commands: sizes, coverage, ids, launch, baseline (writes baseline.json), gate.
"""

from __future__ import annotations

import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "chattersyn"
TESTS = ROOT / "tests"
BASELINE = Path(__file__).with_name("baseline.json")
LOGS = ROOT / ".grillspec" / "exec" / "readable-codebase"

GUIDES = {
    "src_files": "about 75",
    "src_code_lines": "about 14,800",
    "largest_src_file": "none over about 600",
    "small_src_files": "none",
    "test_lines": "about 25,800",
    "src_scenario_ids": "0",
    "window_reach_ins": "0",
}


def _git_files(pattern: str) -> list[Path]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard",
                          pattern], cwd=ROOT, capture_output=True, text=True, check=True)
    return sorted(ROOT / line for line in out.stdout.splitlines()
                  if line and (ROOT / line).is_file())


def _code_lines(path: Path) -> int:
    """Lines that are not blank, not `#` comments and not docstrings."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    skip: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT and not lines[tok.start[0] - 1][:tok.start[1]].strip():
            skip.add(tok.start[0])
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                skip.update(range(body[0].lineno, body[0].end_lineno + 1))
    return sum(1 for n, line in enumerate(lines, 1) if line.strip() and n not in skip)


def _scenario_pattern() -> re.Pattern[str]:
    tags: set[str] = set()
    for spec in list((ROOT / "openspec" / "specs").rglob("*.md")) + list(
            (ROOT / "openspec" / "changes" / "archive").rglob("*.md")):
        tags.update(re.findall(r"Scenario: ([A-Z]{2,5})-\d+", spec.read_text(encoding="utf-8")))
    return re.compile(r"\b(?:%s)-\d+\b" % "|".join(sorted(tags)))


def sizes() -> dict:
    src = [p for p in _git_files("src/chattersyn/*.py")]
    tests = _git_files("tests/*.py")
    pattern = _scenario_pattern()
    lengths = {p: len(p.read_text(encoding="utf-8").splitlines()) for p in src}
    largest = max(lengths, key=lengths.get)
    small = sorted(str(p.relative_to(SRC)) for p, n in lengths.items()
                   if n < 60 and p.name not in ("__init__.py", "__main__.py")
                   and "_pb2" not in p.name)
    reach = re.compile(r"(?<![\w.])win\._[a-z]\w*|\b_win\._[a-z]\w*")
    reach_ins = sum(len(reach.findall(p.read_text(encoding="utf-8")))
                    for p in src if "ui" in p.relative_to(SRC).parts
                    and p.name != "main_window.py")
    return {
        "src_files": len(src),
        "src_code_lines": sum(_code_lines(p) for p in src),
        "largest_src_file": f"{lengths[largest]} ({largest.relative_to(SRC)})",
        "files_over_600": sorted(f"{p.relative_to(SRC)} {n}" for p, n in lengths.items() if n > 600),
        "small_src_files": small,
        "test_files": len(tests),
        "test_lines": sum(len(p.read_text(encoding="utf-8").splitlines()) for p in tests),
        "src_scenario_ids": sum(len(pattern.findall(p.read_text(encoding="utf-8"))) for p in src),
        "window_reach_ins": reach_ins,
    }


def ids() -> list[str]:
    pattern = _scenario_pattern()
    found: set[str] = set()
    for path in _git_files("tests/*.py"):
        found.update(pattern.findall(path.read_text(encoding="utf-8")))
    return sorted(found)


def coverage() -> dict:
    LOGS.mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp()) / "coverage.json"
    log = LOGS / "coverage-suite.log"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    with log.open("w") as out:
        code = subprocess.run([sys.executable, "-m", "pytest", "-q", "--cov=chattersyn",
                               f"--cov-report=json:{report}", "--cov-report="],
                              cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT).returncode
    tail = log.read_text(encoding="utf-8").strip().splitlines()[-1:]
    result = {"pytest_exit": code, "summary": tail[0] if tail else "", "log": str(log)}
    if report.is_file():
        totals = json.loads(report.read_text(encoding="utf-8"))["totals"]
        result["percent"] = round(totals["percent_covered"], 2)
        result["statements"] = totals["num_statements"]
        result["missing"] = totals["missing_lines"]
    return result


LAUNCH = """
import sys
sys.path.insert(0, "src")
from PySide6.QtCore import QStandardPaths
QStandardPaths.setTestModeEnabled(True)
from chattersyn.app import run
raise SystemExit(run(["--demo"]))
"""


def launch(seconds: float = 10.0) -> dict:
    """Start the demo app hidden, with throwaway settings and no keychain."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring")
    with tempfile.TemporaryFile("w+") as err:
        proc = subprocess.Popen([sys.executable, "-c", LAUNCH], cwd=ROOT, env=env,
                                stdout=subprocess.DEVNULL, stderr=err)
        time.sleep(seconds)
        running = proc.poll() is None
        if running:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        err.seek(0)
        stderr = err.read()
    ok = running and "Traceback" not in stderr
    return {"ok": ok, "running_after_s": seconds if running else None,
            "exit": None if running else proc.returncode,
            "stderr_tail": stderr.strip().splitlines()[-5:]}


def ruff() -> int:
    return subprocess.run([sys.executable, "-m", "ruff", "check", "src/", "tests/", "scripts/"],
                          cwd=ROOT).returncode


def _print_sizes(now: dict, base: dict | None) -> None:
    for key, value in now.items():
        before = base.get(key) if base else None
        shown = len(value) if isinstance(value, list) else value
        was = len(before) if isinstance(before, list) else before
        guide = GUIDES.get(key, "")
        print(f"  {key:18} {shown!s:32} baseline {was!s:32} guide {guide}")
    for key in ("files_over_600", "small_src_files"):
        if now[key]:
            print(f"  {key}: {', '.join(now[key])}")


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "sizes"
    if command == "sizes":
        base = json.loads(BASELINE.read_text()) if BASELINE.is_file() else None
        _print_sizes(sizes(), base["sizes"] if base else None)
        return 0
    if command == "ids":
        found = ids()
        print(f"{len(found)} scenario IDs in tests")
        if BASELINE.is_file():
            missing = sorted(set(json.loads(BASELINE.read_text())["ids"]) - set(found))
            print(f"missing from baseline: {missing or 'none'}")
            return 1 if missing else 0
        return 0
    if command == "coverage":
        print(json.dumps(coverage(), indent=2))
        return 0
    if command == "launch":
        result = launch()
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if command == "baseline":
        cov = coverage()
        result = launch()
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True).stdout.strip()
        data = {"commit": head, "date": time.strftime("%Y-%m-%d"), "sizes": sizes(),
                "coverage": cov, "launch": result, "ids": ids()}
        BASELINE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"coverage {cov.get('percent')}% ({cov['summary']}), launch ok={result['ok']}, "
              f"{len(data['ids'])} scenario IDs in tests")
        _print_sizes(data["sizes"], None)
        return 0 if cov["pytest_exit"] == 0 and result["ok"] else 1
    if command == "gate":
        base = json.loads(BASELINE.read_text())
        problems = []
        if ruff() != 0:
            problems.append("ruff reports errors")
        cov = coverage()
        if cov["pytest_exit"] != 0:
            problems.append(f"suite failed: {cov['summary']} (log {cov['log']})")
        # Merges delete covered duplicates (imports, docstrings), which lowers the
        # percentage although no line loses its test: then compare missed lines.
        if (cov.get("percent", 0) < base["coverage"]["percent"]
                and cov.get("missing", 1 << 30) > base["coverage"]["missing"]):
            problems.append(f"coverage {cov.get('percent')}% < baseline "
                            f"{base['coverage']['percent']}% and {cov.get('missing')} "
                            f"missed lines > {base['coverage']['missing']}")
        result = launch()
        if not result["ok"]:
            problems.append(f"launch failed: {result}")
        missing = sorted(set(base["ids"]) - set(ids()))
        if missing:
            problems.append(f"scenario IDs missing from tests: {missing}")
        print(f"suite: {cov['summary']}; coverage {cov.get('percent')}% "
              f"(baseline {base['coverage']['percent']}%), missed lines "
              f"{cov.get('missing')} (baseline {base['coverage']['missing']})")
        print("gate: PASS" if not problems else "gate: FAIL\n  " + "\n  ".join(problems))
        _print_sizes(sizes(), base["sizes"])
        return 1 if problems else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
