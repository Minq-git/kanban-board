"""Canonical low-level helpers shared across ``kanban_board`` modules.

Consolidates atomic cross-platform file writes, UTC timestamps, path
normalization, git subprocess invocation, and field sanitization into a
single zero-dependency source of truth.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TYPE_ID_CLEAN_RE = re.compile(r"[^a-z0-9_]+")
_OS_BINARY_FLAG = getattr(os, "O_BINARY", 0)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with second precision."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write ``data`` to ``path`` using a unique temp file.

    Uses ``os.open`` with ``O_BINARY`` on Windows to prevent newline
    translation corruption, flushes with ``os.fsync``, and atomically replaces
    the target path via ``os.replace``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _OS_BINARY_FLAG
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError as cleanup_exc:
            logger.debug(
                "Failed to remove temp file %s: %s", tmp_path, cleanup_exc
            )
        raise


def atomic_write_text(
    path: Path, text: str, *, encoding: str = "utf-8"
) -> None:
    """Atomically write LF-normalized UTF-8 text to ``path``."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    atomic_write_bytes(path, normalized.encode(encoding))


def dump_json_text(payload: Any) -> str:
    """Serialize ``payload`` to formatted, LF-terminated JSON text."""
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def normalize_rel_path(rel_path: str) -> str:
    """Normalize a relative file path to forward slashes without leading ./."""
    return rel_path.replace("\\", "/").lstrip("./")


def relative_display_path(target: Path, root: Path) -> str:
    """Return ``target`` relative to ``root`` in POSIX form, or raw fallback."""
    try:
        return target.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return normalize_rel_path(str(target))


def run_git(
    repo_root: Path, *args: str, timeout: float = 4.0
) -> subprocess.CompletedProcess[str] | None:
    """Run ``git`` with fixed arguments inside ``repo_root`` (or None)."""
    git_exe = shutil.which("git")
    if git_exe is None:
        return None
    try:
        return subprocess.run(  # noqa: S603
            [git_exe, *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("git %s failed in %s: %s", " ".join(args), repo_root, exc)
        return None


def sanitize_hex_color(raw: Any, fallback: str = "#38bdf8") -> str:
    """Validate a 6-digit hex color string (``#rrggbb``) or use fallback."""
    cleaned = str(raw or "").strip()
    if _HEX_COLOR_RE.match(cleaned):
        return cleaned.lower()
    fb = str(fallback or "").strip()
    return fb.lower() if _HEX_COLOR_RE.match(fb) else "#38bdf8"


def sanitize_assignee(raw: Any) -> str:
    """Normalize a GitHub/git contributor handle (strips leading ``@``)."""
    cleaned = str(raw or "").strip().lstrip("@").strip()
    return cleaned[:64]


def slugify_type_id(raw: Any) -> str:
    """Normalize a card type identifier slug (lowercase ``[a-z0-9_]``)."""
    cleaned = _TYPE_ID_CLEAN_RE.sub("_", str(raw or "").strip().lower())
    return cleaned.strip("_")[:24]
