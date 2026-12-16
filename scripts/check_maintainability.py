"""Static Python maintainability and single-source architecture gate.

Enforces single-source low-level helpers (atomic writes, timestamps, git
runners), Windows-safe ``O_BINARY`` flags on binary ``os.open`` calls, and
strict separation between HTTP routing and the allowlisted static-asset
registry. Zero third-party dependencies.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

_CANONICAL_COMMON = "src/kanban_board/common.py"
_HTTP_MODULE = "src/kanban_board/http.py"
_ASSETS_MODULE = "src/kanban_board/assets.py"

_GIT_RUN_RE = re.compile(r'shutil\.which\(\s*["\']git["\']\s*\)')
_UTC_NOW_RE = re.compile(r"datetime\.now\(\s*(?:timezone\.)?UTC\s*\)")
_TMP_SUFFIX_RE = re.compile(r'\.with_suffix\(\s*["\'][^"\']*\.tmp["\']\s*\)')
_OS_OPEN_WRITE_RE = re.compile(r"\bos\.open\s*\(")
_OS_WRITE_FLAG_RE = re.compile(r"\bO_(?:WRONLY|RDWR|CREAT)\b")
_OS_BINARY_GUARD_RE = re.compile(r'getattr\(\s*os\s*,\s*["\']O_BINARY["\']')


def _iter_package_files(repo_root: Path) -> list[Path]:
    pkg_dir = repo_root / "src" / "kanban_board"
    if not pkg_dir.is_dir():
        return []
    return sorted(pkg_dir.rglob("*.py"))


def check_single_source_helpers(repo_root: Path) -> list[str]:
    """Verify low-level helpers live in ``common.py`` without duplication."""
    errors: list[str] = []
    private_defs: dict[str, list[str]] = {}

    for path in _iter_package_files(repo_root):
        rel = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=rel)

        for node in tree.body:
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name.startswith("_")
                and not node.name.startswith("__")
            ):
                private_defs.setdefault(node.name, []).append(rel)

        if rel != _CANONICAL_COMMON:
            if _GIT_RUN_RE.search(text):
                errors.append(
                    f"{rel}: direct shutil.which('git') prohibited; use "
                    "kanban_board.common.run_git"
                )
            if _UTC_NOW_RE.search(text):
                errors.append(
                    f"{rel}: direct datetime.now(UTC) prohibited; use "
                    "kanban_board.common.utc_now_iso"
                )
            if _TMP_SUFFIX_RE.search(text):
                errors.append(
                    f"{rel}: custom .tmp atomic write prohibited; use "
                    "kanban_board.common.atomic_write_text / atomic_write_bytes"
                )

    for helper_name, modules in sorted(private_defs.items()):
        if len(modules) > 1:
            joined = ", ".join(modules)
            errors.append(
                f"Duplicated private helper '{helper_name}' across modules: "
                f"{joined}"
            )
    return errors


def check_windows_binary_open_flags(repo_root: Path) -> list[str]:
    """Ensure every write-mode ``os.open`` includes Windows ``O_BINARY``."""
    errors: list[str] = []
    for sub in ("src", "scripts"):
        base = repo_root / sub
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(repo_root).as_posix()
            if rel == "scripts/check_maintainability.py":
                continue
            text = path.read_text(encoding="utf-8")
            if (
                _OS_OPEN_WRITE_RE.search(text)
                and _OS_WRITE_FLAG_RE.search(text)
                and not _OS_BINARY_GUARD_RE.search(text)
            ):
                errors.append(
                    f"{rel}: os.open write call must include "
                    'getattr(os, "O_BINARY", 0) for Windows safety'
                )
    return errors


def check_http_asset_registry_separation(repo_root: Path) -> list[str]:
    """Verify HTTP routing delegates static assets to ``assets.py``."""
    errors: list[str] = []
    http_path = repo_root / _HTTP_MODULE
    assets_path = repo_root / _ASSETS_MODULE
    if not http_path.is_file():
        return [f"Missing module: {_HTTP_MODULE}"]
    if not assets_path.is_file():
        return [f"Missing static-asset registry module: {_ASSETS_MODULE}"]

    http_text = http_path.read_text(encoding="utf-8")
    if "ui.html" in http_text:
        errors.append(
            f"{_HTTP_MODULE}: legacy monolithic 'ui.html' reference prohibited"
        )
    if "kanban_board.assets" not in http_text:
        errors.append(
            f"{_HTTP_MODULE}: must delegate template and static assets to "
            "kanban_board.assets"
        )

    assets_text = assets_path.read_text(encoding="utf-8")
    if "STATIC_ASSET_ROUTES" not in assets_text:
        errors.append(
            f"{_ASSETS_MODULE}: must define explicit STATIC_ASSET_ROUTES map"
        )
    if ".relative_to(" not in assets_text:
        errors.append(
            f"{_ASSETS_MODULE}: must enforce Path.relative_to traversal guard"
        )
    return errors


def run_maintainability_checks(repo_root: Path) -> list[str]:
    """Run all Python maintainability and architecture checks."""
    errors: list[str] = []
    errors.extend(check_single_source_helpers(repo_root))
    errors.extend(check_windows_binary_open_flags(repo_root))
    errors.extend(check_http_asset_registry_separation(repo_root))
    return errors


def main() -> int:
    """CLI entrypoint for pre-commit and GitHub Actions CI."""
    repo_root = Path(__file__).resolve().parents[1]
    errors = run_maintainability_checks(repo_root)
    if errors:
        sys.stderr.write("Maintainability gate FAILED:\n")
        for err in errors:
            sys.stderr.write(f"  - {err}\n")
        return 1
    sys.stdout.write(
        "Maintainability gate passed (single-source helpers, Windows O_BINARY "
        "writes, and HTTP/asset-registry separation verified).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
