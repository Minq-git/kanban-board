"""Reusable presubmit & CI roadmap hygiene gate for ``kanban_board``.

Zero third-party dependencies (Python stdlib only) and 100% project-agnostic.
Works across any repository using ``kanban_board`` via ``kanban-board check``
(or ``python -m kanban_board check``) in three modes:

1. **Board integrity (default / ``pre-commit``):** Validates JSON schema,
   unique card IDs, completed-card hygiene (``done`` cards must have >=1
   linked commit, zero unchecked ``- [ ]`` checklist lines, and an assigned
   contributor), and git commit-SHA resolution.
2. **Commit-message presubmit (``--commit-msg <file>``):** Enforces that
   every non-exempt commit references an existing card ID and that staged
   implementation changes never reference a card still sitting untouched in
   ``backlog`` or ``planned``.
3. **CI PR / push range check (``--ci-range <base>..<head>``):** Verifies all
   non-exempt commits in the range reference valid cards and that any PR/push
   modifying implementation files also updates the roadmap JSON file.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kanban_board.store import (
    detect_git_root,
    VALID_PRIORITIES,
    VALID_STATUSES,
    VALID_TYPES,
)

_ACTIVE_OR_DONE_STATUSES: frozenset[str] = frozenset(
    {"in_progress", "testing", "done"}
)
_DEFAULT_CARD_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,7}-\d{3,}\b")
_UNCHECKED_ITEM_RE = re.compile(r"^\s*-\s+\[\s\]\s+", re.MULTILINE)
_EXEMPT_PREFIXES: tuple[str, ...] = (
    "merge ",
    "revert ",
    "fixup! ",
    "squash! ",
    "ci(deps)",
    "build(deps)",
)
_NO_ROADMAP_TAG = "[no-roadmap]"
_ZERO_SHA = "0" * 40


def _build_card_id_regex(
    prefixes: tuple[str, ...] | None = None,
) -> re.Pattern[str]:
    """Return a compiled regex matching valid card IDs."""
    if not prefixes:
        return _DEFAULT_CARD_ID_RE
    cleaned = [re.escape(p.strip().upper()) for p in prefixes if p.strip()]
    if not cleaned:
        return _DEFAULT_CARD_ID_RE
    joined = "|".join(cleaned)
    return re.compile(rf"\b(?:{joined})-\d{{3,}}\b")


def _run_git(
    repo_root: Path, *args: str
) -> subprocess.CompletedProcess[str] | None:
    """Run git with fixed args inside ``repo_root`` (or None if absent)."""
    git_exe = shutil.which("git")
    if not git_exe:
        return None
    try:
        return subprocess.run(  # noqa: S603
            [git_exe, *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None


def _is_git_repo(repo_root: Path) -> bool:
    proc = _run_git(repo_root, "rev-parse", "--is-inside-work-tree")
    return (
        proc is not None
        and proc.returncode == 0
        and proc.stdout.strip() == "true"
    )


def _is_shallow_repo(repo_root: Path) -> bool:
    proc = _run_git(repo_root, "rev-parse", "--is-shallow-repository")
    return (
        proc is not None
        and proc.returncode == 0
        and proc.stdout.strip() == "true"
    )


def is_implementation_path(rel_path: str) -> bool:
    """Return True if ``rel_path`` looks like a production/CI code file."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    if norm.startswith(("src/", "scripts/", ".github/")):
        return True
    if norm in ("pyproject.toml", "package.json", "Cargo.toml", "go.mod"):
        return True
    return norm.startswith("docs/") and norm.endswith((".html", ".js"))


def is_exempt_commit_message(message: str) -> bool:
    """Return True for merge/revert/Dependabot commits or ``[no-roadmap]``."""
    cleaned_lines = [
        line.strip()
        for line in message.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not cleaned_lines:
        return False
    subject_low = cleaned_lines[0].lower()
    if any(subject_low.startswith(prefix) for prefix in _EXEMPT_PREFIXES):
        return True
    full_low = "\n".join(cleaned_lines).lower()
    return _NO_ROADMAP_TAG in full_low


def extract_card_ids(
    message: str,
    *,
    prefixes: tuple[str, ...] | None = None,
) -> list[str]:
    """Return deduplicated card IDs referenced in ``message``."""
    pattern = _build_card_id_regex(prefixes)
    cleaned = "\n".join(
        line
        for line in message.splitlines()
        if not line.lstrip().startswith("#")
    )
    seen: list[str] = []
    for match in pattern.findall(cleaned):
        if match not in seen:
            seen.append(match)
    return seen


def infer_board_prefixes(items: dict[str, dict[str, Any]]) -> tuple[str, ...]:
    """Infer unique card ID prefixes (e.g. ``('BUG', 'TASK')``) from items."""
    prefixes: set[str] = set()
    for card_id in items:
        if "-" in card_id:
            prefix = card_id.split("-", 1)[0].strip().upper()
            if prefix:
                prefixes.add(prefix)
    return tuple(sorted(prefixes))


def load_roadmap_items(
    roadmap_path: Path,
    *,
    prefixes: tuple[str, ...] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Load a roadmap JSON file and return ``(items_by_id, errors)``."""
    errors: list[str] = []
    if not roadmap_path.is_file():
        return {}, [f"Missing roadmap file: {roadmap_path}"]
    try:
        data = json.loads(roadmap_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {}, [f"Invalid JSON in {roadmap_path}: {exc}"]

    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        return {}, [f"Roadmap file {roadmap_path} missing 'items' list"]

    id_re = _build_card_id_regex(prefixes)
    items_by_id: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            errors.append(f"Roadmap item #{idx} is not a JSON object")
            continue
        card_id = str(item.get("id", "")).strip()
        if not card_id or not id_re.fullmatch(card_id):
            errors.append(
                f"Roadmap item #{idx} has invalid card ID: {card_id!r}"
            )
            continue
        if card_id in items_by_id:
            errors.append(f"Duplicate roadmap card ID: {card_id}")
            continue
        items_by_id[card_id] = item
    return items_by_id, errors


def _board_allowed_types(roadmap_path: Path) -> set[str]:
    """Read custom type slugs declared on a board (falling back to defaults)."""
    try:
        raw = json.loads(roadmap_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set(VALID_TYPES)
    if not isinstance(raw, dict) or not isinstance(raw.get("types"), list):
        return set(VALID_TYPES)
    custom: set[str] = set()
    for entry in raw["types"]:
        if isinstance(entry, dict):
            tid = str(entry.get("id", "")).strip().lower()
        elif isinstance(entry, str):
            tid = entry.strip().lower()
        else:
            continue
        if tid:
            custom.add(tid)
    return custom or set(VALID_TYPES)


def check_board_integrity(
    repo_root: Path,
    *,
    roadmap_rel: str = "docs/roadmap.json",
    verify_git_shas: bool = True,
    require_assignee_on_done: bool = True,
    prefixes: tuple[str, ...] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Validate roadmap schema, completed-card audit trail, and linked SHAs."""
    roadmap_path = (
        Path(roadmap_rel)
        if Path(roadmap_rel).is_absolute()
        else repo_root / roadmap_rel
    )
    items, errors = load_roadmap_items(roadmap_path, prefixes=prefixes)
    if not items and errors:
        return items, errors

    allowed_types = _board_allowed_types(roadmap_path)
    can_verify_shas = (
        verify_git_shas
        and _is_git_repo(repo_root)
        and not _is_shallow_repo(repo_root)
    )

    for card_id, item in items.items():
        status = str(item.get("status", ""))
        item_type = str(item.get("type", ""))
        priority = str(item.get("priority", ""))
        assignee = str(item.get("assignee", "")).strip().lstrip("@")
        desc = str(item.get("description", ""))
        commits = item.get("commits", [])

        if status not in VALID_STATUSES:
            errors.append(f"{card_id}: invalid status {status!r}")
        if item_type not in allowed_types:
            errors.append(f"{card_id}: invalid type {item_type!r}")
        if priority not in VALID_PRIORITIES:
            errors.append(f"{card_id}: invalid priority {priority!r}")
        if not isinstance(commits, list):
            errors.append(f"{card_id}: 'commits' must be a list")
            commits = []

        if status == "done":
            if not commits:
                errors.append(
                    f"{card_id}: marked 'done' without any linked commit in "
                    "'commits'"
                )
            if _UNCHECKED_ITEM_RE.search(desc):
                errors.append(
                    f"{card_id}: marked 'done' but still has unchecked "
                    "'- [ ]' checklist items in description"
                )
            if require_assignee_on_done and not assignee:
                errors.append(
                    f"{card_id}: marked 'done' without an 'assignee' "
                    "contributor handle for audit trail"
                )

        for entry in commits:
            if not isinstance(entry, dict) or not entry.get("sha"):
                errors.append(f"{card_id}: malformed commit link {entry!r}")
                continue
            sha = str(entry["sha"]).strip()
            if can_verify_shas:
                proc = _run_git(
                    repo_root, "cat-file", "-e", f"{sha}^{{commit}}"
                )
                if proc is None or proc.returncode != 0:
                    errors.append(
                        f"{card_id}: linked commit SHA {sha!r} does not exist "
                        "in git history"
                    )

    return items, errors


def check_commit_message(
    message: str,
    items: dict[str, dict[str, Any]],
    staged_files: list[str],
    *,
    prefixes: tuple[str, ...] | None = None,
    impl_matcher: Callable[[str], bool] = is_implementation_path,
) -> list[str]:
    """Validate commit message references valid active roadmap card(s)."""
    if is_exempt_commit_message(message):
        return []

    effective_prefixes = prefixes or infer_board_prefixes(items) or None
    errors: list[str] = []
    card_ids = extract_card_ids(message, prefixes=effective_prefixes)
    if not card_ids:
        return [
            "Commit message must reference a roadmap card ID (e.g. "
            "'(TASK-001)' or '(BUG-001)'), or include '[no-roadmap]' for "
            "trivial typo/formatting changes."
        ]

    has_impl_files = any(impl_matcher(f) for f in staged_files)
    for card_id in card_ids:
        card = items.get(card_id)
        if card is None:
            errors.append(
                f"Commit references unknown roadmap card {card_id!r} — add it "
                "to the roadmap JSON first or fix the ID."
            )
            continue
        status = str(card.get("status", ""))
        if has_impl_files and status not in _ACTIVE_OR_DONE_STATUSES:
            errors.append(
                f"Card {card_id} is still {status!r} in the roadmap — "
                "move it to 'in_progress', 'testing', or 'done' before "
                "committing implementation changes."
            )
    return errors


def check_ci_range(
    items: dict[str, dict[str, Any]],
    *,
    commit_messages: list[str],
    changed_files: list[str],
    impl_commit_messages: list[str] | None = None,
    roadmap_rel: str = "docs/roadmap.json",
    prefixes: tuple[str, ...] | None = None,
    impl_matcher: Callable[[str], bool] = is_implementation_path,
) -> list[str]:
    """Validate a PR or push range's commits and roadmap synchronization."""
    errors: list[str] = []
    non_exempt_msgs = [
        m for m in commit_messages if not is_exempt_commit_message(m)
    ]
    if not non_exempt_msgs:
        return []

    effective_prefixes = prefixes or infer_board_prefixes(items) or None
    for msg in non_exempt_msgs:
        subject = next(
            (ln.strip() for ln in msg.splitlines() if ln.strip()), "<empty>"
        )
        ids = extract_card_ids(msg, prefixes=effective_prefixes)
        if not ids:
            errors.append(
                f"Commit missing roadmap card ID (or [no-roadmap]): {subject!r}"
            )
            continue
        errors.extend(
            f"Commit {subject!r} references unknown card {cid!r}"
            for cid in ids
            if cid not in items
        )

    status_check_msgs = (
        [m for m in impl_commit_messages if not is_exempt_commit_message(m)]
        if impl_commit_messages is not None
        else non_exempt_msgs
    )
    impl_referenced_ids: list[str] = []
    for msg in status_check_msgs:
        for cid in extract_card_ids(msg, prefixes=effective_prefixes):
            if cid in items and cid not in impl_referenced_ids:
                impl_referenced_ids.append(cid)

    norm_changed = [f.replace("\\", "/").lstrip("./") for f in changed_files]
    roadmap_norm = roadmap_rel.replace("\\", "/").lstrip("./")
    touches_impl = any(impl_matcher(f) for f in norm_changed)
    touches_roadmap = roadmap_norm in norm_changed

    if touches_impl:
        for cid in impl_referenced_ids:
            status = str(items[cid].get("status", ""))
            if status not in _ACTIVE_OR_DONE_STATUSES:
                errors.append(
                    f"Card {cid} is still {status!r} in {roadmap_norm} — "
                    "update its status to 'in_progress', 'testing', or 'done'."
                )
        if not touches_roadmap:
            errors.append(
                f"Implementation files changed without updating {roadmap_norm}"
                " — update the referenced card's status, assignee, checklist, "
                "or linked commit SHA (or tag trivial fixes with [no-roadmap])."
            )

    return errors


def _collect_git_range(
    repo_root: Path,
    rev_range: str,
    *,
    impl_matcher: Callable[[str], bool] = is_implementation_path,
) -> tuple[list[str], list[str], list[str]] | None:
    """Return ``(commit_messages, changed_files, impl_commit_messages)``."""
    parts = rev_range.split("..", 1)
    if len(parts) != 2:
        return None
    base, head = parts[0].strip(), parts[1].strip() or "HEAD"
    if not base or base == _ZERO_SHA:
        base = f"{head}~1"

    verify_base = _run_git(repo_root, "rev-parse", "--verify", base)
    if verify_base is None or verify_base.returncode != 0:
        return None

    spec = f"{base}..{head}"
    log_proc = _run_git(
        repo_root, "log", "--name-only", "--format=%x1e%B%x1f", spec
    )
    diff_proc = _run_git(repo_root, "diff", "--name-only", spec)
    if (
        log_proc is None
        or diff_proc is None
        or log_proc.returncode != 0
        or diff_proc.returncode != 0
    ):
        return None

    messages: list[str] = []
    impl_messages: list[str] = []
    for chunk in log_proc.stdout.split("\x1e"):
        if not chunk.strip():
            continue
        msg_part, _, files_part = chunk.partition("\x1f")
        msg = msg_part.strip()
        if not msg:
            continue
        messages.append(msg)
        commit_files = [
            ln.strip() for ln in files_part.splitlines() if ln.strip()
        ]
        if any(impl_matcher(f) for f in commit_files):
            impl_messages.append(msg)

    files = [ln.strip() for ln in diff_proc.stdout.splitlines() if ln.strip()]
    return messages, files, impl_messages


def run_hygiene_cli(
    argv: list[str] | None = None,
    *,
    default_roadmap_rel: str = "docs/roadmap.json",
    default_prefixes: tuple[str, ...] | None = None,
    impl_matcher: Callable[[str], bool] = is_implementation_path,
) -> int:
    """CLI entrypoint for ``kanban-board check`` and pre-commit/CI hooks."""
    parser = argparse.ArgumentParser(
        prog="kanban-board check",
        description=(
            "Verify git-backed Kanban roadmap integrity, contributor audit "
            "trails, commit messages, and PR/push alignment."
        ),
    )
    parser.add_argument(
        "--file",
        default=default_roadmap_rel,
        help="Path to the roadmap JSON file (default: %(default)s)",
    )
    parser.add_argument(
        "--prefixes",
        default=",".join(default_prefixes) if default_prefixes else "",
        help=(
            "Comma-separated allowed card ID prefixes (auto-detected from "
            "the board when omitted)"
        ),
    )
    parser.add_argument(
        "--commit-msg",
        type=Path,
        default=None,
        help="Path to git commit message file (commit-msg hook stage).",
    )
    parser.add_argument(
        "--ci-range",
        type=str,
        default=None,
        help="Git revision range <base>..<head> for PR/push CI checks.",
    )
    parser.add_argument(
        "--no-require-assignee",
        action="store_true",
        help="Do not require 'done' cards to specify a contributor assignee.",
    )
    args = parser.parse_args(argv)

    roadmap_path = Path(args.file)
    repo_root = detect_git_root(roadmap_path)
    try:
        roadmap_rel = roadmap_path.resolve().relative_to(repo_root).as_posix()
    except ValueError:
        roadmap_rel = str(args.file).replace("\\", "/")

    prefixes: tuple[str, ...] | None = (
        tuple(p.strip().upper() for p in args.prefixes.split(",") if p.strip())
        or None
    )

    items, errors = check_board_integrity(
        repo_root,
        roadmap_rel=roadmap_rel,
        require_assignee_on_done=not args.no_require_assignee,
        prefixes=prefixes,
    )

    if args.commit_msg is not None:
        if not args.commit_msg.is_file():
            errors.append(f"Commit message file not found: {args.commit_msg}")
        else:
            msg = args.commit_msg.read_text(encoding="utf-8", errors="ignore")
            staged_proc = _run_git(repo_root, "diff", "--cached", "--name-only")
            staged = (
                [
                    ln.strip()
                    for ln in staged_proc.stdout.splitlines()
                    if ln.strip()
                ]
                if staged_proc is not None and staged_proc.returncode == 0
                else []
            )
            errors.extend(
                check_commit_message(
                    msg,
                    items,
                    staged,
                    prefixes=prefixes,
                    impl_matcher=impl_matcher,
                )
            )

    if args.ci_range is not None:
        collected = _collect_git_range(
            repo_root, args.ci_range, impl_matcher=impl_matcher
        )
        if collected is not None:
            msgs, changed, impl_msgs = collected
            errors.extend(
                check_ci_range(
                    items,
                    commit_messages=msgs,
                    changed_files=changed,
                    impl_commit_messages=impl_msgs,
                    roadmap_rel=roadmap_rel,
                    prefixes=prefixes,
                    impl_matcher=impl_matcher,
                )
            )

    if errors:
        sys.stderr.write("Roadmap hygiene gate FAILED:\n")
        for err in errors:
            sys.stderr.write(f"  - {err}\n")
        return 1

    sys.stdout.write(
        f"Roadmap hygiene gate passed ({len(items)} cards verified).\n"
    )
    return 0
