"""Unit tests for scripts/check_readability.py anti-bloat gate."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.check_readability import check_python_file, run_readability_checks

_REPO_ROOT = Path(__file__).resolve().parents[1]


class TestCheckReadability(unittest.TestCase):
    def test_repository_passes_readability_gate(self) -> None:
        self.assertEqual(run_readability_checks(_REPO_ROOT), [])

    def test_flags_oversized_file_function_and_deep_nesting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_file = root / "src" / "sample.py"
            src_file.parent.mkdir(parents=True)
            body_lines = "\n".join(f"    x = {i}" for i in range(160))
            src_file.write_text(
                f"def oversized():\n{body_lines}\n    return x\n"
                "def deeply_nested(a):\n"
                "    if a:\n"
                "        if a:\n"
                "            if a:\n"
                "                if a:\n"
                "                    if a:\n"
                "                        if a:\n"
                "                            return 1\n"
                "    return 0\n",
                encoding="utf-8",
            )
            errors = check_python_file(src_file, root, max_file_lines=50)
            joined = "\n".join(errors)
            self.assertIn("exceeds budget of 50 lines", joined)
            self.assertIn("function 'oversized'", joined)
            self.assertIn("nesting depth 6", joined)

    def test_flags_nested_class_and_silent_exception_swallow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_file = root / "src" / "handlers.py"
            src_file.parent.mkdir(parents=True)
            src_file.write_text(
                "def make_handler():\n"
                "    class LocalHandler:\n"
                "        pass\n"
                "    try:\n"
                "        return LocalHandler\n"
                "    except RuntimeError:\n"
                "        pass\n"
                "def bare_except():\n"
                "    try:\n"
                "        return 1\n"
                "    except:\n"
                "        return 0\n",
                encoding="utf-8",
            )
            errors = check_python_file(src_file, root)
            joined = "\n".join(errors)
            self.assertIn("nested class 'LocalHandler'", joined)
            self.assertIn("silently swallowed exception", joined)
            self.assertIn("bare 'except:'", joined)

    def test_flags_ticket_id_test_filenames_and_methods(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            test_file = root / "tests" / "test_bug_42.py"
            test_file.parent.mkdir(parents=True)
            test_file.write_text(
                "def test_gem_007_regression():\n    assert True\n",
                encoding="utf-8",
            )
            errors = check_python_file(test_file, root)
            joined = "\n".join(errors)
            self.assertIn("test filename must describe domain/behavior", joined)
            self.assertIn("test_gem_007_regression", joined)
