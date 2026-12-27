#!/usr/bin/env python
"""Initialize or re-evaluate the versioned P0/P1 acceptance sign-off records."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from robot_data_studio.governance.acceptance import AcceptanceRecordStore  # noqa: E402
from robot_data_studio.governance.acceptance_signoff import (  # noqa: E402
    build_acceptance_manifest,
    build_batch_records,
    evaluate_signoff,
)
from robot_data_studio.governance.decision_register import (  # noqa: E402
    decision_register_template,
)


def _read_confirmation(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SystemExit(f"could not read MotionCore confirmation: {error}") from error
    return value if isinstance(value, dict) else None


def _latest_batch_records(store: AcceptanceRecordStore, acceptance_id: str) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for record in store.list(acceptance_id, "batch-acceptance"):
        payload = record.get("payload")
        if isinstance(payload, dict) and isinstance(payload.get("batch_id"), str):
            latest[payload["batch_id"]] = payload
    return list(latest.values())


def _initialize(store: AcceptanceRecordStore, acceptance_id: str) -> dict[str, Any]:
    manifest = build_acceptance_manifest()
    store.create(acceptance_id, "manifest", manifest)
    decision = store.create(acceptance_id, "decision-register", decision_register_template())
    batches = build_batch_records(manifest)
    for batch in batches:
        store.create(acceptance_id, "batch-acceptance", batch)
    signoff = evaluate_signoff(manifest, batches, decision["payload"], None)
    return store.create(acceptance_id, "sign-off", signoff)


def _check(
    store: AcceptanceRecordStore,
    acceptance_id: str,
    confirmation_path: Path,
) -> dict[str, Any]:
    manifest = store.get(acceptance_id, "manifest")["payload"]
    decision = store.get(acceptance_id, "decision-register")["payload"]
    result = evaluate_signoff(
        manifest,
        _latest_batch_records(store, acceptance_id),
        decision,
        _read_confirmation(confirmation_path),
    )
    return store.create(acceptance_id, "sign-off", result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("initialize", "check"))
    parser.add_argument("acceptance_id")
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument(
        "--motioncore-confirmation",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "contracts/motioncore/v1/confirmation.json",
    )
    args = parser.parse_args(argv)

    store = AcceptanceRecordStore(args.artifact_dir)
    record = (
        _initialize(store, args.acceptance_id)
        if args.command == "initialize"
        else _check(store, args.acceptance_id, args.motioncore_confirmation)
    )
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0 if record["payload"]["signoff_status"] == "approved" else 2


if __name__ == "__main__":
    raise SystemExit(main())
