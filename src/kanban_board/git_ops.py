"""Git repository discovery, remote URL redaction, and commit/author queries."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from kanban_board.common import run_git, sanitize_assignee

_GH_NOREPLY_RE = re.compile(
    r"^(?:\d+\+)?([A-Za-z0-9-]+)@users\.noreply\.github\.com$",
    re.IGNORECASE,
)


def normalize_remote_url(raw: str) -> str:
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


def is_git_repo(repo_root: Path) -> bool:
    """Return True when ``repo_root`` is inside a git work tree."""
    proc = run_git(repo_root, "rev-parse", "--is-inside-work-tree")
    return (
        proc is not None
        and proc.returncode == 0
        and proc.stdout.strip() == "true"
    )


def is_shallow_repo(repo_root: Path) -> bool:
    """Return True when ``repo_root`` is a shallow git clone."""
    proc = run_git(repo_root, "rev-parse", "--is-shallow-repository")
    return (
        proc is not None
        and proc.returncode == 0
        and proc.stdout.strip() == "true"
    )


def detect_git_root(start: Path | None = None) -> Path:
    """Return the enclosing git repository root, or ``start``/cwd if none."""
    base = (start or Path.cwd()).resolve()
    if base.is_file():
        base = base.parent
    proc = run_git(base, "rev-parse", "--show-toplevel", timeout=3.0)
    if proc is not None and proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return base


def detect_repo_url(root: Path | None = None) -> str:
    """Detect the GitHub/Git web URL from ``git remote get-url origin``."""
    cwd = (root or Path.cwd()).resolve()
    proc = run_git(cwd, "remote", "get-url", "origin", timeout=3.0)
    if proc is None or proc.returncode != 0:
        return ""
    return normalize_remote_url(proc.stdout)


def detect_git_contributor(root: Path | None = None) -> str:
    """Detect the active git/GitHub contributor handle for audit trails."""
    cwd = (root or Path.cwd()).resolve()
    for key in ("user.name", "user.email"):
        proc = run_git(cwd, "config", "--get", key, timeout=3.0)
        if proc is None or proc.returncode != 0:
            continue
        val = proc.stdout.strip()
        if not val:
            continue
        if key == "user.email":
            match = _GH_NOREPLY_RE.match(val)
            if match:
                return sanitize_assignee(match.group(1))
            continue
        return sanitize_assignee(val)
    return ""


def list_git_contributors(
    limit: int = 200, root: Path | None = None
) -> list[str]:
    """Return deduplicated contributor handles from git history & config."""
    seen: list[str] = []
    current = detect_git_contributor(root)
    if current:
        seen.append(current)
    cwd = (root or Path.cwd()).resolve()
    count = max(1, min(500, int(limit)))
    proc = run_git(cwd, "log", f"-n{count}", "--format=%an", timeout=4.0)
    if proc is None or proc.returncode != 0:
        return seen
    for line in proc.stdout.splitlines():
        handle = sanitize_assignee(line)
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
    cwd = (root or Path.cwd()).resolve()
    count = max(1, min(200, int(limit)))
    proc = run_git(
        cwd,
        "log",
        f"-n{count}",
        "--format=%h\t%H\t%ad\t%an\t%s",
        "--date=short",
        timeout=4.0,
    )
    if proc is None or proc.returncode != 0:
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
                "author": sanitize_assignee(author),
                "subject": subject.strip(),
            }
        )
    return commits
