#!/usr/bin/env python3
"""Validate shared LabelTimeline v1 fixtures against schema and domain rules."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
REPO_ROOT = ROOT.parents[2]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.labeling.validator import validate_document

SCHEMA_NAME = "label-timeline.schema.json"


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def error_detail(error: Any) -> str:
    candidates = list(error.context) if error.context else [error]
    chosen = max(candidates, key=lambda item: len(list(item.path)))
    location = ".".join(str(part) for part in chosen.path) or "<root>"
    message = chosen.message
    if len(message) > 160:
        message = message[:157] + "..."
    return f"schema error at {location}: {message}"


def main() -> int:
    schema = load_json(ROOT / SCHEMA_NAME)
    try:
        Draft202012Validator.check_schema(schema)
    except Exception as error:  # noqa: BLE001 - schema authoring errors surface verbatim
        print(f"SCHEMA FAIL {SCHEMA_NAME}: {error}")
        return 1
    print(f"SCHEMA PASS {SCHEMA_NAME}")
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    manifest = load_json(FIXTURES / "manifest.json")["fixtures"]
    failures = 0
    for name, entry in manifest.items():
        expected = entry["expected"]
        document = load_json(FIXTURES / name)
        errors = sorted(validator.iter_errors(document), key=lambda item: list(item.path))
        if errors:
            actual, detail = "reject", error_detail(errors[0])
        else:
            available = frozenset(entry.get("available_artifacts", []))
            result = validate_document(
                document,
                known_event_ids=entry.get("known_event_ids"),
                artifact_exists=available.__contains__,
                frame_count=entry.get("frame_count"),
            )
            actual = "accept" if result.valid else "reject"
            detail = result.first_error
        status = "PASS" if actual == expected else "FAIL"
        suffix = f" ({detail})" if detail else ""
        print(f"{status} {name}: expected {expected}, got {actual}{suffix}")
        if status == "FAIL":
            failures += 1
    print(f"SUMMARY {len(manifest) - failures}/{len(manifest)} fixtures matched")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
