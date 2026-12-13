"""Unit tests for RoadmapStore, taxonomy customization, and URL hygiene."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from kanban_board import (
    BoardConfig,
    DEFAULT_CATEGORIES,
    DEFAULT_PHASES,
    DEFAULT_TYPE_DEFS,
    RoadmapStore,
    sanitize_hex_color,
)
from kanban_board.store import _normalize_remote_url


class TestRoadmapStore(unittest.TestCase):
    def test_crud_prefixes_and_remote_credential_redaction(self) -> None:
        self.assertIn("Software", DEFAULT_CATEGORIES)
        self.assertIn("Phase 1", DEFAULT_PHASES)
        self.assertTrue(any(t["id"] == "feature" for t in DEFAULT_TYPE_DEFS))

        # Credential stripping & scheme safety.
        self.assertEqual(
            _normalize_remote_url("git@github.com:org/repo.git"),
            "https://github.com/org/repo",
        )
        self.assertEqual(
            _normalize_remote_url(
                "https://user:example-secret@github.com/org/repo.git"
            ),
            "https://github.com/org/repo",
        )
        self.assertEqual(_normalize_remote_url("javascript:alert(1)"), "")
        self.assertEqual(_normalize_remote_url("file:///etc/passwd"), "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = BoardConfig(
                project="Demo App",
                item_prefix="APP",
                bug_prefix="BUG",
                data_label="roadmap.json",
            )
            store = RoadmapStore(root / "roadmap.json", root, cfg)
            board = store.load()
            self.assertEqual(board["project"], "Demo App")
            self.assertEqual(board["items"], [])

            f_res = store.upsert_item(
                {
                    "title": "Build CLI",
                    "type": "feature",
                    "status": "planned",
                    "assignee": "@octocat",
                    "category": "Software",
                    "phase": "Phase 1",
                }
            )
            self.assertEqual(f_res["item"]["id"], "APP-001")
            self.assertEqual(f_res["item"]["assignee"], "octocat")

            b_res = store.upsert_item(
                {
                    "title": "Fix crash",
                    "type": "bug",
                    "status": "in_progress",
                    "priority": "P0",
                    "repro_steps": "Run app",
                }
            )
            self.assertEqual(b_res["item"]["id"], "BUG-001")

            del_res = store.delete_item("APP-001")
            self.assertTrue(del_res["deleted"])
            self.assertEqual(len(store.load()["items"]), 1)

    def test_custom_categories_phases_and_types_crud(self) -> None:
        self.assertEqual(sanitize_hex_color("#AA11bb"), "#aa11bb")
        self.assertEqual(
            sanitize_hex_color("red; background:url(x)", "#123456"), "#123456"
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = RoadmapStore(
                root / "roadmap.json",
                root,
                BoardConfig(project="Demo", item_prefix="APP"),
            )
            store.upsert_item(
                {
                    "title": "Initial task",
                    "type": "chore",
                    "status": "backlog",
                    "category": "Software",
                    "phase": "Phase 1",
                }
            )

            # Rename & recolor category -> existing cards update atomically.
            res = store.save_taxonomy_entry(
                "category",
                {
                    "old_name": "Software",
                    "name": "Core Engine",
                    "color": "#ff5500",
                },
            )
            cats = {c["name"]: c["color"] for c in res["board"]["categories"]}
            self.assertEqual(cats["Core Engine"], "#ff5500")
            self.assertNotIn("Software", cats)
            self.assertEqual(
                res["board"]["items"][0]["category"], "Core Engine"
            )

            # Rename & recolor phase -> existing cards update atomically.
            res = store.save_taxonomy_entry(
                "phase",
                {
                    "old_name": "Phase 1",
                    "name": "Alpha",
                    "color": "#22c55e",
                },
            )
            self.assertEqual(res["board"]["items"][0]["phase"], "Alpha")

            # Delete category -> clears card field and stays deleted.
            res = store.delete_taxonomy_entry(
                "category", {"name": "Core Engine"}
            )
            self.assertEqual(res["board"]["items"][0]["category"], "")
            reloaded = store.load()
            self.assertFalse(
                any(c["name"] == "Core Engine" for c in reloaded["categories"])
            )
            self.assertFalse(
                any(c["name"] == "Software" for c in reloaded["categories"])
            )

            # Create custom card type and assign card to it.
            res = store.save_taxonomy_entry(
                "type",
                {"label": "Research Spike", "color": "#ec4899"},
            )
            type_ids = {t["id"] for t in res["board"]["types"]}
            self.assertIn("research_spike", type_ids)

            c_res = store.upsert_item(
                {
                    "title": "Investigate parser",
                    "type": "research_spike",
                    "status": "planned",
                }
            )
            self.assertEqual(c_res["item"]["type"], "research_spike")
            self.assertEqual(
                store.load()["items"][-1]["type"], "research_spike"
            )

            # Built-in feature/bug types can change label+color, not delete.
            res = store.save_taxonomy_entry(
                "type",
                {"old_id": "bug", "label": "Defect", "color": "#e11d48"},
            )
            bug_def = next(t for t in res["board"]["types"] if t["id"] == "bug")
            self.assertEqual(bug_def["label"], "Defect")
            self.assertEqual(bug_def["color"], "#e11d48")
            with self.assertRaises(ValueError):
                store.delete_taxonomy_entry("type", {"id": "bug"})

            # Deleting custom type migrates cards cleanly to fallback.
            res = store.delete_taxonomy_entry(
                "type", {"id": "research_spike", "replacement": "feature"}
            )
            migrated = next(
                i
                for i in res["board"]["items"]
                if i["id"] == c_res["item"]["id"]
            )
            self.assertEqual(migrated["type"], "feature")

            raw = json.loads((root / "roadmap.json").read_text("utf-8"))
            self.assertIn("types", raw)
            self.assertIn("categories", raw)
            self.assertIn("phases", raw)
