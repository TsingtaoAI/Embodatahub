#!/usr/bin/env python
"""Calibrate cost and duration estimates from completed formal-run records."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from robot_data_studio.governance.acceptance import AcceptanceRecordStore  # noqa: E402
from robot_data_studio.governance.budget_calibration import (  # noqa: E402
    calibrate_acceptance_records,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("acceptance_id")
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--project-id")
    args = parser.parse_args(argv)

    store = AcceptanceRecordStore(args.artifact_dir)
    calibration = calibrate_acceptance_records(
        store.list(args.acceptance_id, "formal-run"),
        project_id=args.project_id,
    )
    record = store.create(args.acceptance_id, "budget-calibration", calibration)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
