"""Static Python readability and control-flow anti-bloat gate.

Enforces file line budgets (with shrink-only ratchets), function length and
nesting depth limits, module-scope class hoisting, explicit exception handling,
and behavior-named tests. Zero third-party dependencies.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

MAX_FILE_LINES = 600
MAX_FUNCTION_LINES = 150
MAX_NESTING_DEPTH = 5

# Shrink-only ratchet caps for legacy modules larger than MAX_FILE_LINES.
FILE_LINE_RATCHET: dict[str, int] = {
    "src/kanban_board/http.py": 800,
    "src/kanban_board/store.py": 850,
}

_BLOCK_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
)

_TICKET_ID_TEST_RE = re.compile(
    r"(?:^|_)(?:bug|gem|task|issue|ticket|jira|pr)[-_]?\d+(?:_|$)",
    re.IGNORECASE,
)

_IGNORED_PARTS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "env",
        "build",
        "dist",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        "node_modules",
    }
)


def _iter_python_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for sub in ("src", "scripts", "tests"):
        base = repo_root / sub
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if any(part in _IGNORED_PARTS for part in path.parts):
                continue
            files.append(path)
    return files


def _max_nesting_depth(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(
            child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            continue
        inc = 1 if isinstance(child, _BLOCK_NODES) else 0
        best = max(best, _max_nesting_depth(child, depth + inc))
    return best


def _is_silent_except_body(body: list[ast.stmt]) -> bool:
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is Ellipsis
    )


def check_python_file(
    path: Path,
    repo_root: Path,
    *,
    max_file_lines: int = MAX_FILE_LINES,
    ratchet_caps: dict[str, int] | None = None,
    max_function_lines: int = MAX_FUNCTION_LINES,
    max_nesting_depth: int = MAX_NESTING_DEPTH,
) -> list[str]:
    """Audit a single Python source file against readability budgets."""
    rel = path.relative_to(repo_root).as_posix()
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    errors: list[str] = []

    caps = FILE_LINE_RATCHET if ratchet_caps is None else ratchet_caps
    budget = caps.get(rel, max_file_lines)
    if len(lines) > budget:
        errors.append(
            f"{rel}: {len(lines)} lines exceeds budget of {budget} lines"
        )

    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        return [f"{rel}: syntax error ({exc})"]

    is_test_file = rel.startswith("tests/")
    if is_test_file and _TICKET_ID_TEST_RE.search(path.stem):
        errors.append(
            f"{rel}: test filename must describe domain/behavior, not a "
            "ticket/bug ID"
        )

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            if span > max_function_lines:
                errors.append(
                    f"{rel}:{node.lineno}: function '{node.name}' is {span} "
                    f"lines (limit {max_function_lines})"
                )
            depth = _max_nesting_depth(node, 0)
            if depth > max_nesting_depth:
                errors.append(
                    f"{rel}:{node.lineno}: function '{node.name}' reaches "
                    f"nesting depth {depth} (limit {max_nesting_depth})"
                )
            errors.extend(
                f"{rel}:{child.lineno}: nested class '{child.name}' "
                f"inside '{node.name}' must be hoisted to module scope"
                for child in ast.walk(node)
                if child is not node and isinstance(child, ast.ClassDef)
            )
            if is_test_file and _TICKET_ID_TEST_RE.search(node.name):
                errors.append(
                    f"{rel}:{node.lineno}: test '{node.name}' must be named "
                    "by domain/behavior, not a ticket/bug ID"
                )
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None:
                errors.append(
                    f"{rel}:{node.lineno}: bare 'except:' is prohibited"
                )
            elif _is_silent_except_body(node.body):
                errors.append(
                    f"{rel}:{node.lineno}: silently swallowed exception "
                    "('except ...: pass') is prohibited"
                )

    return errors


def run_readability_checks(
    repo_root: Path,
    *,
    max_file_lines: int = MAX_FILE_LINES,
    ratchet_caps: dict[str, int] | None = None,
) -> list[str]:
    """Run readability checks across all ``src/``, ``scripts/``, and tests."""
    errors: list[str] = []
    for path in _iter_python_files(repo_root):
        errors.extend(
            check_python_file(
                path,
                repo_root,
                max_file_lines=max_file_lines,
                ratchet_caps=ratchet_caps,
            )
        )
    return errors


def main() -> int:
    """CLI entrypoint for pre-commit and GitHub Actions CI."""
    repo_root = Path(__file__).resolve().parents[1]
    errors = run_readability_checks(repo_root)
    if errors:
        sys.stderr.write("Readability gate FAILED:\n")
        for err in errors:
            sys.stderr.write(f"  - {err}\n")
        return 1
    sys.stdout.write(
        "Readability gate passed (file/function/nesting budgets, "
        "module-scope classes, exception hygiene, and test naming verified).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
