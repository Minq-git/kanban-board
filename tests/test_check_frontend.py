"""Unit tests for scripts/check_frontend.py anti-bloat and sync gate."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.check_frontend import (
    check_asset_registry_and_packaging_sync,
    check_css_files,
    check_html_files,
    check_js_and_ts_config,
    run_frontend_checks,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


class TestCheckFrontend(unittest.TestCase):
    def test_repository_passes_frontend_gate(self) -> None:
        self.assertEqual(run_frontend_checks(_REPO_ROOT), [])

    def test_flags_inline_html_bloat_and_large_json_islands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            html_file = (
                root
                / "src"
                / "kanban_board"
                / "static"
                / "board"
                / "index.html"
            )
            html_file.parent.mkdir(parents=True)
            big_json = "\n".join(f'  "k{i}": {i},' for i in range(55))
            html_file.write_text(
                "<!doctype html><html><head>"
                '<link rel="icon" href="data:image/svg+xml,%3Csvg/%3E">'
                "<style>body{margin:0}</style></head><body>"
                '<div style="color:red" onclick="boom()">Hi</div>'
                "<script>window.x = 1;</script>"
                f'<script type="application/json">{{\n{big_json}\n}}</script>'
                "</body></html>",
                encoding="utf-8",
            )
            errors = check_html_files(root)
            joined = "\n".join(errors)
            self.assertIn("<style>", joined)
            self.assertIn("static inline style=", joined)
            self.assertIn("inline on*=", joined)
            self.assertIn("data:image/svg+xml", joined)
            self.assertIn("inline executable <script>", joined)
            self.assertIn("inline JSON island", joined)

    def test_flags_duplicated_view_theme_css_ts_twins_and_inner_html(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            static = root / "src" / "kanban_board" / "static"
            (static / "shared").mkdir(parents=True)
            (static / "board").mkdir(parents=True)
            (static / "shared" / "shared.css").write_text(
                ":root { --bg: #000; }\n", encoding="utf-8"
            )
            (static / "board" / "board.css").write_text(
                ":root { --bg: #111; }\n", encoding="utf-8"
            )
            (static / "board" / "board.ts").write_text(
                "export const x: number = 1;\n", encoding="utf-8"
            )
            (static / "board" / "board.js").write_text(
                "function render(el) {\n"
                "  el.innerHTML = '<b onclick=\"x()\"></b>';\n"
                "}\n"
                "try { render(); } catch {}\n",
                encoding="utf-8",
            )
            (root / "tsconfig.json").write_text(
                json.dumps({"compilerOptions": {"allowJs": False}}),
                encoding="utf-8",
            )

            css_errs = "\n".join(check_css_files(root))
            self.assertIn("per-view duplicated :root", css_errs)

            js_errs = "\n".join(check_js_and_ts_config(root))
            self.assertIn("non-declaration .ts file prohibited", js_errs)
            self.assertIn(".innerHTML is prohibited", js_errs)
            self.assertIn("inline on*=", js_errs)
            self.assertIn("empty catch", js_errs)
            self.assertIn("compilerOptions.allowJs", js_errs)
            self.assertIn("compilerOptions.checkJs", js_errs)
            self.assertIn("compilerOptions.noEmit", js_errs)

    def test_flags_registry_and_packaging_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "src" / "kanban_board"
            (pkg / "static" / "shared").mkdir(parents=True)
            (pkg / "static" / "shared" / "shared.css").write_text(
                "body {}\n", encoding="utf-8"
            )
            (pkg / "static" / "shared" / "orphan.js").write_text(
                "export const ok = true;\n", encoding="utf-8"
            )
            (pkg / "assets.py").write_text(
                "STATIC_ASSET_ROUTES = {\n"
                '    "/static/shared/shared.css": (\n'
                '        "shared/shared.css",\n'
                '        "text/css",\n'
                "    ),\n"
                '    "/static/shared/missing.js": (\n'
                '        "shared/missing.js",\n'
                '        "text/javascript",\n'
                "    ),\n"
                "}\n",
                encoding="utf-8",
            )
            (root / "pyproject.toml").write_text(
                '[tool.setuptools.package-data]\nkanban_board = ["py.typed"]\n',
                encoding="utf-8",
            )

            errors = check_asset_registry_and_packaging_sync(root)
            joined = "\n".join(errors)
            self.assertIn("missing file static/shared/missing.js", joined)
            self.assertIn(
                "Unregistered static asset static/shared/orphan.js", joined
            )
            self.assertIn(
                "not matched by [tool.setuptools.package-data]", joined
            )
