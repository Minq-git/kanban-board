"""Static-asset registry, allowlist, and traversal protection tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from kanban_board import BoardConfig, KanbanRouter, RoadmapStore
from kanban_board.assets import (
    registered_static_relpaths,
    resolve_static_asset,
    STATIC_ASSET_ROUTES,
)


class TestStaticAssets(unittest.TestCase):
    def test_all_registered_assets_resolve_with_valid_content_types(
        self,
    ) -> None:
        self.assertIn("/favicon.svg", STATIC_ASSET_ROUTES)
        self.assertIn("/static/shared/shared.css", STATIC_ASSET_ROUTES)
        self.assertIn("/static/shared/shared.js", STATIC_ASSET_ROUTES)
        self.assertIn("/static/board/board.css", STATIC_ASSET_ROUTES)
        self.assertIn("/static/board/board.js", STATIC_ASSET_ROUTES)
        self.assertIn("/static/board/board-data.json", STATIC_ASSET_ROUTES)

        for route, (_, expected_ct) in STATIC_ASSET_ROUTES.items():
            resolved = resolve_static_asset(route)
            self.assertIsNotNone(resolved, f"Failed to resolve {route}")
            assert resolved is not None
            ctype, body = resolved
            self.assertEqual(ctype, expected_ct)
            self.assertGreater(len(body), 0)

        data_asset = resolve_static_asset("/static/board/board-data.json")
        assert data_asset is not None
        parsed = json.loads(data_asset[1].decode("utf-8"))
        self.assertIn("columns", parsed)
        self.assertIn("hexPalette", parsed)

    def test_traversal_and_unlisted_paths_are_rejected(self) -> None:
        for bad_route in (
            "/static/../http.py",
            "/static/../../pyproject.toml",
            "/static/types.d.ts",
            "/static/board/index.html",
            "/static/board/nonexistent.js",
            "/../favicon.svg",
            "",
        ):
            self.assertIsNone(
                resolve_static_asset(bad_route),
                f"Expected rejection for {bad_route!r}",
            )

    def test_router_serves_static_assets_and_favicon(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = RoadmapStore(
                Path(tmp) / "roadmap.json",
                Path(tmp),
                BoardConfig(project="StaticTest", item_prefix="STT"),
            )
            router = KanbanRouter(store, fetch_remote_avatars=False)

            fav = router.handle_get("/favicon.svg")
            self.assertIsNotNone(fav)
            assert fav is not None
            self.assertEqual(fav[0], 200)
            self.assertIn("image/svg+xml", fav[1])
            self.assertIn(b"<svg", fav[2])

            css = router.handle_get("/static/shared/shared.css")
            self.assertIsNotNone(css)
            assert css is not None
            self.assertEqual(css[0], 200)
            self.assertIn("text/css", css[1])

            blocked = router.handle_get("/static/../http.py")
            self.assertIsNone(blocked)
            self.assertGreater(len(registered_static_relpaths()), 5)
