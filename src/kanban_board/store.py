"""Git-backed JSON persistence for the standalone Kanban & bug tracker.

Zero third-party dependencies (Python stdlib only). Each project stores its own
tasks inside its own repository (e.g. ``docs/roadmap.json``) while sharing this
reusable engine.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

VALID_STATUSES: tuple[str, ...] = (
    "backlog",
    "planned",
    "in_progress",
    "testing",
    "done",
)
VALID_TYPES: tuple[str, ...] = ("feature", "bug", "hardware", "chore")
PROTECTED_TYPE_IDS: frozenset[str] = frozenset({"feature", "bug"})
VALID_PRIORITIES: tuple[str, ...] = ("P0", "P1", "P2", "P3")

DEFAULT_TYPE_DEFS: tuple[dict[str, str], ...] = (
    {"id": "feature", "label": "Feature", "color": "#38bdf8"},
    {"id": "bug", "label": "Bug", "color": "#f87171"},
    {"id": "hardware", "label": "Hardware", "color": "#fbbf24"},
    {"id": "chore", "label": "Chore", "color": "#a78bfa"},
)

DEFAULT_COLOR_PALETTE: tuple[str, ...] = (
    "#38bdf8",
    "#a78bfa",
    "#34d399",
    "#fbbf24",
    "#f43f5e",
    "#3b82f6",
    "#f97316",
    "#10b981",
    "#ec4899",
    "#84cc16",
)

DEFAULT_CATEGORY_COLORS: dict[str, str] = {
    "software": "#3b82f6",
    "hardware": "#f97316",
    "privacy & security": "#f43f5e",
    "productionization": "#eab308",
    "qa": "#10b981",
}

DEFAULT_PHASE_COLORS: dict[str, str] = {
    "phase 1": "#38bdf8",
    "phase 2": "#a78bfa",
    "phase 3": "#34d399",
    "phase 4": "#f472b6",
}

DEFAULT_COLUMNS: tuple[dict[str, str], ...] = (
    {"id": "backlog", "label": "Backlog"},
    {"id": "planned", "label": "Planned / Next"},
    {"id": "in_progress", "label": "In Progress"},
    {"id": "testing", "label": "Testing / QA"},
    {"id": "done", "label": "Done"},
)

DEFAULT_PHASES: tuple[str, ...] = (
    "Phase 1",
    "Phase 2",
    "Phase 3",
    "Phase 4",
)

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "Software",
    "Hardware",
    "Privacy & Security",
    "Productionization",
    "QA",
)

DEFAULT_TAGS: tuple[str, ...] = (
    "frontend",
    "backend",
    "api",
    "ui",
    "data",
    "docs",
    "testing",
    "infra",
    "bug",
)

_SHA_RE = re.compile(r"^[0-9a-fA-F]{6,40}$")
_PREFIX_CLEAN_RE = re.compile(r"[^A-Za-z0-9]+")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TYPE_ID_CLEAN_RE = re.compile(r"[^a-z0-9_]+")
_GH_NOREPLY_RE = re.compile(
    r"^(?:\d+\+)?([A-Za-z0-9-]+)@users\.noreply\.github\.com$",
    re.IGNORECASE,
)


def sanitize_hex_color(raw: Any, fallback: str = "#38bdf8") -> str:
    """Validate a 6-digit hex color string (``#rrggbb``) or use fallback."""
    cleaned = str(raw or "").strip()
    if _HEX_COLOR_RE.match(cleaned):
        return cleaned.lower()
    fb = str(fallback or "").strip()
    return fb.lower() if _HEX_COLOR_RE.match(fb) else "#38bdf8"


def _slugify_type_id(raw: Any) -> str:
    """Normalize a card type identifier slug (lowercase ``[a-z0-9_]``)."""
    cleaned = _TYPE_ID_CLEAN_RE.sub("_", str(raw or "").strip().lower())
    return cleaned.strip("_")[:24]


def _default_taxonomy_color(name: str, kind: str, index: int = 0) -> str:
    """Return a deterministic default hex color for a taxonomy entry."""
    low = name.strip().lower()
    if kind == "type":
        for entry in DEFAULT_TYPE_DEFS:
            if entry["id"] == low:
                return entry["color"]
    elif kind == "phase":
        if low in DEFAULT_PHASE_COLORS:
            return DEFAULT_PHASE_COLORS[low]
    elif kind == "category" and low in DEFAULT_CATEGORY_COLORS:
        return DEFAULT_CATEGORY_COLORS[low]
    seed = sum(ord(ch) for ch in low) + index
    return DEFAULT_COLOR_PALETTE[seed % len(DEFAULT_COLOR_PALETTE)]


def _sanitize_type_defs(
    raw: Any, *, item_types: list[str] | None = None
) -> list[dict[str, str]]:
    """Normalize card type definitions (`{id, label, color}`)."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    by_id_defaults = {t["id"]: t for t in DEFAULT_TYPE_DEFS}

    def _add(tid: str, label: str, color: Any) -> None:
        slug = _slugify_type_id(tid)
        if not slug or slug in seen:
            return
        seen.add(slug)
        fb_def = by_id_defaults.get(slug)
        fb_color = (
            fb_def["color"]
            if fb_def
            else _default_taxonomy_color(slug, "type", len(out))
        )
        clean_label = str(label or "").strip()[:40] or (
            fb_def["label"] if fb_def else slug.replace("_", " ").title()
        )
        out.append(
            {
                "id": slug,
                "label": clean_label,
                "color": sanitize_hex_color(color, fallback=fb_color),
            }
        )

    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                tid = str(entry.get("id", "") or entry.get("label", ""))
                _add(
                    tid,
                    str(entry.get("label", "")),
                    entry.get("color", ""),
                )
            elif isinstance(entry, str):
                _add(entry, entry.title(), "")
        # Ensure core fallback & bug types always remain present.
        for req in ("feature", "bug"):
            if req not in seen:
                d = by_id_defaults[req]
                _add(d["id"], d["label"], d["color"])
    else:
        for d in DEFAULT_TYPE_DEFS:
            _add(d["id"], d["label"], d["color"])

    for extra_t in item_types or []:
        _add(extra_t, extra_t.replace("_", " ").title(), "")
    return out


def _sanitize_named_taxonomy(
    raw: Any,
    *,
    defaults: tuple[str, ...],
    item_values: list[str],
    kind: str,
) -> list[dict[str, str]]:
    """Normalize category or phase definitions (`{name, color}`)."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(name: str, color: Any = "") -> None:
        cleaned = str(name or "").strip()[:64]
        if not cleaned:
            return
        low = cleaned.lower()
        if low in seen:
            return
        seen.add(low)
        fb = _default_taxonomy_color(cleaned, kind, len(out))
        out.append(
            {
                "name": cleaned,
                "color": sanitize_hex_color(color, fallback=fb),
            }
        )

    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                _add(str(entry.get("name", "")), entry.get("color", ""))
            elif isinstance(entry, str):
                _add(entry, "")
    else:
        for default_name in defaults:
            _add(default_name, "")

    for used in item_values:
        _add(used, "")
    return out


def _sanitize_assignee(raw: Any) -> str:
    """Normalize a GitHub/git contributor handle (strips leading ``@``)."""
    cleaned = str(raw or "").strip().lstrip("@").strip()
    return cleaned[:64]


@dataclass(frozen=True, slots=True)
class BoardConfig:
    """Project-level customization for a Kanban board instance."""

    project: str = "Project Roadmap"
    item_prefix: str = "TASK"
    bug_prefix: str = "BUG"
    data_label: str = "docs/roadmap.json"
    api_prefix: str = "/api/roadmap"
    page_path: str = "/roadmap"
    suggested_phases: tuple[str, ...] = DEFAULT_PHASES
    suggested_categories: tuple[str, ...] = DEFAULT_CATEGORIES
    suggested_tags: tuple[str, ...] = DEFAULT_TAGS

    def normalized_prefix(self, item_type: str) -> str:
        """Return the uppercase alphanumeric ID prefix for an item type."""
        raw = self.bug_prefix if item_type == "bug" else self.item_prefix
        cleaned = _PREFIX_CLEAN_RE.sub("", raw).upper()
        return cleaned or ("BUG" if item_type == "bug" else "TASK")


def _utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with second precision."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _normalize_remote_url(raw: str) -> str:
    """Convert an SSH or HTTP(S) git remote into a safe web-browsable URL.

    Enforces ``http`` / ``https`` schemes only (blocking ``javascript:``,
    ``data:``, ``file:``, etc.) and strips embedded ``username:password@``
    credentials so tokens never leak into ``roadmap.json`` or HTTP APIs.
    """
    cleaned = str(raw or "").strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        return ""
    if cleaned.startswith("git@") and ":" in cleaned:
        host_and_path = cleaned.split("@", 1)[1]
        host, path = host_and_path.split(":", 1)
        cleaned = f"https://{host}/{path.lstrip('/')}"
    elif cleaned.startswith("ssh://"):
        parsed_ssh = urlsplit(cleaned)
        if not parsed_ssh.hostname:
            return ""
        host = parsed_ssh.hostname
        if ":" in host:
            host = f"[{host}]"
        cleaned = f"https://{host}/{parsed_ssh.path.lstrip('/')}"

    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return ""

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return ""

    hostname = parts.hostname
    if not hostname:
        return ""
    host_out = f"[{hostname}]" if ":" in hostname else hostname
    try:
        port = parts.port
    except ValueError:
        return ""
    netloc = f"{host_out}:{port}" if port is not None else host_out

    path = parts.path or ""
    if path.endswith(".git"):
        path = path[:-4]
    path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, "", "")).rstrip("/")


def detect_git_root(start: Path | None = None) -> Path:
    """Return the enclosing git repository root, or ``start``/cwd if none."""
    base = (start or Path.cwd()).resolve()
    if base.is_file():
        base = base.parent
    git_bin = shutil.which("git")
    if git_bin is None:
        return base
    try:
        proc = subprocess.run(  # noqa: S603
            [git_bin, "rev-parse", "--show-toplevel"],
            cwd=str(base),
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return base
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return base


def detect_repo_url(root: Path | None = None) -> str:
    """Detect the GitHub/Git web URL from ``git remote get-url origin``."""
    git_bin = shutil.which("git")
    if git_bin is None:
        return ""
    cwd = (root or Path.cwd()).resolve()
    try:
        proc = subprocess.run(  # noqa: S603
            [git_bin, "remote", "get-url", "origin"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    return _normalize_remote_url(proc.stdout)


def detect_git_contributor(root: Path | None = None) -> str:
    """Detect the active git/GitHub contributor handle for audit trails."""
    git_bin = shutil.which("git")
    if git_bin is None:
        return ""
    cwd = (root or Path.cwd()).resolve()
    for key in ("user.name", "user.email"):
        try:
            proc = subprocess.run(  # noqa: S603
                [git_bin, "config", "--get", key],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        val = proc.stdout.strip()
        if proc.returncode != 0 or not val:
            continue
        if key == "user.email":
            match = _GH_NOREPLY_RE.match(val)
            if match:
                return _sanitize_assignee(match.group(1))
            continue
        return _sanitize_assignee(val)
    return ""


def list_git_contributors(
    limit: int = 200, root: Path | None = None
) -> list[str]:
    """Return deduplicated contributor handles from git history & config."""
    seen: list[str] = []
    current = detect_git_contributor(root)
    if current:
        seen.append(current)
    git_bin = shutil.which("git")
    if git_bin is None:
        return seen
    cwd = (root or Path.cwd()).resolve()
    count = max(1, min(500, int(limit)))
    try:
        proc = subprocess.run(  # noqa: S603
            [git_bin, "log", f"-n{count}", "--format=%an"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=4.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return seen
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            handle = _sanitize_assignee(line)
            if handle and handle not in seen:
                seen.append(handle)
    return seen


def list_recent_commits(
    limit: int = 80, root: Path | None = None
) -> list[dict[str, str]]:
    """Return recent git commits from a local repository.

    Args:
        limit: Maximum number of commits to return (clamped to 1..200).
        root: Repository directory to inspect (defaults to current directory).

    Returns:
        List of ``{"sha", "full_sha", "date", "author", "subject"}`` dicts.
    """
    git_bin = shutil.which("git")
    if git_bin is None:
        return []
    cwd = (root or Path.cwd()).resolve()
    count = max(1, min(200, int(limit)))
    try:
        proc = subprocess.run(  # noqa: S603
            [
                git_bin,
                "log",
                f"-n{count}",
                "--format=%h\t%H\t%ad\t%an\t%s",
                "--date=short",
            ],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=4.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("git log unavailable: %s", exc)
        return []

    if proc.returncode != 0:
        return []

    commits: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t", 4)
        if len(parts) != 5:
            continue
        short_sha, full_sha, date_s, author, subject = parts
        commits.append(
            {
                "sha": short_sha.strip(),
                "full_sha": full_sha.strip(),
                "date": date_s.strip(),
                "author": _sanitize_assignee(author),
                "subject": subject.strip(),
            }
        )
    return commits


def _sanitize_commit(raw: Any) -> dict[str, str] | None:
    """Normalize a commit entry into ``{sha, subject, date[, author]}``."""
    if isinstance(raw, str):
        sha = raw.strip()
        if not _SHA_RE.match(sha):
            return None
        return {"sha": sha[:10], "subject": "", "date": ""}
    if not isinstance(raw, dict):
        return None
    sha = str(raw.get("sha", "")).strip()
    if not _SHA_RE.match(sha):
        return None
    entry: dict[str, str] = {
        "sha": sha[:10],
        "subject": str(raw.get("subject", "")).strip()[:200],
        "date": str(raw.get("date", "")).strip()[:32],
    }
    author = _sanitize_assignee(raw.get("author", ""))
    if author:
        entry["author"] = author
    return entry


def _sanitize_item(
    raw: dict[str, Any],
    fallback_id: str,
    *,
    valid_types: frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Validate and normalize a single Kanban card payload."""
    item_id = str(raw.get("id", "")).strip() or fallback_id
    title = str(raw.get("title", "")).strip() or "Untitled item"
    allowed_types = valid_types if valid_types else frozenset(VALID_TYPES)
    item_type = _slugify_type_id(raw.get("type", "feature")) or "feature"
    if item_type not in allowed_types:
        item_type = "feature"

    status = str(raw.get("status", "backlog")).strip().lower()
    if status not in VALID_STATUSES:
        status = "backlog"

    priority = str(raw.get("priority", "P2")).strip().upper()
    if priority not in VALID_PRIORITIES:
        priority = "P2"

    phase = str(raw.get("phase", "")).strip()[:64]
    category = str(raw.get("category", "")).strip()[:64]
    assignee = _sanitize_assignee(raw.get("assignee", ""))
    description = str(raw.get("description", "")).strip()
    repro_steps = str(raw.get("repro_steps", "")).strip()

    raw_tags = raw.get("tags") or []
    tags: list[str] = []
    if isinstance(raw_tags, str):
        raw_tags = [t.strip() for t in raw_tags.split(",")]
    if isinstance(raw_tags, list):
        seen_tags: set[str] = set()
        for tag in raw_tags:
            cleaned = str(tag).strip().lower()
            if cleaned and cleaned not in seen_tags:
                seen_tags.add(cleaned)
                tags.append(cleaned[:32])

    raw_commits = raw.get("commits") or []
    commits: list[dict[str, str]] = []
    seen_shas: set[str] = set()
    if isinstance(raw_commits, list):
        for entry in raw_commits:
            norm = _sanitize_commit(entry)
            if norm is not None:
                key = norm["sha"].lower()
                if key not in seen_shas:
                    seen_shas.add(key)
                    commits.append(norm)

    now = _utc_now_iso()
    created_at = str(raw.get("created_at", "")).strip() or now
    updated_at = str(raw.get("updated_at", "")).strip() or now

    return {
        "id": item_id,
        "title": title,
        "type": item_type,
        "status": status,
        "priority": priority,
        "phase": phase,
        "category": category,
        "assignee": assignee,
        "tags": tags,
        "description": description,
        "repro_steps": repro_steps,
        "commits": commits,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _next_item_id(
    items: list[dict[str, Any]],
    item_type: str,
    config: BoardConfig,
) -> str:
    """Generate the next sequential ``<PREFIX>-###`` card identifier."""
    prefix = config.normalized_prefix(item_type)
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    max_num = 0
    for item in items:
        match = pattern.match(str(item.get("id", "")))
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"{prefix}-{max_num + 1:03d}"


class RoadmapStore:
    """JSON file store for a project's Kanban roadmap and bug tracker."""

    def __init__(
        self,
        path: Path,
        root: Path | None = None,
        config: BoardConfig | None = None,
    ) -> None:
        """Initialize the roadmap store.

        Args:
            path: Path to the project-local JSON roadmap file.
            root: Optional git repository root for commit lookups (auto-detected
                from ``path`` when omitted).
            config: Optional :class:`BoardConfig` controlling prefixes and
                default project metadata.
        """
        self.path = Path(path)
        self.root = (
            Path(root).resolve()
            if root is not None
            else detect_git_root(self.path)
        )
        self.config = config or BoardConfig(project=self.root.name or "Roadmap")

    def _empty_board(self) -> dict[str, Any]:
        return {
            "version": 1,
            "project": self.config.project,
            "repo_url": detect_repo_url(self.root),
            "updated_at": _utc_now_iso(),
            "columns": [dict(c) for c in DEFAULT_COLUMNS],
            "types": _sanitize_type_defs(None),
            "categories": _sanitize_named_taxonomy(
                None,
                defaults=self.config.suggested_categories,
                item_values=[],
                kind="category",
            ),
            "phases": _sanitize_named_taxonomy(
                None,
                defaults=self.config.suggested_phases,
                item_values=[],
                kind="phase",
            ),
            "items": [],
        }

    def load(self) -> dict[str, Any]:
        """Load and normalize the roadmap board from disk."""
        if not self.path.is_file():
            return self._empty_board()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning(
                "Failed to read roadmap %s (%s); returning empty board",
                self.path,
                exc,
            )
            return self._empty_board()

        if not isinstance(raw, dict):
            return self._empty_board()

        repo_url = _normalize_remote_url(
            str(raw.get("repo_url", ""))
        ) or detect_repo_url(self.root)
        raw_items = raw.get("items")
        raw_item_dicts = (
            [e for e in raw_items if isinstance(e, dict)]
            if isinstance(raw_items, list)
            else []
        )
        used_types = [
            _slugify_type_id(e.get("type", ""))
            for e in raw_item_dicts
            if e.get("type")
        ]
        types = _sanitize_type_defs(raw.get("types"), item_types=used_types)
        allowed_types = {t["id"] for t in types} | set(VALID_TYPES)

        items: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for entry in raw_item_dicts:
            item_type = _slugify_type_id(entry.get("type", "feature"))
            fallback = _next_item_id(items, item_type or "feature", self.config)
            sanitized = _sanitize_item(
                entry, fallback_id=fallback, valid_types=allowed_types
            )
            if sanitized["id"] in seen_ids:
                sanitized["id"] = _next_item_id(
                    items, sanitized["type"], self.config
                )
            seen_ids.add(sanitized["id"])
            items.append(sanitized)

        categories = _sanitize_named_taxonomy(
            raw.get("categories"),
            defaults=self.config.suggested_categories,
            item_values=[it["category"] for it in items if it["category"]],
            kind="category",
        )
        phases = _sanitize_named_taxonomy(
            raw.get("phases"),
            defaults=self.config.suggested_phases,
            item_values=[it["phase"] for it in items if it["phase"]],
            kind="phase",
        )

        return {
            "version": int(raw.get("version", 1)),
            "project": str(raw.get("project", self.config.project)).strip()
            or self.config.project,
            "repo_url": repo_url,
            "updated_at": str(raw.get("updated_at", "")).strip()
            or _utc_now_iso(),
            "columns": [dict(c) for c in DEFAULT_COLUMNS],
            "types": types,
            "categories": categories,
            "phases": phases,
            "items": items,
        }

    def save(self, board: dict[str, Any]) -> dict[str, Any]:
        """Validate and atomically write the roadmap board to disk."""
        raw_items = board.get("items")
        raw_item_dicts = (
            [e for e in raw_items if isinstance(e, dict)]
            if isinstance(raw_items, list)
            else []
        )
        raw_types = board.get("types")
        if isinstance(raw_types, list):
            types = _sanitize_type_defs(raw_types)
            allowed_types = {t["id"] for t in types}
        else:
            used_types = [
                _slugify_type_id(e.get("type", ""))
                for e in raw_item_dicts
                if e.get("type")
            ]
            types = _sanitize_type_defs(None, item_types=used_types)
            allowed_types = {t["id"] for t in types} | set(VALID_TYPES)

        items: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for entry in raw_item_dicts:
            item_type = _slugify_type_id(entry.get("type", "feature"))
            fallback = _next_item_id(items, item_type or "feature", self.config)
            sanitized = _sanitize_item(
                entry, fallback_id=fallback, valid_types=allowed_types
            )
            if sanitized["id"] in seen_ids:
                sanitized["id"] = _next_item_id(
                    items, sanitized["type"], self.config
                )
            seen_ids.add(sanitized["id"])
            items.append(sanitized)

        categories = _sanitize_named_taxonomy(
            board.get("categories"),
            defaults=self.config.suggested_categories,
            item_values=[it["category"] for it in items if it["category"]],
            kind="category",
        )
        phases = _sanitize_named_taxonomy(
            board.get("phases"),
            defaults=self.config.suggested_phases,
            item_values=[it["phase"] for it in items if it["phase"]],
            kind="phase",
        )

        normalized: dict[str, Any] = {
            "version": 1,
            "project": str(board.get("project", self.config.project)).strip()
            or self.config.project,
            "repo_url": _normalize_remote_url(str(board.get("repo_url", "")))
            or detect_repo_url(self.root),
            "updated_at": _utc_now_iso(),
            "columns": [dict(c) for c in DEFAULT_COLUMNS],
            "types": types,
            "categories": categories,
            "phases": phases,
            "items": items,
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".json.tmp")
        encoded = json.dumps(normalized, indent=2, ensure_ascii=False) + "\n"
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(encoded)
        tmp_path.replace(self.path)
        return normalized

    def upsert_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create or update a single card and persist the updated board.

        Args:
            payload: Card fields. If ``id`` matches an existing card, it is
                updated in place; otherwise a new sequential ID is assigned.

        Returns:
            Dictionary with ``item`` and full updated ``board``.
        """
        board = self.load()
        items: list[dict[str, Any]] = board["items"]
        allowed_types = {t["id"] for t in board["types"]} | set(VALID_TYPES)
        target_id = str(payload.get("id", "")).strip()
        existing_idx = next(
            (i for i, it in enumerate(items) if it["id"] == target_id),
            None,
        )

        now = _utc_now_iso()
        explicit_assignee = "assignee" in payload
        if existing_idx is not None:
            merged = dict(items[existing_idx])
            merged.update(payload)
            merged["id"] = items[existing_idx]["id"]
            merged["created_at"] = items[existing_idx]["created_at"]
            merged["updated_at"] = now
            sanitized = _sanitize_item(
                merged, fallback_id=merged["id"], valid_types=allowed_types
            )
            if (
                not sanitized["assignee"]
                and not explicit_assignee
                and sanitized["status"] in ("in_progress", "testing", "done")
            ):
                sanitized["assignee"] = detect_git_contributor(self.root)
            items[existing_idx] = sanitized
        else:
            item_type = _slugify_type_id(payload.get("type", "feature"))
            new_id = target_id or _next_item_id(
                items, item_type or "feature", self.config
            )
            merged = dict(payload)
            merged["id"] = new_id
            merged["created_at"] = now
            merged["updated_at"] = now
            sanitized = _sanitize_item(
                merged, fallback_id=new_id, valid_types=allowed_types
            )
            if (
                not sanitized["assignee"]
                and not explicit_assignee
                and sanitized["status"] in ("in_progress", "testing", "done")
            ):
                sanitized["assignee"] = detect_git_contributor(self.root)
            items.append(sanitized)

        saved = self.save(board)
        saved_item = next(
            it for it in saved["items"] if it["id"] == sanitized["id"]
        )
        return {"item": saved_item, "board": saved}

    def save_taxonomy_entry(
        self, kind: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Create, rename, or recolor a category, phase, or card type."""
        norm_kind = kind.strip().lower()
        board = self.load()
        now = _utc_now_iso()

        if norm_kind in ("category", "phase"):
            list_key = "categories" if norm_kind == "category" else "phases"
            item_key = "category" if norm_kind == "category" else "phase"
            entries: list[dict[str, str]] = board[list_key]
            name = str(payload.get("name", "")).strip()[:64]
            if not name:
                raise ValueError(f"{norm_kind.title()} name is required.")
            old_name = str(payload.get("old_name", "")).strip()[:64]
            match_key = old_name.lower() if old_name else name.lower()
            target_idx = next(
                (
                    i
                    for i, e in enumerate(entries)
                    if e["name"].lower() == match_key
                ),
                None,
            )
            conflict = next(
                (
                    i
                    for i, e in enumerate(entries)
                    if e["name"].lower() == name.lower() and i != target_idx
                ),
                None,
            )
            if conflict is not None:
                raise ValueError(
                    f"{norm_kind.title()} '{name}' already exists."
                )

            fallback_color = (
                entries[target_idx]["color"]
                if target_idx is not None
                else _default_taxonomy_color(name, norm_kind, len(entries))
            )
            color = sanitize_hex_color(
                payload.get("color", ""), fallback=fallback_color
            )
            if target_idx is not None:
                prev_name = entries[target_idx]["name"]
                entries[target_idx] = {"name": name, "color": color}
                if prev_name != name:
                    for item in board["items"]:
                        if (
                            str(item.get(item_key, "")).lower()
                            == prev_name.lower()
                        ):
                            item[item_key] = name
                            item["updated_at"] = now
            else:
                entries.append({"name": name, "color": color})
            saved = self.save(board)
            return {"board": saved}

        if norm_kind == "type":
            types: list[dict[str, str]] = board["types"]
            old_id = _slugify_type_id(payload.get("old_id", ""))
            label = str(payload.get("label", "")).strip()[:40]
            raw_id = _slugify_type_id(payload.get("id") or label)
            match_id = old_id or raw_id
            target_idx = (
                next(
                    (i for i, t in enumerate(types) if t["id"] == match_id),
                    None,
                )
                if match_id
                else None
            )
            if target_idx is not None:
                prev_id = types[target_idx]["id"]
                if prev_id in PROTECTED_TYPE_IDS:
                    final_id = prev_id
                else:
                    final_id = raw_id or prev_id
                conflict = next(
                    (
                        i
                        for i, t in enumerate(types)
                        if t["id"] == final_id and i != target_idx
                    ),
                    None,
                )
                if conflict is not None:
                    raise ValueError(f"Type '{final_id}' already exists.")
                final_label = label or types[target_idx]["label"]
                color = sanitize_hex_color(
                    payload.get("color", ""),
                    fallback=types[target_idx]["color"],
                )
                types[target_idx] = {
                    "id": final_id,
                    "label": final_label,
                    "color": color,
                }
                if final_id != prev_id:
                    for item in board["items"]:
                        if str(item.get("type", "")).lower() == prev_id:
                            item["type"] = final_id
                            item["updated_at"] = now
            else:
                if not raw_id:
                    raise ValueError("Type label or identifier is required.")
                if any(t["id"] == raw_id for t in types):
                    raise ValueError(f"Type '{raw_id}' already exists.")
                final_label = label or raw_id.replace("_", " ").title()
                color = sanitize_hex_color(
                    payload.get("color", ""),
                    fallback=_default_taxonomy_color(
                        raw_id, "type", len(types)
                    ),
                )
                types.append(
                    {"id": raw_id, "label": final_label, "color": color}
                )
            saved = self.save(board)
            return {"board": saved}

        raise ValueError(f"Unsupported taxonomy kind: {kind!r}")

    def delete_taxonomy_entry(
        self, kind: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Delete a category, phase, or custom card type cleanly."""
        norm_kind = kind.strip().lower()
        board = self.load()
        now = _utc_now_iso()

        if norm_kind in ("category", "phase"):
            list_key = "categories" if norm_kind == "category" else "phases"
            item_key = "category" if norm_kind == "category" else "phase"
            target = str(
                payload.get("name", payload.get("old_name", ""))
            ).strip()
            if not target:
                raise ValueError(f"{norm_kind.title()} name is required.")
            entries: list[dict[str, str]] = board[list_key]
            remaining = [
                e for e in entries if e["name"].lower() != target.lower()
            ]
            if len(remaining) == len(entries):
                raise ValueError(f"{norm_kind.title()} '{target}' not found.")
            board[list_key] = remaining
            replacement = str(payload.get("replacement", "")).strip()[:64]
            if replacement and replacement.lower() not in {
                e["name"].lower() for e in remaining
            }:
                replacement = ""
            for item in board["items"]:
                if str(item.get(item_key, "")).lower() == target.lower():
                    item[item_key] = replacement
                    item["updated_at"] = now
            saved = self.save(board)
            return {"board": saved}

        if norm_kind == "type":
            target_id = _slugify_type_id(
                payload.get("id") or payload.get("old_id") or ""
            )
            if not target_id:
                raise ValueError("Type identifier is required.")
            if target_id in PROTECTED_TYPE_IDS:
                raise ValueError(
                    f"Built-in type '{target_id}' cannot be deleted."
                )
            types: list[dict[str, str]] = board["types"]
            remaining = [t for t in types if t["id"] != target_id]
            if len(remaining) == len(types):
                raise ValueError(f"Type '{target_id}' not found.")
            board["types"] = remaining
            valid_remaining = {t["id"] for t in remaining}
            replacement = _slugify_type_id(payload.get("replacement", ""))
            if replacement not in valid_remaining:
                replacement = (
                    "feature"
                    if "feature" in valid_remaining
                    else remaining[0]["id"]
                )
            for item in board["items"]:
                if str(item.get("type", "")).lower() == target_id:
                    item["type"] = replacement
                    item["updated_at"] = now
            saved = self.save(board)
            return {"board": saved}

        raise ValueError(f"Unsupported taxonomy kind: {kind!r}")

    def delete_item(self, item_id: str) -> dict[str, Any]:
        """Delete a card by ID and persist the updated board."""
        board = self.load()
        before = len(board["items"])
        board["items"] = [
            it for it in board["items"] if it["id"] != item_id.strip()
        ]
        deleted = len(board["items"]) < before
        saved = self.save(board) if deleted else board
        return {"deleted": deleted, "board": saved}

    def recent_commits(self, limit: int = 80) -> dict[str, Any]:
        """Return recent git commits, repository URL, and contributors."""
        return {
            "repo_url": detect_repo_url(self.root),
            "current_contributor": detect_git_contributor(self.root),
            "contributors": list_git_contributors(root=self.root),
            "commits": list_recent_commits(limit=limit, root=self.root),
        }
