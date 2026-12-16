"""CI workflow pinning, compliance gate, and SBOM verification tests."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from scripts.check_compliance import run_all_checks
from scripts.verify_sbom import main as verify_sbom_main, verify_sbom_file

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SHA_PIN_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")


class TestCIAndCompliance(unittest.TestCase):
    def test_ci_workflows_pin_actions_by_sha_and_enforce_audits(self) -> None:
        workflows_dir = _REPO_ROOT / ".github" / "workflows"
        for wf_name in ("ci.yml", "codeql.yml"):
            text = (workflows_dir / wf_name).read_text("utf-8")
            uses_refs = [
                m.group(1).strip()
                for m in re.finditer(r"^\s*-?\s*uses:\s*([^\s#]+)", text, re.M)
            ]
            self.assertTrue(uses_refs, f"No actions found in {wf_name}")
            for ref in uses_refs:
                self.assertRegex(
                    ref,
                    _SHA_PIN_RE,
                    f"Action '{ref}' in {wf_name} must use 40-char SHA",
                )

        ci_text = (workflows_dir / "ci.yml").read_text("utf-8")
        self.assertIn("pip-audit --strict", ci_text)
        self.assertIn("scripts/check_compliance.py", ci_text)
        self.assertIn("scripts/check_readability.py", ci_text)
        self.assertIn("scripts/check_maintainability.py", ci_text)
        self.assertIn("scripts/check_frontend.py", ci_text)
        self.assertIn("tsc --noEmit", ci_text)
        self.assertIn("scripts/verify_sbom.py", ci_text)
        self.assertIn("gitleaks/gitleaks-action@", ci_text)
        self.assertIn("SHA256SUMS", ci_text)

        dependabot = (_REPO_ROOT / ".github" / "dependabot.yml").read_text(
            "utf-8"
        )
        self.assertIn("package-ecosystem: github-actions", dependabot)
        self.assertIn("package-ecosystem: pip", dependabot)

    def test_compliance_gate_passes_on_repository(self) -> None:
        self.assertEqual(run_all_checks(_REPO_ROOT), [])

    def test_verify_sbom_validates_components_vulns_and_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sbom_path = Path(tmp) / "sbom.cdx.json"
            sha_path = Path(tmp) / "sbom.cdx.json.sha256"
            valid_sbom = {
                "bomFormat": "CycloneDX",
                "specVersion": "1.5",
                "metadata": {"component": {"name": "kanban-board"}},
                "components": [{"name": "kanban-board", "version": "0.1.0"}],
            }
            sbom_path.write_text(json.dumps(valid_sbom), encoding="utf-8")

            rc_write = verify_sbom_main(
                [
                    str(sbom_path),
                    "--require-component",
                    "kanban-board",
                    "--write-sha256",
                    str(sha_path),
                ]
            )
            self.assertEqual(rc_write, 0)
            self.assertTrue(sha_path.is_file())
            self.assertEqual(
                verify_sbom_main(
                    [str(sbom_path), "--verify-sha256", str(sha_path)]
                ),
                0,
            )

            # Tamper SBOM -> SHA mismatch fails cleanly.
            bad_sbom = {**valid_sbom, "vulnerabilities": [{"id": "CVE-9999"}]}
            sbom_path.write_text(json.dumps(bad_sbom), encoding="utf-8")
            _, errs = verify_sbom_file(
                sbom_path, require_components=("kanban-board",)
            )
            self.assertTrue(any("vulnerabilit" in e for e in errs))
            self.assertEqual(
                verify_sbom_main(
                    [str(sbom_path), "--verify-sha256", str(sha_path)]
                ),
                1,
            )
