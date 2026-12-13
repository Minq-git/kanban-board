"""Validate CycloneDX SBOM files and SHA-256 digests for CI."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
from pathlib import Path
from typing import Any


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65_536):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sbom_file(
    sbom_path: Path,
    *,
    require_components: tuple[str, ...] = (),
) -> tuple[dict[str, Any], list[str]]:
    """Verify a CycloneDX JSON SBOM has valid schema and required components."""
    errors: list[str] = []
    if not sbom_path.is_file():
        return {}, [f"SBOM file not found: {sbom_path}"]
    try:
        data = json.loads(sbom_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {}, [f"Unreadable or invalid JSON SBOM ({sbom_path}): {exc}"]

    if not isinstance(data, dict):
        return {}, ["SBOM root must be a JSON object"]
    if data.get("bomFormat") != "CycloneDX":
        errors.append(
            f"Expected bomFormat='CycloneDX', got {data.get('bomFormat')!r}"
        )
    if not str(data.get("specVersion") or "").strip():
        errors.append("Missing specVersion in CycloneDX SBOM")

    components = data.get("components")
    if not isinstance(components, list) or not components:
        errors.append("CycloneDX SBOM must list at least one component")
        names: set[str] = set()
    else:
        names = {
            str(c.get("name", "")).strip().lower()
            for c in components
            if isinstance(c, dict)
        }
        meta = data.get("metadata")
        if isinstance(meta, dict):
            comp = meta.get("component")
            if isinstance(comp, dict) and comp.get("name"):
                names.add(str(comp["name"]).strip().lower())

    for req in require_components:
        norm = req.strip().lower()
        if norm and norm not in names:
            errors.append(
                f"Required component {req!r} missing from SBOM component list"
            )

    vulns = data.get("vulnerabilities")
    if isinstance(vulns, list) and vulns:
        errors.append(
            f"SBOM reports {len(vulns)} unresolved vulnerability entries"
        )
    return data, errors


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for validating SBOM integrity and SHA-256 checksums."""
    parser = argparse.ArgumentParser(
        description="Validate CycloneDX JSON SBOM and SHA-256 checksum"
    )
    parser.add_argument("sbom", help="Path to CycloneDX JSON SBOM file")
    parser.add_argument(
        "--require-component",
        action="append",
        default=[],
        help="Require component name in SBOM (repeatable)",
    )
    parser.add_argument(
        "--write-sha256",
        default="",
        help="Write '<digest>  <filename>' checksum file to this path",
    )
    parser.add_argument(
        "--verify-sha256",
        default="",
        help="Verify SBOM matches an existing SHA-256 checksum file",
    )
    args = parser.parse_args(argv)

    sbom_path = Path(args.sbom)
    data, errors = verify_sbom_file(
        sbom_path,
        require_components=tuple(args.require_component),
    )
    digest = _sha256_file(sbom_path) if sbom_path.is_file() else ""

    if args.verify_sha256:
        sha_path = Path(args.verify_sha256)
        if not sha_path.is_file():
            errors.append(f"SHA-256 checksum file not found: {sha_path}")
        else:
            expected_tokens = sha_path.read_text(encoding="utf-8").split()
            expected = expected_tokens[0].lower() if expected_tokens else ""
            if not digest or not hmac.compare_digest(digest.lower(), expected):
                errors.append(
                    f"SBOM SHA-256 mismatch: expected {expected!r}, "
                    f"got {digest!r}"
                )

    if errors:
        sys.stderr.write("SBOM verification FAILED:\n")
        for err in errors:
            sys.stderr.write(f"  - {err}\n")
        return 1

    if args.write_sha256:
        out_path = Path(args.write_sha256)
        out_path.write_text(
            f"{digest}  {sbom_path.name}\n",
            encoding="utf-8",
            newline="\n",
        )

    comp_count = len(data.get("components", []))
    sys.stdout.write(
        f"SBOM verified ({comp_count} components, sha256={digest[:12]}...).\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
