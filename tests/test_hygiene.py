"""Presubmit & CI roadmap hygiene gate tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kanban_board import (
    BoardConfig,
    check_board_integrity,
    check_ci_range,
    check_commit_message,
    RoadmapStore,
    run_hygiene_cli,
)


class TestHygieneGate(unittest.TestCase):
    def test_board_integrity_accepts_custom_types_and_flags_violations(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = RoadmapStore(
                root / "docs" / "roadmap.json",
                root,
                BoardConfig(project="App", item_prefix="APP"),
            )
            store.save_taxonomy_entry(
                "type", {"label": "Research", "color": "#ec4899"}
            )
            store.upsert_item(
                {
                    "id": "APP-001",
                    "title": "Done without commit",
                    "type": "research",
                    "status": "done",
                    "assignee": "",
                    "description": "- [ ] unfinished",
                }
            )
            _, errors = check_board_integrity(
                root, roadmap_rel="docs/roadmap.json", verify_git_shas=False
            )
            joined = "\n".join(errors)
            self.assertNotIn("invalid type", joined)
            self.assertIn("without any linked commit", joined)
            self.assertIn("'- [ ]'", joined)
            self.assertIn("without an 'assignee'", joined)

            # Fixing all three clears every error.
            store.upsert_item(
                {
                    "id": "APP-001",
                    "title": "Completed research",
                    "type": "research",
                    "status": "done",
                    "assignee": "octocat",
                    "description": "- [x] finished",
                    "commits": [{"sha": "abc1234", "subject": "feat: done"}],
                }
            )
            _, clean_errors = check_board_integrity(
                root, roadmap_rel="docs/roadmap.json", verify_git_shas=False
            )
            self.assertEqual(clean_errors, [])

    def test_commit_msg_and_ci_range_checks(self) -> None:
        items = {
            "APP-001": {"id": "APP-001", "status": "backlog"},
            "APP-002": {"id": "APP-002", "status": "in_progress"},
        }
        # Backlog card fails when touching implementation files.
        errs = check_commit_message(
            "feat: implement thing (APP-001)",
            items,
            ["src/app/main.py"],
            prefixes=("APP", "BUG"),
        )
        self.assertTrue(any("APP-001" in e and "backlog" in e for e in errs))

        # Active card passes.
        self.assertEqual(
            check_commit_message(
                "feat: implement thing (APP-002)",
                items,
                ["src/app/main.py"],
                prefixes=("APP", "BUG"),
            ),
            [],
        )

        # CI range requires roadmap modification alongside impl changes.
        ci_errs = check_ci_range(
            items,
            commit_messages=["feat: implement thing (APP-002)"],
            changed_files=["src/app/main.py"],
            roadmap_rel="docs/roadmap.json",
            prefixes=("APP", "BUG"),
        )
        self.assertTrue(any("docs/roadmap.json" in e for e in ci_errs))
        self.assertEqual(
            check_ci_range(
                items,
                commit_messages=["feat: implement thing (APP-002)"],
                changed_files=["src/app/main.py", "docs/roadmap.json"],
                roadmap_rel="docs/roadmap.json",
                prefixes=("APP", "BUG"),
            ),
            [],
        )

    def test_cli_runner_on_clean_roadmap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = RoadmapStore(
                root / "roadmap.json",
                root,
                BoardConfig(project="CLI", item_prefix="APP"),
            )
            store.upsert_item(
                {
                    "title": "Planned item",
                    "status": "planned",
                    "type": "feature",
                }
            )
            rc = run_hygiene_cli(["--file", str(root / "roadmap.json")])
            self.assertEqual(rc, 0)
