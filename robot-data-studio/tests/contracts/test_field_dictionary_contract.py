"""Contract tests for the versioned field dictionary fixtures and schema."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.quality.field_dictionary import (  # noqa: E402
    FieldDictionaryConflictError,
    FieldDictionaryStore,
    FieldDictionaryUnavailableError,
    resolve_dictionary_reference,
    validate_field_dictionary,
)

FIXTURES = REPO_ROOT / "contracts" / "field-dictionary" / "v1" / "fixtures"
SCHEMA = (
    REPO_ROOT / "contracts" / "field-dictionary" / "v1" / "field-dictionary.schema.json"
)


def _fixture(name: str) -> dict[str, Any]:
    document = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _manifest() -> dict[str, dict[str, str]]:
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    return manifest["fixtures"]


class FieldDictionaryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(cls.schema)
        cls.schema_validator = Draft202012Validator(
            cls.schema, format_checker=FormatChecker()
        )

    def test_fixtures_match_schema_and_domain_validator(self) -> None:
        for name, entry in _manifest().items():
            with self.subTest(fixture=name):
                document = _fixture(name)
                schema_errors = list(self.schema_validator.iter_errors(document))
                if schema_errors:
                    accepted, detail = False, schema_errors[0].message
                else:
                    try:
                        validate_field_dictionary(document)
                    except ValueError as error:
                        accepted, detail = False, str(error)
                    else:
                        accepted, detail = True, ""
                self.assertEqual(
                    accepted,
                    entry["expected"] == "accept",
                    detail,
                )

    def test_complete_declaration_is_accepted_and_queryable(self) -> None:
        dictionary = validate_field_dictionary(_fixture("field_dictionary_valid_complete.json"))
        self.assertEqual(dictionary.schema_version, "1.0")
        self.assertEqual(dictionary.dictionary_id, "rds-canonical-fields")
        self.assertEqual(dictionary.version, "1.0.0")
        state = dictionary.declaration_for("observation.state")
        action = dictionary.declaration_for("action")
        self.assertIsNotNone(state)
        self.assertIsNotNone(action)
        assert state is not None and action is not None
        self.assertEqual(state.semantics, "pose")
        self.assertEqual(state.unit, "m/rad")
        self.assertEqual(state.axis, "xyz_rpy")
        self.assertEqual(state.sampling_rate_hz, 30.0)
        self.assertEqual((state.range.min, state.range.max), (-3.14159, 3.14159))
        self.assertFalse(state.action_target)
        self.assertTrue(action.action_target)
        self.assertIsNone(dictionary.declaration_for("missing.path"))

    def test_incomplete_declaration_reports_all_missing_properties(self) -> None:
        document = _fixture("field_dictionary_valid_complete.json")
        for key in ("unit", "axis", "sampling_rate_hz"):
            del document["fields"][0][key]
        with self.assertRaises(ValueError) as context:
            validate_field_dictionary(document)
        message = str(context.exception)
        for key in ("unit", "axis", "sampling_rate_hz"):
            self.assertIn(key, message)

    def test_conflicting_declarations_report_path_and_fields(self) -> None:
        document = _fixture("field_dictionary_valid_complete.json")
        conflicting = copy.deepcopy(document["fields"][0])
        conflicting["unit"] = "mm"
        conflicting["axis"] = "xy"
        document["fields"].append(conflicting)
        with self.assertRaises(ValueError) as context:
            validate_field_dictionary(document)
        message = str(context.exception)
        self.assertIn("observation.state", message)
        self.assertIn("unit", message)
        self.assertIn("axis", message)
        self.assertIn("conflicts", message)

    def test_digest_is_stable_and_content_sensitive(self) -> None:
        first = validate_field_dictionary(_fixture("field_dictionary_valid_complete.json"))
        second = validate_field_dictionary(_fixture("field_dictionary_valid_complete.json"))
        self.assertEqual(first.content_digest(), second.content_digest())

        document = _fixture("field_dictionary_valid_complete.json")
        document["version"] = "1.0.1"
        changed = validate_field_dictionary(document)
        self.assertNotEqual(first.content_digest(), changed.content_digest())

        document = _fixture("field_dictionary_valid_complete.json")
        document["fields"][0]["unit"] = "mm"
        changed_declaration = validate_field_dictionary(document)
        self.assertNotEqual(first.content_digest(), changed_declaration.content_digest())

    def test_unknown_properties_are_rejected(self) -> None:
        document = _fixture("field_dictionary_valid_complete.json")
        document["fields"][0]["unexpected"] = "value"
        with self.assertRaises(ValueError) as context:
            validate_field_dictionary(document)
        self.assertIn("unexpected", str(context.exception))

    def test_store_registers_resolves_and_rejects_conflicting_replacement(self) -> None:
        document = _fixture("field_dictionary_valid_complete.json")
        with tempfile.TemporaryDirectory() as directory:
            store = FieldDictionaryStore(Path(directory))
            registered = store.register(document)
            resolved = store.resolve(
                registered.dictionary_id,
                registered.version,
                expected_digest=registered.content_digest(),
            )
            self.assertEqual(registered, resolved)
            self.assertEqual(store.register(document), registered)

            changed = copy.deepcopy(document)
            changed["fields"][0]["unit"] = "mm"
            with self.assertRaises(FieldDictionaryConflictError):
                store.register(changed)

            with self.assertRaises(FieldDictionaryUnavailableError):
                store.resolve(
                    registered.dictionary_id,
                    registered.version,
                    expected_digest="0" * 64,
                )
            with self.assertRaises(FieldDictionaryUnavailableError):
                store.resolve(registered.dictionary_id, "9.9.9")

    def test_resolve_dictionary_reference_fails_closed(self) -> None:
        document = _fixture("field_dictionary_valid_complete.json")
        with tempfile.TemporaryDirectory() as directory:
            store = FieldDictionaryStore(Path(directory))
            self.assertEqual(
                resolve_dictionary_reference(store, None, None, None).dictionary,
                None,
            )
            incomplete = resolve_dictionary_reference(store, "rds-canonical-fields", None, None)
            self.assertIsNone(incomplete.dictionary)
            self.assertIn("incomplete", incomplete.error or "")

            missing = resolve_dictionary_reference(
                None,
                "rds-canonical-fields",
                "1.0.0",
                "a" * 64,
            )
            self.assertIsNone(missing.dictionary)
            self.assertIn("no field dictionary store", missing.error or "")

            registered = store.register(document)
            resolved = resolve_dictionary_reference(
                store,
                registered.dictionary_id,
                registered.version,
                registered.content_digest(),
            )
            self.assertEqual(resolved.dictionary, registered)
            self.assertIsNone(resolved.error)

            unavailable = resolve_dictionary_reference(
                store,
                registered.dictionary_id,
                registered.version,
                "0" * 64,
            )
            self.assertIsNone(unavailable.dictionary)
            self.assertIn("unavailable", unavailable.error or "")


if __name__ == "__main__":
    unittest.main()
