## Why

ChatterSyn has grown to 122 source files (24,940 lines), 121 test files (36,836
lines) and 23 scripts. A developer new to the project can't find where a feature
lives: the main window is 1,812 lines, its helpers are functions that reach into the
window's private fields, 31 source files are under 60 lines, and comments carry
release history and scenario IDs. The project should be readable by a human developer
without changing anything a user sees.

## What Changes

- Small source modules merge within the existing config/core/models/services/ui
  layers (aim: about 75 source files).
- The main window's helpers become classes the window owns, each with its own state;
  the window becomes a short assembly of parts.
- Comments and docstrings become short and present-tense; source drops scenario IDs
  and release history.
- Tests share fixtures and fakes, follow the merged modules, and parametrize
  near-identical cases; every behaviour keeps a test.
- The unused `scripts/spike_webp.py` goes; scripts that share most of their code merge.
- A one-page `ARCHITECTURE.md` maps the code; `docs/m4.md` folds into it.
- AGENTS.md memory lines that name moved code get the new names.
- Coverage (pytest-cov) is measured before and after, as a safety net.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None: nothing a user sees changes (`skip_specs: true`).

## Impact

Every module under `src/chattersyn/`, most test files, a few scripts, `docs/`,
`ARCHITECTURE.md` (new), AGENTS.md memory lines, and `pyproject.toml` / `uv.lock`
(pytest-cov as a dev dependency). CI, the release skills and the setup checklists
keep working with at most one-line updates. Shipped as one release after all five
stages.
