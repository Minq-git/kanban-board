"""Static-asset registry, allowlist, and traversal protection tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from kanban_board import BoardConfig, KanbanRouter, RoadmapStore
from kanban_board.assets import (
    DEFAULT_ASSET_PREFIX,
    is_static_asset_path,
    registered_static_relpaths,
    resolve_static_asset,
    STATIC_ASSET_ROUTES,
)


class TestStaticAssets(unittest.TestCase):
    def test_all_registered_assets_resolve_with_valid_content_types(
        self,
    ) -> None:
        self.assertIn("shared/favicon.svg", STATIC_ASSET_ROUTES)
        self.assertIn("shared/shared.css", STATIC_ASSET_ROUTES)
        self.assertIn("shared/shared.js", STATIC_ASSET_ROUTES)
        self.assertIn("board/board.css", STATIC_ASSET_ROUTES)
        self.assertIn("board/board.js", STATIC_ASSET_ROUTES)
        self.assertIn("board/board-data.json", STATIC_ASSET_ROUTES)

        for key, (_, expected_ct) in STATIC_ASSET_ROUTES.items():
            route = f"{DEFAULT_ASSET_PREFIX}/{key}"
            self.assertTrue(is_static_asset_path(route))
            resolved = resolve_static_asset(route)
            self.assertIsNotNone(resolved, f"Failed to resolve {route}")
            assert resolved is not None
            ctype, body = resolved
            self.assertEqual(ctype, expected_ct)
            self.assertGreater(len(body), 0)

        data_asset = resolve_static_asset(
            f"{DEFAULT_ASSET_PREFIX}/board/board-data.json"
        )
        assert data_asset is not None
        parsed = json.loads(data_asset[1].decode("utf-8"))
        self.assertIn("columns", parsed)
        self.assertIn("hexPalette", parsed)

    def test_traversal_and_unlisted_paths_are_rejected(self) -> None:
        for bad_route in (
            "/api/roadmap/assets/../http.py",
            "/api/roadmap/assets/../../pyproject.toml",
            "/api/roadmap/assets/types.d.ts",
            "/api/roadmap/assets/board/index.html",
            "/api/roadmap/assets/board/nonexistent.js",
            "/static/shared/shared.css",
            "/../favicon.svg",
            "",
        ):
            self.assertIsNone(
                resolve_static_asset(bad_route),
                f"Expected rejection for {bad_route!r}",
            )

    def test_router_serves_namespaced_assets_for_embedded_hosts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = BoardConfig(
                project="EmbeddedHost",
                item_prefix="EMB",
                api_prefix="/api/custom-roadmap",
                page_path="/roadmap",
            )
            store = RoadmapStore(Path(tmp) / "roadmap.json", Path(tmp), cfg)
            router = KanbanRouter(store, fetch_remote_avatars=False)

            page = router.handle_get("/roadmap")
            self.assertIsNotNone(page)
            assert page is not None
            html_text = page[2].decode("utf-8")
            self.assertIn(
                'href="/api/custom-roadmap/assets/shared/shared.css"',
                html_text,
            )
            self.assertIn(
                'href="/api/custom-roadmap/assets/board/board.css"',
                html_text,
            )
            self.assertIn(
                'src="/api/custom-roadmap/assets/board/board.js"',
                html_text,
            )

            # Host app forwarding ONLY /api/custom-roadmap/* serves all assets.
            for rel in (
                "shared/shared.css",
                "shared/shared.js",
                "board/board.css",
                "board/board.js",
                "board/board-data.json",
            ):
                resp = router.handle_get(f"/api/custom-roadmap/assets/{rel}")
                self.assertIsNotNone(resp, rel)
                assert resp is not None
                self.assertEqual(resp[0], 200)

            fav = router.handle_get("/favicon.svg")
            self.assertIsNotNone(fav)
            assert fav is not None
            self.assertEqual(fav[0], 200)
            self.assertIn("image/svg+xml", fav[1])
            self.assertIn(b"<svg", fav[2])

            blocked = router.handle_get("/api/custom-roadmap/assets/../http.py")
            self.assertIsNone(blocked)
            self.assertGreater(len(registered_static_relpaths()), 5)
