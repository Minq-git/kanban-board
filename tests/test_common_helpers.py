"""Unit tests for canonical helpers (atomic writes, paths, sanitization)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kanban_board.common import (
    atomic_write_bytes,
    atomic_write_text,
    dump_json_text,
    normalize_rel_path,
    relative_display_path,
    sanitize_assignee,
    sanitize_hex_color,
    slugify_type_id,
    utc_now_iso,
)


class TestCommonHelpers(unittest.TestCase):
    def test_atomic_write_bytes_preserves_binary_and_uses_o_binary(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "payload.bin"
            raw_bytes = b"\x89PNG\r\n\x1a\nline1\nline2\r\n\x00\xff"
            recorded_flags: list[int] = []
            real_open = os.open

            def _spy_open(path: str, flags: int, mode: int = 0o777) -> int:
                recorded_flags.append(flags)
                return real_open(path, flags, mode)

            with patch("kanban_board.common.os.open", side_effect=_spy_open):
                atomic_write_bytes(target, raw_bytes)

            self.assertEqual(target.read_bytes(), raw_bytes)
            expected_bin = getattr(os, "O_BINARY", 0)
            self.assertTrue(recorded_flags)
            if expected_bin:
                self.assertTrue(recorded_flags[0] & expected_bin)
            # No temp files left behind.
            self.assertEqual(list(target.parent.glob("*.tmp")), [])

    def test_atomic_write_bytes_cleans_up_temp_file_on_replace_error(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "board.json"
            with (
                patch.object(
                    Path,
                    "replace",
                    side_effect=OSError("simulated replace failure"),
                ),
                self.assertRaises(OSError),
            ):
                atomic_write_bytes(target, b'{"ok": true}\n')
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_atomic_write_text_normalizes_crlf_to_lf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "roadmap.json"
            atomic_write_text(target, "line1\r\nline2\rline3\n")
            self.assertEqual(target.read_bytes(), b"line1\nline2\nline3\n")

    def test_timestamp_json_path_and_field_sanitizers(self) -> None:
        ts = utc_now_iso()
        self.assertTrue(ts.endswith("+00:00"))
        self.assertEqual(dump_json_text({"a": 1}), '{\n  "a": 1\n}\n')
        self.assertEqual(
            normalize_rel_path(".\\docs\\roadmap.json"), "docs/roadmap.json"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = root / "docs" / "roadmap.json"
            self.assertEqual(
                relative_display_path(child, root), "docs/roadmap.json"
            )
        self.assertEqual(sanitize_hex_color("#ABCDEF"), "#abcdef")
        self.assertEqual(sanitize_hex_color("invalid", "#112233"), "#112233")
        self.assertEqual(sanitize_assignee("  @@octocat  "), "octocat")
        self.assertEqual(slugify_type_id("Research Spike!"), "research_spike")
