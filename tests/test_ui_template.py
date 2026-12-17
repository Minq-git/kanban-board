"""HTML template and modular frontend UI integration tests for kanban_board."""

from __future__ import annotations

import unittest

from kanban_board import BoardConfig, render_board_html
from kanban_board.assets import resolve_static_asset


class TestUITemplate(unittest.TestCase):
    def test_rendered_html_config_external_assets_and_customize_modal(
        self,
    ) -> None:
        cfg = BoardConfig(
            project="Acme <Widget> Tracker",
            item_prefix="ACM",
            bug_prefix="BUG",
            data_label="docs/roadmap.json",
            api_prefix="/api/roadmap",
            page_path="/roadmap",
        )
        html_bytes = render_board_html(
            cfg,
            shell_start='<main class="host-shell">',
            shell_end="</main>",
            csrf_token="csrf-abc",  # noqa: S106
            csrf_header="X-CSRF-Test",
        )
        text = html_bytes.decode("utf-8")

        # XSS escaping on HTML title + clean JSON config block.
        self.assertIn("Acme &lt;Widget&gt; Tracker", text)
        self.assertIn('"itemPrefix": "ACM"', text)
        self.assertIn("csrf-abc", text)
        self.assertIn('<main class="host-shell">', text)
        self.assertIn('<body class="">', text)

        # Shared favicon and external CSS/JS assets (zero inline bloat).
        self.assertIn('href="/favicon.svg"', text)
        self.assertIn('href="/api/roadmap/assets/shared/shared.css"', text)
        self.assertIn('href="/api/roadmap/assets/board/board.css"', text)
        self.assertIn('src="/api/roadmap/assets/board/board.js"', text)
        self.assertNotIn("<style>", text)
        self.assertNotIn("data:image/svg+xml", text)
        self.assertNotIn("onclick=", text)

        # Shared shell controls (theme toggle & print).
        self.assertIn("data-kb-theme-toggle", text)
        self.assertIn("data-kb-print", text)

        # Customize Categories / Phases / Types modal present.
        self.assertIn('id="btn-customize"', text)
        self.assertIn('id="taxonomy-modal"', text)
        self.assertIn('id="tax-tabs"', text)

    def test_board_render_module_exposes_avatar_footer_layout(self) -> None:
        asset = resolve_static_asset(
            "/api/roadmap/assets/board/board-render.js"
        )
        self.assertIsNotNone(asset)
        assert asset is not None
        js_text = asset[1].decode("utf-8")
        self.assertIn("k-foot-left", js_text)
        self.assertIn("k-foot-right", js_text)
        self.assertIn("/avatar/", js_text)
        self.assertIn("k-assignee-badge", js_text)
        self.assertIn("k-avatar", js_text)
        self.assertNotIn(".innerHTML", js_text)
