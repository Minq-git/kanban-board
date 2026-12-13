"""HTML template and UI integration tests for kanban_board."""

from __future__ import annotations

import unittest

from kanban_board import BoardConfig, render_board_html


class TestUITemplate(unittest.TestCase):
    def test_rendered_html_config_avatar_footer_and_customize_modal(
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

        # XSS escaping on HTML title + clean project configuration.
        self.assertIn("Acme &lt;Widget&gt; Tracker", text)
        self.assertIn('"itemPrefix": "ACM"', text)
        self.assertIn("csrf-abc", text)
        self.assertIn('<main class="host-shell">', text)
        self.assertIn('<body class="">', text)

        # GitHub avatar lives in k-foot-right, separate from k-foot-left.
        self.assertIn('<div class="k-foot-left">', text)
        self.assertIn('<div class="k-foot-right">', text)
        self.assertIn("/avatar/", text)
        self.assertIn("k-assignee-badge", text)
        self.assertIn("k-avatar", text)

        # Customize Categories / Phases / Types modal present.
        self.assertIn('id="btn-customize"', text)
        self.assertIn('id="taxonomy-modal"', text)
        self.assertIn('id="tax-tabs"', text)
