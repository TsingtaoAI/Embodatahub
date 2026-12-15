"""Verify Python domain validators against the shared fixture manifest."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.audit import events, provenance, taxonomy  # noqa: E402

FIXTURES = REPO_ROOT / "contracts" / "audit-provenance" / "v1" / "fixtures"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))["fixtures"]


class AuditContractTests(unittest.TestCase):
    def validate(self, schema_name: str, document: object) -> object:
        if schema_name == "audit-event.schema.json":
            return events.parse_event_document(document)
        if schema_name == "asset-provenance.schema.json":
            return provenance.validate_asset_provenance(document)
        if schema_name == "mixed-export-audit.schema.json":
            return provenance.validate_mixed_export_audit(document)
        self.fail(f"unsupported schema {schema_name!r}")

    def test_manifest_fixtures_match_domain_validators(self) -> None:
        for name, entry in MANIFEST.items():
            with self.subTest(fixture=name):
                document = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
                try:
                    self.validate(entry["schema"], document)
                except ValueError as error:
                    accepted, detail = False, str(error)
                else:
                    accepted, detail = True, ""
                self.assertEqual(accepted, entry["expected"] == "accept", detail)

    def test_legacy_alias_and_status_only_classification(self) -> None:
        alias = taxonomy.classify_code("sudden_change")
        self.assertIs(alias.kind, taxonomy.CodeKind.LEGACY_ALIAS)
        self.assertEqual(alias.canonical_code, "action_jump")
        self.assertIs(alias.taxonomy_status, taxonomy.TaxonomyStatus.LEGACY_ALIAS)
        with self.assertRaises(ValueError):
            taxonomy.canonical_code_for("sudden_change")

        alias_view = events.build_legacy_view({"type": "sudden_change"}, ("evidence",))
        self.assertIs(alias_view.taxonomy_status, taxonomy.TaxonomyStatus.LEGACY_ALIAS)
        self.assertEqual(alias_view.original["type"], "sudden_change")
        self.assertEqual(alias_view.missing_fields, ("evidence",))

        status = taxonomy.classify_code("video_missing")
        self.assertIs(status.taxonomy_status, taxonomy.TaxonomyStatus.STATUS_ONLY)
        self.assertTrue(taxonomy.is_status_only("video_missing"))
        status_view = events.build_legacy_view({"code": "video_missing"}, ("evidence",))
        self.assertIs(status_view.taxonomy_status, taxonomy.TaxonomyStatus.STATUS_ONLY)
        self.assertEqual(status_view.missing_fields, ())

        category_alias = taxonomy.classify_code("instruction_mismatch")
        self.assertEqual(category_alias.category, taxonomy.EventCategory.INSTRUCTION_PROBLEM)
        self.assertIsNone(category_alias.canonical_code)
        with self.assertRaises(ValueError):
            taxonomy.canonical_code_for("temporal_drift")

    def test_deterministic_check_codes_are_registered(self) -> None:
        expected = {
            "camera_stream_swap": (
                taxonomy.EventCategory.RECORDING_FAULT,
                taxonomy.EventSeverity.WARN,
            ),
            "camera_stream_duplicate": (
                taxonomy.EventCategory.RECORDING_FAULT,
                taxonomy.EventSeverity.WARN,
            ),
            "video_speed_change": (
                taxonomy.EventCategory.RECORDING_FAULT,
                taxonomy.EventSeverity.WARN,
            ),
            "video_dropped_frames": (
                taxonomy.EventCategory.RECORDING_FAULT,
                taxonomy.EventSeverity.WARN,
            ),
            "video_repeated_frames": (
                taxonomy.EventCategory.RECORDING_FAULT,
                taxonomy.EventSeverity.WARN,
            ),
            "gripper_frozen": (
                taxonomy.EventCategory.DATA_QUALITY,
                taxonomy.EventSeverity.WARN,
            ),
            "field_unit_mismatch": (
                taxonomy.EventCategory.DATA_QUALITY,
                taxonomy.EventSeverity.WARN,
            ),
            "field_axis_mismatch": (
                taxonomy.EventCategory.DATA_QUALITY,
                taxonomy.EventSeverity.WARN,
            ),
            "extrinsic_mismatch": (
                taxonomy.EventCategory.DATA_QUALITY,
                taxonomy.EventSeverity.WARN,
            ),
            "field_metadata_missing": (
                taxonomy.EventCategory.DATA_QUALITY,
                taxonomy.EventSeverity.WARN,
            ),
            "instruction_language_mismatch": (
                taxonomy.EventCategory.INSTRUCTION_PROBLEM,
                taxonomy.EventSeverity.WARN,
            ),
            "instruction_task_mismatch": (
                taxonomy.EventCategory.INSTRUCTION_PROBLEM,
                taxonomy.EventSeverity.WARN,
            ),
            "instruction_conflict": (
                taxonomy.EventCategory.INSTRUCTION_PROBLEM,
                taxonomy.EventSeverity.WARN,
            ),
        }
        for code, (category, severity) in expected.items():
            with self.subTest(code=code):
                entry = taxonomy.entry_for(code)
                self.assertIs(entry.category, category)
                self.assertIs(entry.severity, severity)

        self.assertEqual(
            taxonomy.resolve_legacy_alias("temporal_low_frequency"),
            "temporal_coverage_insufficient",
        )
        self.assertEqual(
            taxonomy.resolve_legacy_alias("temporal_clock_drift"),
            "multimodal_alignment",
        )
        self.assertEqual(
            taxonomy.canonical_code_for_temporal_issue("timestamp_gap"),
            "temporal_timestamp_gap",
        )
        self.assertEqual(
            taxonomy.canonical_code_for_temporal_issue("clock_drift"),
            "multimodal_alignment",
        )
        with self.assertRaises(ValueError):
            taxonomy.canonical_code_for_temporal_issue("unknown_issue")
        with self.assertRaises(ValueError):
            taxonomy.canonical_code_for("temporal_low_frequency")
        with self.assertRaises(ValueError):
            taxonomy.canonical_code_for("camera_swapped")

    def test_event_factory_fills_registry_classification(self) -> None:
        producer = events.EventProducer("vlm", "blur-check", "1.0", "vlm-model", "2.0", "p1")
        target = events.DetailTarget("p", "r", "visual_quality", "ep-1")
        kwargs: dict[str, Any] = dict(
            event_id="e1",
            dataset_id="d1",
            scope="episode",
            summary="blurred",
            detail_target=target,
            evidence=[events.FrameEvidence("main", 3)],
            confidence=0.8,
            limitation="none",
            producer=producer,
            created_at="2026-12-14T00:00:00Z",
            episode_id="ep-1",
        )
        event = events.new_event(code="blur", **kwargs)
        self.assertEqual(event.category.value, "recording_fault")
        self.assertEqual(event.severity.value, "warn")
        with self.assertRaises(ValueError):
            events.new_event(code="sudden_change", **kwargs)

    def test_distilled_missing_evidence_rejected(self) -> None:
        signal = {
            "signal": "action",
            "derivation": "distilled",
            "producer": {"name": "action-teacher", "version": "1.3.0"},
            "teacher_dataset_refs": ["ds-teacher-001"],
            "calibration_refs": ["calibration/action-v2.json"],
            "human_review_status": "pending",
        }
        for field in ("teacher_dataset_refs", "calibration_refs", "human_review_status"):
            payload = copy.deepcopy(signal)
            del payload[field]
            with self.subTest(missing=field), self.assertRaises(ValueError) as raised:
                provenance.validate_signal(payload)
            self.assertIn(field, str(raised.exception))
        self.assertIs(
            provenance.validate_signal(signal).derivation,
            provenance.SignalDerivation.DISTILLED,
        )

    def test_origin_consistency_and_selection_digest(self) -> None:
        self.assertTrue(provenance.origin_consistent("mixed", ["real", "synthetic"]))
        self.assertFalse(provenance.origin_consistent("real", ["real", "synthetic"]))
        self.assertFalse(provenance.origin_consistent("real", ["real", "unclassified"]))
        self.assertTrue(provenance.origin_consistent("synthetic", ["synthetic"]))
        digest = provenance.selection_digest(
            episode_ids=["e2", "e1"],
            origins=["real", "synthetic"],
            provenance_hashes=["a" * 64, "b" * 64],
            destination="s3://exports/x",
        )
        self.assertEqual(len(digest), 64)
        reordered = provenance.selection_digest(
            episode_ids=["e1", "e2"],
            origins=["synthetic", "real"],
            provenance_hashes=["b" * 64, "a" * 64],
            destination="s3://exports/x",
        )
        self.assertEqual(digest, reordered)


if __name__ == "__main__":
    unittest.main()
