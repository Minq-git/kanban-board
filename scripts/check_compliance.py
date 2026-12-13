"""Static security, zero-tracker, and secret compliance gate."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

_PROHIBITED_PACKAGES: frozenset[str] = frozenset(
    {
        "amplitude",
        "analytics-python",
        "appsflyer",
        "datadog",
        "ddtrace",
        "facebook-business",
        "firebase-admin",
        "google-analytics",
        "hotjar",
        "mixpanel",
        "posthog",
        "segment",
        "sentry-sdk",
    }
)

_EXTERNAL_SCRIPT_RE = re.compile(
    r"<script\b[^>]*\bsrc\s*=\s*['\"]https?://",
    re.IGNORECASE,
)

_TRACKER_DOMAIN_RE = re.compile(
    r"(?:googletagmanager\.com|google-analytics\.com|connect\.facebook\.net|"
    r"cdn\.segment\.com|cdn\.mxpnl\.com|static\.hotjar\.com|"
    r"cdn\.amplitude\.com|browser\.sentry-cdn\.com)",
    re.IGNORECASE,
)

_FORBIDDEN_TRACKED_EXACT: frozenset[str] = frozenset(
    {
        ".env",
        ".env.local",
        ".env.prod",
        ".env.production",
    }
)
_FORBIDDEN_TRACKED_SUFFIXES: tuple[str, ...] = (
    ".db",
    ".sqlite",
    ".sqlite3",
    ".bak",
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b")),
    (
        "OpenAI API key",
        re.compile(r"\bsk-(?:proj-)?[0-9A-Za-z\-_]{24,}\b"),
    ),
    (
        "GitHub personal access token",
        re.compile(
            r"\b(?:ghp_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,})\b"
        ),
    ),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{12,}\b")),
    (
        "PEM private key header",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    ),
)
_GCP_SA_TYPE_RE = re.compile(r'"type"\s*:\s*"service_account"')
_GCP_SA_KEY_RE = re.compile(r'"private_key"\s*:\s*"-----BEGIN')


def check_zero_runtime_deps_and_trackers(repo_root: Path) -> list[str]:
    """Verify zero runtime deps, zero trackers, and zero CDN scripts."""
    errors: list[str] = []
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        return ["Missing pyproject.toml"]

    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    project = data.get("project", {})
    runtime_deps = project.get("dependencies", [])
    if runtime_deps:
        errors.append(
            "kanban-board must keep zero runtime dependencies in "
            f"pyproject.toml; found: {runtime_deps!r}"
        )

    all_specs: list[str] = list(runtime_deps)
    for group_deps in project.get("optional-dependencies", {}).values():
        all_specs.extend(group_deps)
    for spec in all_specs:
        pkg = re.split(r"[<>=!~;\[\s]", str(spec).strip(), maxsplit=1)[0]
        if pkg.lower().replace("_", "-") in _PROHIBITED_PACKAGES:
            errors.append(f"Prohibited analytics/tracking dependency: {spec!r}")

    src_dir = repo_root / "src"
    if src_dir.is_dir():
        for path in sorted(src_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {
                ".html",
                ".js",
            }:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            rel = path.relative_to(repo_root).as_posix()
            if _EXTERNAL_SCRIPT_RE.search(text):
                errors.append(
                    f"External <script src='http(s)://...'> prohibited in {rel}"
                )
            if _TRACKER_DOMAIN_RE.search(text):
                errors.append(f"Tracker/analytics domain reference in {rel}")
    return errors


def check_http_security_invariants(repo_root: Path) -> list[str]:
    """Verify HTTP hardening primitives and loopback default remain intact."""
    errors: list[str] = []
    http_path = repo_root / "src" / "kanban_board" / "http.py"
    if not http_path.is_file():
        return [f"Missing module: {http_path}"]

    text = http_path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(http_path))
    required_symbols = {
        "is_valid_host_header",
        "is_same_origin_request",
        "verify_request_token",
        "serve_board",
    }
    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    missing = sorted(required_symbols - defined)
    if missing:
        errors.append(
            f"http.py is missing security function(s): {', '.join(missing)}"
        )

    errors.extend(
        f"Unsafe construct {forbidden!r} prohibited in http.py"
        for forbidden in ("shell=True", "eval(", "exec(")
        if forbidden in text
    )

    errors.extend(
        f"Missing security header marker {marker!r}"
        for marker in (
            "X-Content-Type-Options",
            "X-Frame-Options",
            "Referrer-Policy",
            "Content-Security-Policy",
            "img-src 'self' data: blob:",
            "frame-ancestors 'none'",
        )
        if marker not in text
    )

    return errors


def _git_tracked_files(repo_root: Path) -> list[str] | None:
    """Return tracked git paths relative to ``repo_root``, or None."""
    git_exe = shutil.which("git")
    if not git_exe:
        return None
    try:
        proc = subprocess.run(  # noqa: S603
            [git_exe, "ls-files"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _iter_repo_files(repo_root: Path) -> list[str]:
    tracked = _git_tracked_files(repo_root)
    if tracked is not None:
        return tracked
    out: list[str] = []
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root).as_posix()
        if rel.startswith(
            (".git/", ".venv/", ".ruff_cache/", ".pytest_cache/")
        ):
            continue
        out.append(rel)
    return out


def check_tracked_sensitive_files_and_secrets(repo_root: Path) -> list[str]:
    """Fail if dotenv/DB artifacts or secret keys are tracked in the repo."""
    errors: list[str] = []
    for rel in _iter_repo_files(repo_root):
        lower = rel.lower()
        name = Path(rel).name.lower()
        if name in _FORBIDDEN_TRACKED_EXACT or lower.endswith(
            _FORBIDDEN_TRACKED_SUFFIXES
        ):
            errors.append(f"Sensitive local artifact tracked in git: {rel}")
            continue
        if rel.startswith("tests/") or rel == "scripts/check_compliance.py":
            continue
        full = repo_root / rel
        if not full.is_file() or full.stat().st_size > 2_000_000:
            continue
        text = full.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "compliance: allow-secret" in line:
                continue
            for label, pat in _SECRET_PATTERNS:
                if pat.search(line):
                    errors.append(
                        f"Potential {label} detected in {rel}:{lineno}"
                    )
        if _GCP_SA_TYPE_RE.search(text) and _GCP_SA_KEY_RE.search(text):
            errors.append(
                f"Potential Google Cloud service account credential in {rel}"
            )
    return errors


def check_governance_docs(repo_root: Path) -> list[str]:
    """Verify SECURITY.md, LICENSE, README.md, and .gitleaks.toml exist."""
    errors: list[str] = []
    for rel in ("SECURITY.md", "LICENSE", "README.md", ".gitleaks.toml"):
        p = repo_root / rel
        if not p.is_file() or p.stat().st_size == 0:
            errors.append(f"Missing or empty governance/security file: {rel}")
    return errors


def run_all_checks(repo_root: Path) -> list[str]:
    """Run all static security, hygiene, and governance checks."""
    errors: list[str] = []
    errors.extend(check_zero_runtime_deps_and_trackers(repo_root))
    errors.extend(check_http_security_invariants(repo_root))
    errors.extend(check_tracked_sensitive_files_and_secrets(repo_root))
    errors.extend(check_governance_docs(repo_root))
    return errors


def main() -> int:
    """CLI entrypoint for pre-commit and GitHub Actions CI."""
    repo_root = Path(__file__).resolve().parents[1]
    errors = run_all_checks(repo_root)
    if errors:
        sys.stderr.write("Compliance gate FAILED:\n")
        for err in errors:
            sys.stderr.write(f"  - {err}\n")
        return 1
    sys.stdout.write(
        "Compliance gate passed (zero runtime deps, HTTP/CSP invariants, "
        "secret hygiene, and security docs verified).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
