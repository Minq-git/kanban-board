"""Static frontend anti-bloat, zero-build, and asset-registry sync gate.

Enforces HTML/CSS/JS size budgets, zero inline ``<style>`` / ``style=""`` /
``on*=`` / inline SVG favicons / executable inline ``<script>`` / large JSON
islands, zero ``.ts``/``.js`` twins, root ``tsconfig.json`` checkJs settings,
zero per-view duplicated theme CSS, safe DOM construction (no ``.innerHTML``),
and strict sync between ``assets.py``, ``static/``, and ``pyproject.toml``.
Zero third-party dependencies.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import re
import sys
import tomllib
from pathlib import Path

MAX_HTML_LINES = 350
MAX_CSS_LINES = 500
MAX_JS_LINES = 600
MAX_INLINE_JSON_LINES = 50

# Shrink-only ratchet caps for any larger modular frontend files.
FRONTEND_LINE_RATCHET: dict[str, int] = {
    "src/kanban_board/static/board/board-state.js": 700,
}

_STYLE_TAG_RE = re.compile(r"<style\b", re.IGNORECASE)
_INLINE_STYLE_ATTR_RE = re.compile(r"\bstyle\s*=\s*['\"]", re.IGNORECASE)
_INLINE_EVENT_ATTR_RE = re.compile(
    r"\bon[a-z]{2,20}\s*=\s*['\"]", re.IGNORECASE
)
_INLINE_SVG_FAVICON_RE = re.compile(r"data:image/svg\+xml", re.IGNORECASE)
_SCRIPT_BLOCK_RE = re.compile(
    r"<script\b([^>]*)>(.*?)</script>", re.IGNORECASE | re.DOTALL
)
_SCRIPT_SRC_RE = re.compile(r"\bsrc\s*=", re.IGNORECASE)
_SCRIPT_JSON_TYPE_RE = re.compile(
    r"\btype\s*=\s*['\"]application/json['\"]", re.IGNORECASE
)
_INNER_HTML_RE = re.compile(r"\.innerHTML\b")
_EMPTY_CATCH_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
_SHARED_THEME_DUP_RE = re.compile(
    r"(?:^|\n)\s*(?::root\s*\{|\[data-theme\s*=\s*['\"]light['\"]\]\s*\{)",
    re.MULTILINE,
)


def _line_budget(rel: str, default_cap: int) -> int:
    return FRONTEND_LINE_RATCHET.get(rel, default_cap)


def check_html_files(repo_root: Path) -> list[str]:
    """Check HTML files under ``src/`` for size caps and zero inline bloat."""
    errors: list[str] = []
    src_dir = repo_root / "src"
    if not src_dir.is_dir():
        return errors

    legacy_monolith = src_dir / "kanban_board" / "ui.html"
    if legacy_monolith.exists():
        errors.append(
            "Legacy monolithic src/kanban_board/ui.html must not exist"
        )

    for path in sorted(src_dir.rglob("*.html")):
        rel = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        cap = _line_budget(rel, MAX_HTML_LINES)
        if len(lines) > cap:
            errors.append(f"{rel}: {len(lines)} lines exceeds HTML cap {cap}")
        if _STYLE_TAG_RE.search(text):
            errors.append(f"{rel}: inline <style> tag is prohibited")
        if _INLINE_STYLE_ATTR_RE.search(text):
            errors.append(f"{rel}: static inline style='...' is prohibited")
        if _INLINE_EVENT_ATTR_RE.search(text):
            errors.append(f"{rel}: inline on*= event handler is prohibited")
        if _INLINE_SVG_FAVICON_RE.search(text):
            errors.append(
                f"{rel}: inline data:image/svg+xml favicon is prohibited; "
                "use /favicon.svg"
            )
        for match in _SCRIPT_BLOCK_RE.finditer(text):
            attrs, body = match.group(1), match.group(2)
            if _SCRIPT_SRC_RE.search(attrs):
                continue
            if _SCRIPT_JSON_TYPE_RE.search(attrs):
                json_lines = len(body.strip().splitlines())
                if json_lines > MAX_INLINE_JSON_LINES:
                    errors.append(
                        f"{rel}: inline JSON island is {json_lines} lines "
                        f"(limit {MAX_INLINE_JSON_LINES})"
                    )
                continue
            if body.strip():
                errors.append(
                    f"{rel}: inline executable <script> block is prohibited; "
                    "move JS to external module"
                )
    return errors


def check_css_files(repo_root: Path) -> list[str]:
    """Check CSS size caps and prevent per-view duplicated theme tokens."""
    errors: list[str] = []
    static_dir = repo_root / "src" / "kanban_board" / "static"
    if not static_dir.is_dir():
        return [f"Missing static directory: {static_dir}"]

    for path in sorted(static_dir.rglob("*.css")):
        rel = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        cap = _line_budget(rel, MAX_CSS_LINES)
        if len(lines) > cap:
            errors.append(f"{rel}: {len(lines)} lines exceeds CSS cap {cap}")
        is_shared = rel.endswith("/shared/shared.css")
        if not is_shared and _SHARED_THEME_DUP_RE.search(text):
            errors.append(
                f"{rel}: per-view duplicated :root/[data-theme='light'] "
                "tokens prohibited; keep tokens in shared/shared.css"
            )
    return errors


def check_js_and_ts_config(repo_root: Path) -> list[str]:
    """Check JS caps, safe DOM construction, zero .ts twins, and tsconfig."""
    errors: list[str] = []
    static_dir = repo_root / "src" / "kanban_board" / "static"
    if not static_dir.is_dir():
        return [f"Missing static directory: {static_dir}"]

    for ts_path in sorted(static_dir.rglob("*.ts")):
        if not ts_path.name.endswith(".d.ts"):
            rel = ts_path.relative_to(repo_root).as_posix()
            errors.append(
                f"{rel}: non-declaration .ts file prohibited (use single .js "
                "source + checkJs, no .ts/.js twins)"
            )

    for js_path in sorted(static_dir.rglob("*.js")):
        rel = js_path.relative_to(repo_root).as_posix()
        text = js_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        cap = _line_budget(rel, MAX_JS_LINES)
        if len(lines) > cap:
            errors.append(f"{rel}: {len(lines)} lines exceeds JS cap {cap}")
        if _INLINE_EVENT_ATTR_RE.search(text):
            errors.append(f"{rel}: inline on*= attribute string is prohibited")
        if _INNER_HTML_RE.search(text):
            errors.append(
                f"{rel}: .innerHTML is prohibited; use safe DOM construction"
            )
        if _EMPTY_CATCH_RE.search(text):
            errors.append(
                f"{rel}: silently swallowed empty catch {{}} is prohibited"
            )

    # Also check Python package modules for inline data:image/svg+xml favicons.
    pkg_dir = repo_root / "src" / "kanban_board"
    for py_path in sorted(pkg_dir.glob("*.py")):
        rel = py_path.relative_to(repo_root).as_posix()
        if _INLINE_SVG_FAVICON_RE.search(py_path.read_text(encoding="utf-8")):
            errors.append(
                f"{rel}: inline data:image/svg+xml favicon is prohibited; "
                "serve /favicon.svg from static/shared/favicon.svg"
            )

    tsconfig_path = repo_root / "tsconfig.json"
    if not tsconfig_path.is_file():
        errors.append("Missing root tsconfig.json for TypeScript checkJs")
    else:
        try:
            cfg = json.loads(tsconfig_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid tsconfig.json: {exc}")
        else:
            opts = cfg.get("compilerOptions", {})
            errors.extend(
                f"tsconfig.json compilerOptions.{flag} must be true"
                for flag in ("allowJs", "checkJs", "noEmit")
                if opts.get(flag) is not True
            )
    return errors


def _extract_registered_routes(assets_path: Path) -> dict[str, str] | None:
    """Extract ``STATIC_ASSET_ROUTES`` route -> relpath map via AST."""
    tree = ast.parse(
        assets_path.read_text(encoding="utf-8"), filename=str(assets_path)
    )
    for node in tree.body:
        target_name = None
        value_node = None
        if isinstance(node, ast.AnnAssign) and isinstance(
            node.target, ast.Name
        ):
            target_name = node.target.id
            value_node = node.value
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            target_name = node.targets[0].id
            value_node = node.value
        if target_name != "STATIC_ASSET_ROUTES" or not isinstance(
            value_node, ast.Dict
        ):
            continue
        routes: dict[str, str] = {}
        for k_node, v_node in zip(
            value_node.keys, value_node.values, strict=True
        ):
            if (
                isinstance(k_node, ast.Constant)
                and isinstance(k_node.value, str)
                and isinstance(v_node, ast.Tuple)
                and len(v_node.elts) == 2
                and isinstance(v_node.elts[0], ast.Constant)
                and isinstance(v_node.elts[0].value, str)
            ):
                routes[k_node.value] = v_node.elts[0].value
        return routes
    return None


def check_asset_registry_and_packaging_sync(repo_root: Path) -> list[str]:
    """Verify ``assets.py``, ``static/``, and ``pyproject.toml`` stay synced."""
    errors: list[str] = []
    assets_path = repo_root / "src" / "kanban_board" / "assets.py"
    static_dir = repo_root / "src" / "kanban_board" / "static"
    pyproject_path = repo_root / "pyproject.toml"

    if not assets_path.is_file():
        return ["Missing src/kanban_board/assets.py"]
    if not static_dir.is_dir():
        return ["Missing src/kanban_board/static/"]
    if not pyproject_path.is_file():
        return ["Missing pyproject.toml"]

    routes = _extract_registered_routes(assets_path)
    if not routes:
        return ["Could not parse STATIC_ASSET_ROUTES in assets.py"]

    registered_rels = set(routes.values())
    for route, rel in sorted(routes.items()):
        target = static_dir / rel
        if not target.is_file():
            errors.append(
                f"assets.py route '{route}' points to missing file static/{rel}"
            )

    disk_browser_assets: set[str] = set()
    disk_packaged_assets: set[str] = set()
    for path in sorted(static_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(static_dir).as_posix()
        if rel.endswith(".d.ts"):
            continue
        disk_packaged_assets.add(f"static/{rel}")
        if path.suffix.lower() == ".html":
            continue
        disk_browser_assets.add(rel)

    unregistered = sorted(disk_browser_assets - registered_rels)
    errors.extend(
        f"Unregistered static asset static/{rel}; add to "
        "STATIC_ASSET_ROUTES in assets.py"
        for rel in unregistered
    )

    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    pkg_patterns: list[str] = (
        pyproject.get("tool", {})
        .get("setuptools", {})
        .get("package-data", {})
        .get("kanban_board", [])
    )
    errors.extend(
        f"Static asset '{rel_pkg}' is not matched by "
        "[tool.setuptools.package-data] in pyproject.toml"
        for rel_pkg in sorted(disk_packaged_assets)
        if not any(fnmatch.fnmatch(rel_pkg, pat) for pat in pkg_patterns)
    )
    return errors


def run_frontend_checks(repo_root: Path) -> list[str]:
    """Run all frontend anti-bloat and registry-sync checks."""
    errors: list[str] = []
    errors.extend(check_html_files(repo_root))
    errors.extend(check_css_files(repo_root))
    errors.extend(check_js_and_ts_config(repo_root))
    errors.extend(check_asset_registry_and_packaging_sync(repo_root))
    return errors


def main() -> int:
    """CLI entrypoint for pre-commit and GitHub Actions CI."""
    repo_root = Path(__file__).resolve().parents[1]
    errors = run_frontend_checks(repo_root)
    if errors:
        sys.stderr.write("Frontend gate FAILED:\n")
        for err in errors:
            sys.stderr.write(f"  - {err}\n")
        return 1
    sys.stdout.write(
        "Frontend gate passed (HTML/CSS/JS caps, zero inline bloat, "
        "checkJs config, and asset-registry/packaging sync verified).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
