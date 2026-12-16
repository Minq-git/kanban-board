"""Unit tests for scripts/check_maintainability.py architecture gate."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.check_maintainability import (
    check_http_asset_registry_separation,
    check_single_source_helpers,
    check_windows_binary_open_flags,
    run_maintainability_checks,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


class TestCheckMaintainability(unittest.TestCase):
    def test_repository_passes_maintainability_gate(self) -> None:
        self.assertEqual(run_maintainability_checks(_REPO_ROOT), [])

    def test_flags_duplicated_private_helpers_and_copy_pasted_low_level_ops(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "src" / "kanban_board"
            pkg.mkdir(parents=True)
            (pkg / "common.py").write_text(
                "def _shared_helper():\n    return 1\n", encoding="utf-8"
            )
            (pkg / "other.py").write_text(
                "import shutil\n"
                "from datetime import datetime, UTC\n"
                "from pathlib import Path\n"
                "def _shared_helper():\n    return 2\n"
                "def bad_ops(p: Path):\n"
                "    shutil.which('git')\n"
                "    datetime.now(UTC)\n"
                "    return p.with_suffix('.json.tmp')\n",
                encoding="utf-8",
            )
            errors = check_single_source_helpers(root)
            joined = "\n".join(errors)
            self.assertIn("Duplicated private helper '_shared_helper'", joined)
            self.assertIn("direct shutil.which('git') prohibited", joined)
            self.assertIn("direct datetime.now(UTC) prohibited", joined)
            self.assertIn("custom .tmp atomic write prohibited", joined)

    def test_flags_missing_o_binary_on_os_open_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod = root / "src" / "writer.py"
            mod.parent.mkdir(parents=True)
            mod.write_text(
                "import os\n"
                "def write_raw(path):\n"
                "    return os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)\n",
                encoding="utf-8",
            )
            errors = check_windows_binary_open_flags(root)
            self.assertEqual(len(errors), 1)
            self.assertIn("O_BINARY", errors[0])

    def test_flags_http_coupling_and_missing_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "src" / "kanban_board"
            pkg.mkdir(parents=True)
            (pkg / "http.py").write_text(
                'TEMPLATE = "ui.html"\n', encoding="utf-8"
            )
            (pkg / "assets.py").write_text("ROUTES = {}\n", encoding="utf-8")
            errors = check_http_asset_registry_separation(root)
            joined = "\n".join(errors)
            self.assertIn("ui.html", joined)
            self.assertIn("kanban_board.assets", joined)
            self.assertIn("STATIC_ASSET_ROUTES", joined)
            self.assertIn("relative_to", joined)
