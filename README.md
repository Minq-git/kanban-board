# `kanban-board` — Reusable Git-Backed Kanban & Bug Tracker

A zero-dependency (Python 3.11+ stdlib only) local Kanban roadmap & bug tracker designed to drop into any repository while keeping **each project's tasks committed right alongside its source code** (for example, `docs/roadmap.json`).

## Features
- **Project-local JSON source of truth (`RoadmapStore`)** — crisp, human- and AI-readable JSON diffs committed alongside your code.
- **Customizable Categories, Phases, Types & Colors** — create, rename, recolor, and delete custom Categories, Phases, and Card Types (rewriting matching cards atomically and persisting per-board color schemes across light & dark themes).
- **Assigned Contributor Avatars** — displays each assignee's GitHub profile photo and `@handle` cleanly in the bottom-right corner of cards via a strict same-origin avatar route (`/avatar/<handle>`) with bounded HTTPS TLS fetching and automatic offline/SVG initials fallback.
- **Linked Cards & Git Commit Tagging** — cross-links related/verification cards, browses local `git log` commits, and renders clickable commit badges separated cleanly from card assignees.
- **First-class Bug Tracking** — dedicated `+ File Bug` flow (`BUG-###`) with `repro_steps` Markdown editor/preview and severity badges (`P0`–`P3`).
- **Built-In Presubmit & CI Hygiene Gate (`kanban-board check`)** — validates JSON schema, completed-card commit/checklist/assignee audit trails, `commit-msg` card ID references, and CI push/PR roadmap synchronization.
- **Hardened Local HTTP Server (`serve_board` & `KanbanRouter`)** — loopback-first binding (`127.0.0.1`), `Host` header DNS-rebinding checks, `Sec-Fetch-Site` / `Origin` / `Referer` same-origin enforcement, constant-time CSRF/bearer tokens, strict Content-Security-Policy, and remote credential stripping.

## Installation

Install directly from GitHub into any project's dev/tooling environment (or via an optional extra in `pyproject.toml`):

```bash
pip install "kanban-board @ git+https://github.com/Minq-git/kanban-board.git@v0.1.0"
```

For local development across multiple repositories on the same machine:

```bash
git clone https://github.com/Minq-git/kanban-board.git
pip install -e ./kanban-board
```

## Quick Start

### 1. Run the Standalone Visual Board

```bash
kanban-board --file docs/roadmap.json --project "My App" --prefix APP --open
```

Binding to a non-loopback address intentionally requires an explicit `--auth-token` (or `KANBAN_AUTH_TOKEN`):

```bash
kanban-board --host 0.0.0.0 --port 8787 --auth-token "$KANBAN_AUTH_TOKEN"
```

### 2. Embed Inside Any Existing Python Web UI

```python
from pathlib import Path
from kanban_board import BoardConfig, KanbanRouter, RoadmapStore

cfg = BoardConfig(
    project="My App",
    item_prefix="APP",
    bug_prefix="BUG",
    data_label="docs/roadmap.json",
    api_prefix="/api/roadmap",
    page_path="/roadmap",
)
store = RoadmapStore(Path("docs/roadmap.json"), Path("."), cfg)
router = KanbanRouter(store, csrf_token="...", csrf_header="X-CSRF-Token")
```

Dispatch `router.handle_get(self.path)` and `router.handle_post(self.path, payload)` inside your HTTP handler while applying your server's host/origin/CSRF/CSP protections.

### 3. Enforce Roadmap Hygiene in `pre-commit` & CI

```bash
# Board integrity check (pre-commit)
kanban-board check --file docs/roadmap.json

# Commit-message hook check (commit-msg)
kanban-board check --file docs/roadmap.json --commit-msg .git/COMMIT_EDITMSG

# CI PR/push synchronization check
kanban-board check --file docs/roadmap.json --ci-range origin/main..HEAD
```

## Development, Quality & Security Gates

`kanban-board` follows the Google Python Style Guide (`ruff`, `basedpyright`) and enforces automated supply-chain, secret, and HTTP security checks across both `pre-commit` and GitHub Actions CI (see [SECURITY.md](SECURITY.md)):

```bash
pip install -e ".[dev]"
pre-commit install
ruff check .
ruff format --check .
basedpyright
python scripts/check_compliance.py
python scripts/check_readability.py
python scripts/check_maintainability.py
python scripts/check_frontend.py
npx --yes -p typescript tsc --noEmit
pytest --cov=kanban_board --cov-report=term-missing
```

Every commit and push is checked with:
- **Zero-dependency & zero-tracker enforcement** (`scripts/check_compliance.py`)
- **Static & dependency vulnerability scanning:** CodeQL SAST (`python` + `javascript-typescript`), Gitleaks secret scanning, and blocking `pip-audit --strict`
- **CycloneDX SBOM & Release Verification:** signed SHA-256 `SHA256SUMS` / CycloneDX SBOM checks (`scripts/verify_sbom.py`) and clean isolated wheel installation smoke tests

