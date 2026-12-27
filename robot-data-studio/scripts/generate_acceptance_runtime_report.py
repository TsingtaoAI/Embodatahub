#!/usr/bin/env python
"""Generate and retain a runtime evidence report for one acceptance ID."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from robot_data_studio.governance.acceptance import AcceptanceRecordStore  # noqa: E402
from robot_data_studio.governance.runtime_report import build_runtime_report  # noqa: E402


def _read_evidence(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SystemExit(f"could not read evidence JSON: {error}") from error
    if not isinstance(value, dict):
        raise SystemExit("runtime evidence must be a JSON object")
    value.setdefault("source_refs", [str(path.resolve())])
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("acceptance_id")
    parser.add_argument("evidence_json", type=Path)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    report = build_runtime_report(args.acceptance_id, _read_evidence(args.evidence_json))
    record = AcceptanceRecordStore(args.artifact_dir).create(
        args.acceptance_id,
        "runtime-report",
        report,
    )
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
