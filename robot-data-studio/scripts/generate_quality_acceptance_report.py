"""Write the deterministic-check acceptance report from the fixture manifest.

The report is generated entirely from the committed manifest: every fixture is
rebuilt, its check runs, and the report records per-target recall, clean-control
false positives and the targets that remain unverified.

Usage:
    python scripts/generate_quality_acceptance_report.py
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from quality_fixture_corpus import (
    build_acceptance_report,
    evaluate_manifest,
    load_manifest,
    write_acceptance_report,
)
from robot_data_studio.quality.declaration_snapshot import DeclarationSnapshotStore

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "tests" / "acceptance" / "fixtures" / "quality_checks_manifest.json"
DEFAULT_OUTPUT = ROOT / "docs" / "DETERMINISTIC_CHECKS_ACCEPTANCE.md"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    manifest = load_manifest(args.manifest)
    with tempfile.TemporaryDirectory(prefix="rds-acceptance-") as directory:
        store = DeclarationSnapshotStore(directory)
        runs = evaluate_manifest(manifest, store)
    report = build_acceptance_report(manifest, runs)
    target = write_acceptance_report(report, args.output)
    unverified = len(report["unverified"])
    print(f"wrote acceptance report to {target} ({unverified} unverified note(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
