"""Regenerate the versioned manifest of deterministic-check acceptance fixtures.

The manifest records every fixture's recipe, parameters, seed, content hash,
resolved profile identity and expected code with its camera, signal or interval.
Episode payloads are rebuilt from those records by the acceptance tests, so only
the manifest is committed.

Usage:
    python scripts/generate_quality_fixtures.py
    python scripts/generate_quality_fixtures.py --seed 20240101 --clean-controls 60
"""

from __future__ import annotations

import argparse
from pathlib import Path

from quality_fixture_corpus import CLEAN_CONTROL_COUNT, build_manifest, write_manifest

DEFAULT_SEED = 20240101
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parent.parent
    / "tests"
    / "acceptance"
    / "fixtures"
    / "quality_checks_manifest.json"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--clean-controls", type=int, default=CLEAN_CONTROL_COUNT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    manifest = build_manifest(seed=args.seed, clean_count=args.clean_controls)
    target = write_manifest(manifest, args.output)
    counts = manifest["counts"]
    print(
        f"wrote {counts['injected']} injected and {counts['clean_control']} clean-control "
        f"fixtures to {target}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
