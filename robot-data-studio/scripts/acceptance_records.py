#!/usr/bin/env python
"""Create and query immutable, versioned acceptance evidence records."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from robot_data_studio.governance.acceptance import (  # noqa: E402
    RECORD_TYPES,
    AcceptanceRecordStore,
)


def _store(args: argparse.Namespace) -> AcceptanceRecordStore:
    artifact_dir = args.artifact_dir or os.environ.get("RDS_ARTIFACT_DIR")
    if not artifact_dir:
        raise SystemExit("provide --artifact-dir or set RDS_ARTIFACT_DIR")
    return AcceptanceRecordStore(artifact_dir)


def _payload(value: str) -> dict[str, Any]:
    try:
        payload_text = (
            Path(value[1:]).read_text(encoding="utf-8") if value.startswith("@") else value
        )
        payload = json.loads(payload_text)
    except ValueError as error:
        raise SystemExit(f"payload must be valid JSON: {error}") from error
    except OSError as error:
        raise SystemExit(f"could not read payload file: {error}") from error
    if not isinstance(payload, dict):
        raise SystemExit("payload must be a JSON object")
    return payload


def cmd_create(args: argparse.Namespace) -> int:
    record = _store(args).create(args.acceptance_id, args.record_type, _payload(args.payload_json))
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    records = _store(args).list(args.acceptance_id, args.record_type)
    print(json.dumps(records, ensure_ascii=False, indent=2))
    return 0


def cmd_get(args: argparse.Namespace) -> int:
    record = _store(args).get(args.acceptance_id, args.record_type, args.version)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", help="artifact root; defaults to RDS_ARTIFACT_DIR")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="create the next immutable record version")
    create.add_argument("acceptance_id")
    create.add_argument("record_type", choices=sorted(RECORD_TYPES))
    create.add_argument("payload_json", help="JSON object payload")
    create.set_defaults(func=cmd_create)

    list_parser = commands.add_parser("list", help="list record versions for an acceptance")
    list_parser.add_argument("acceptance_id")
    list_parser.add_argument("--record-type", choices=sorted(RECORD_TYPES))
    list_parser.set_defaults(func=cmd_list)

    get_parser = commands.add_parser("get", help="read one record, latest by default")
    get_parser.add_argument("acceptance_id")
    get_parser.add_argument("record_type", choices=sorted(RECORD_TYPES))
    get_parser.add_argument("--version", type=int)
    get_parser.set_defaults(func=cmd_get)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
