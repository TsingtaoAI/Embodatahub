#!/usr/bin/env python3
"""Validate the shared v2 fixtures against their schemas and cross-field rules.

The v2 profile is repo-owned and strict. JSON Schema enforces the exact profile
discriminator and `additionalProperties: false`; this script also checks signal
path uniqueness, count sums and proportion equality.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
SCHEMA_NAMES = (
    "asset-provenance.schema.json",
    "mixed-export-audit.schema.json",
)
ORIGIN_KEYS = ("real", "synthetic", "mixed", "unclassified")


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def load_schemas() -> tuple[dict[str, Draft202012Validator], bool]:
    validators: dict[str, Draft202012Validator] = {}
    valid = True
    for name in SCHEMA_NAMES:
        schema = load_json(ROOT / name)
        try:
            Draft202012Validator.check_schema(schema)
        except Exception as error:  # noqa: BLE001 - schema authoring error, not a fixture error
            print(f"SCHEMA FAIL {name}: {error}")
            valid = False
            continue
        print(f"SCHEMA PASS {name}")
        validators[name] = Draft202012Validator(schema, format_checker=FormatChecker())
    return validators, valid


def check_provenance(document: dict[str, Any]) -> None:
    paths = [item.get("signal") for item in document.get("signals", [])]
    if len(paths) != len(set(paths)):
        raise ValueError("signal paths must be unique within an asset")


def check_export(document: dict[str, Any]) -> None:
    total = document["total_episodes"]
    counts = document["origin_counts"]
    proportions = document["origin_proportions"]
    if sum(counts[key] for key in ORIGIN_KEYS) != total:
        raise ValueError("origin_counts must sum to total_episodes")
    for key in ORIGIN_KEYS:
        expected = counts[key] / total
        if not math.isclose(proportions[key], expected, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError(f"origin_proportions.{key} must equal its count divided by total_episodes")


SEMANTIC_CHECKS = {
    "asset-provenance.schema.json": check_provenance,
    "mixed-export-audit.schema.json": check_export,
}


def error_detail(error: Any) -> str:
    candidates = list(error.context) if error.context else [error]
    chosen = max(candidates, key=lambda item: len(list(item.path)))
    location = ".".join(str(part) for part in chosen.path) or "<root>"
    message = chosen.message
    if len(message) > 160:
        message = message[:157] + "..."
    return f"schema error at {location}: {message}"


def validate_fixture(
    name: str, entry: dict[str, str], validators: dict[str, Draft202012Validator]
) -> tuple[str, str]:
    schema_name = entry["schema"]
    if schema_name not in validators:
        return "reject", f"unknown schema {schema_name!r}"
    document = load_json(FIXTURES / name)
    errors = sorted(validators[schema_name].iter_errors(document), key=lambda error: list(error.path))
    if errors:
        return "reject", error_detail(errors[0])
    SEMANTIC_CHECKS[schema_name](document)
    return "accept", ""


def main() -> int:
    validators, schemas_valid = load_schemas()
    if not schemas_valid:
        return 1
    manifest = load_json(FIXTURES / "manifest.json")["fixtures"]
    failures = 0
    for name, entry in manifest.items():
        expected = entry["expected"]
        try:
            actual, detail = validate_fixture(name, entry, validators)
        except Exception as error:  # noqa: BLE001 - unreadable fixture or failed semantic check
            actual, detail = "reject", str(error)
        status = "PASS" if actual == expected else "FAIL"
        suffix = f" ({detail})" if detail else ""
        print(f"{status} {name}: expected {expected}, got {actual}{suffix}")
        if status == "FAIL":
            failures += 1
    print(f"SUMMARY {len(manifest) - failures}/{len(manifest)} fixtures matched")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
