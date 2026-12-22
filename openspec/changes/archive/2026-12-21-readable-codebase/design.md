# Design: readable-codebase

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=14 -->

### Open


### Settled
- [x] D1 Scope — **everything: src, tests, scripts and the process files (openspec, .grillspec, docs)** · user · alternatives: src + tests (recommended: the reading a developer does), src only, src + tests + scripts · reversible: cheap per part (git), costly once process files leave the workflow
- [x] D2 Behaviour — **pure refactor: nothing a user sees changes; the test suite proves it** · accepted · alternatives: features may go (most code cut, users lose things), only dead/legacy code · reversible: cheap
  > Meaning used below: code no user can reach (dead code) may go; code an upgrading user still runs (settings migrations, old-file cleanup) stays.
- [x] D3 Success — **criteria plus guide numbers: no src file over ~600 lines, no tiny one-function modules, src code down ~20%, tests down ~30%, and a one-page ARCHITECTURE.md map** · accepted · alternatives: hard numeric gates (pushes toward cramming files), readability only (no end point) · reversible: cheap
- [x] D4 Delivery — **staged changes, merged locally, one release at the end** · user · alternatives: a release per stage (recommended: a regression shows in one release), one change and one release · reversible: cheap until the release
- [x] D5 Process files — **openspec (archive and living specs), .grillspec and AGENTS.md stay as they are** · user · alternatives: drop the archive and finished-change records (recommended, ~146 files), also slim living specs, stop using openspec/grillspec · reversible: cheap
  > D1's "process files" now means only docs/ (Q13); the spec workflow's files are out of scope.
- [x] D6 Layout — **keep the config/core/models/services/ui layers; merge small modules (models into one file, config bits together, small core helpers together, the emote providers together, the small popups together, fewer dashboard widget files); aim ~75 src files** · accepted · alternatives: feature folders (moves every file, count barely drops), feature folders + merging (largest diff) · reversible: cheap
- [x] D7 Window helpers — **classes the main window owns, each holding its own state; the window becomes a short assembly of parts and its one-line forwarding methods go** · accepted · alternatives: keep functions taking the window (state spread over the window), mixin classes (hide where a method comes from) · reversible: costly (large diff, tests that patch window methods are rewritten)
  > Correction to the question: the controllers, bridge_router and dashboard_actions reach into the window's private fields 260 times (the question said ~700).
- [x] D8 Comments — **short and present-tense: a one-to-three-line docstring on modules, classes and public functions, comments only for a non-obvious why; no scenario IDs, release history or comments that repeat the code in src; tests keep scenario IDs in their names** · accepted · alternatives: only drop scenario IDs, leave them · reversible: cheap
- [x] D9 Tests — **shared fixtures and fakes in conftest (one `win`, one DictStore, one _settle…), test files merged to follow the merged modules, near-identical tests parametrized; no behaviour loses its test; scenario IDs stay in test names; aim ~30% fewer lines** · accepted · alternatives: only follow the source moves, also cut implementation tests · reversible: cheap
- [x] D10 Safety net — **pytest-cov as a dev dependency; coverage recorded before the first stage; every stage keeps the suite green (offscreen), src line coverage not lower than the baseline, and `chattersyn --demo` starting; a test is deleted only when another covers the same behaviour** · accepted · alternatives: suite only · reversible: cheap
- [x] D11 Scripts — **delete the unused spike_webp.py; the D8 comment rule applies; merge only scripts that share most of their code (e.g. appstore_files into appstore_check); CI, skills and docs keep their command lines unless a merge needs a one-line update** · accepted · alternatives: fold the 6 appstore_* scripts into 1–2 (CI/skills/docs churn at release time), leave scripts alone · reversible: cheap
- [x] D12 Docs — **add a one-page ARCHITECTURE.md map (layers, main objects, where each feature lives); move m4.md's still-true facts into it and delete m4.md; the setup checklists stay** · accepted · alternatives: also merge the 7 maintainer guides (skills and tests cite their steps), only add the map · reversible: cheap
- [x] D13 Stages — **one change with 5 stage groups in this order: 1 coverage baseline; 2 core/config/models/services merges and the comment rule; 3 UI: controllers become classes, the main window and settings dialog shrink; 4 tests shared and merged; 5 scripts, docs and ARCHITECTURE.md (last, describing the final code); the D10 checks after each group; one release at the end** · accepted · alternatives: a separate change per stage (more approvals, course changes between stages), tests first (safety net rebuilt just before the biggest change) · reversible: cheap
- [x] D14 Memory — **AGENTS.md memory lines that name moved code get the new names, through `grillspec memory`; nothing else in AGENTS.md changes** · accepted · alternatives: leave AGENTS.md untouched (future sessions follow advice about code that no longer exists) · reversible: cheap
  > Refines D5 for these lines only.
- [x] D15 Branch — **the work happens on a branch `readable-codebase` off main, merged locally after the final review** · agent's call · alternatives: work on main · reversible: cheap
- [x] D16 Oversized files — **how main_window.py, settings_dialog.py and youtube/service.py get under ~600 lines (which parts become their own class or file) is settled in the plan, within D3, D6 and D7** · agent's call · alternatives: decide it now · reversible: cheap

## Goals / Non-Goals

### Goals

Baseline measured on main c1173fe (v0.10.20), 21 Dec 2026. Lines are counted over
`git ls-files`; "code lines" are lines that are not blank, not `#` comments and not
docstrings (an `ast` count).

| Measure | Baseline | Guide (D3) |
|---|---|---|
| Source files (`src/**/*.py`) | 122 | about 75 (D6) |
| Source code lines | 18,526 | about 14,800 (−20%) |
| Largest source file | 1,812 (main_window.py) | none over about 600 |
| Source files under 60 lines that hold one small helper | 31 under 60 lines (7 empty `__init__.py`) | none, except package `__init__.py`, `__main__.py`, generated protobuf stubs |
| Test lines (`tests/**/*.py`) | 36,836 | about 25,800 (−30%) |
| Scenario IDs in `src` | 44 | 0 (D8) |
| `win._…` reach-ins from window helpers | 260 | helpers hold their own state (D7) |

The numbers are guides, not gates (D3). These are gates, checked after every stage
group (D10):
- the whole suite passes offscreen (`QT_QPA_PLATFORM=offscreen uv run pytest -q`) and
  `uv run ruff check src/ tests/ scripts/` is clean;
- `src` line coverage is not lower than the baseline recorded in stage 1;
- `uv run chattersyn --demo` starts and is still running after 10 seconds;
- no test is deleted unless another test covers the same behaviour (D9, D10).
- tests keep the scenario IDs in their names (D8, D9).

At the end: `ARCHITECTURE.md` (one page) says where each feature lives, and every
AGENTS.md memory line names code that exists (D14).

### Non-Goals

- No feature, text, setting, file format or network request a user sees or sends
  changes (D2); settings migrations and old-file cleanups stay.
- No change to the openspec specs and archive, `.grillspec/`, or AGENTS.md beyond
  D14 (D5).
- The setup checklists in `docs/` keep their steps (D12); CI workflows, the release
  skills and the scripts' command lines keep working, with at most one-line updates
  (D11).
- No feature folders: the config/core/models/services/ui layers stay (D6).
- No dependency changes other than adding pytest-cov as a dev dependency (D10).

## Open questions

- Coverage gate (D10): removing well-tested duplicate code can lower the coverage
  percentage although no behaviour loses its test. Recommendation: the gate is the
  percentage; a stage that lowers it either adds a test or records a ruling listing
  the newly uncovered lines and why they need none. Decide during execution, per
  stage.
