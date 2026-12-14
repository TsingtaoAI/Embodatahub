"""Contract tests for legacy quality findings to v1 audit event conversion."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[3]
PACKAGES = REPO_ROOT / "robot-data-studio" / "packages"
sys.path.insert(0, str(PACKAGES))

from robot_data_studio.audit import events, taxonomy  # noqa: E402

# Load the adapter by path so the test does not import producer packages or pydantic.
_SPEC = importlib.util.spec_from_file_location(
    "quality_audit_adapter", PACKAGES / "robot_data_studio" / "quality" / "audit_adapter.py"
)
assert _SPEC is not None and _SPEC.loader is not None
adapter = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = adapter
_SPEC.loader.exec_module(adapter)


def _producer(name: str = "quality-adapter") -> events.EventProducer:
    return events.EventProducer(kind="deterministic", name=name, version="1.0")


def _context(stage_id: str = "sudden_change", **overrides: object) -> adapter.EventContext:
    values: dict[str, object] = {
        "project_id": "project-1",
        "run_id": "run-1",
        "dataset_id": "dataset-1",
        "stage_id": stage_id,
        "episode_id": "episode-1",
    }
    values.update(overrides)
    return adapter.EventContext(**values)  # type: ignore[arg-type]


class AuditAdapterTests(unittest.TestCase):
    def test_canonical_finding_uses_registry_and_injected_evidence(self) -> None:
        source = SimpleNamespace(
            code="extreme_value",
            severity="info",
            message="state value outside configured range",
        )
        frame = events.FrameEvidence(camera="main", frame=12, timestamp_seconds=1.5)

        converted = adapter.finding_to_event(
            source,
            _context(stage_id="extreme_value"),
            evidence=[frame],
            producer=_producer("extreme-value-check"),
            confidence=0.7,
        )

        self.assertIsInstance(converted.event, events.AuditEvent)
        event = converted.event
        self.assertEqual(event.code, "extreme_value")
        self.assertIs(event.category, taxonomy.EventCategory.DATA_QUALITY)
        self.assertIs(event.severity, taxonomy.EventSeverity.WARN)
        self.assertEqual(event.evidence, (frame,))
        self.assertEqual(event.confidence, 0.7)
        self.assertEqual(event.limitation, "none")
        self.assertEqual(event.detail_target.episode_id, "episode-1")
        self.assertEqual(converted.original["code"], "extreme_value")
        self.assertEqual(converted.original["severity"], "info")

    def test_legacy_aliases_emit_canonical_event_and_retain_original(self) -> None:
        aliases = {
            "time_sync": "state_action_alignment",
            "sudden_change": "action_jump",
        }
        for alias, canonical in aliases.items():
            with self.subTest(alias=alias):
                source = SimpleNamespace(code=alias, severity="critical", message="legacy finding")
                converted = adapter.finding_to_event(
                    source,
                    _context(),
                    evidence=[events.IntervalEvidence(0.5, 1.5, signal="observation.state")],
                    producer=_producer("legacy-reader"),
                    confidence=0.6,
                )
                self.assertIsInstance(converted.event, events.AuditEvent)
                event = converted.event
                self.assertEqual(event.code, canonical)
                entry = taxonomy.entry_for(canonical)
                self.assertIs(event.category, entry.category)
                self.assertIs(event.severity, entry.severity)
                self.assertEqual(converted.original["code"], alias)
                self.assertTrue(
                    any(alias in note and canonical in note for note in converted.notes),
                    converted.notes,
                )

    def test_status_only_code_is_legacy_view_without_missing_fields(self) -> None:
        source = SimpleNamespace(code="video_missing", severity="warn", message="no video")
        converted = adapter.finding_to_event(source, _context())

        self.assertIsInstance(converted.event, events.LegacyView)
        view = converted.event
        self.assertEqual(view.view, "legacy")
        self.assertIs(view.taxonomy_status, taxonomy.TaxonomyStatus.STATUS_ONLY)
        self.assertEqual(view.missing_fields, ())
        self.assertEqual(view.original["code"], "video_missing")

    def test_unknown_code_is_legacy_unclassified(self) -> None:
        source = SimpleNamespace(code="future_check", severity="warn", message="unknown")
        converted = adapter.finding_to_event(
            source,
            _context(),
            evidence=[events.FrameEvidence("main", 1)],
            producer=_producer(),
            confidence=0.5,
        )

        self.assertIsInstance(converted.event, events.LegacyView)
        self.assertIs(
            converted.event.taxonomy_status, taxonomy.TaxonomyStatus.LEGACY_UNCLASSIFIED
        )
        self.assertEqual(converted.original["code"], "future_check")

        arbitrary_low = adapter.finding_to_event(
            SimpleNamespace(code="low_bogus", severity="warn", message="bad"),
            _context(),
            evidence=[events.FrameEvidence("main", 1)],
            producer=_producer(),
            confidence=0.5,
        )
        self.assertIsInstance(arbitrary_low.event, events.LegacyView)
        self.assertTrue(any("low_*" in note for note in arbitrary_low.notes), arbitrary_low.notes)

    def test_visual_incident_emits_freeze_with_frame_interval_and_measurement(self) -> None:
        incident = SimpleNamespace(
            id="incident-1",
            camera="cam_front",
            issue="freeze",
            start_frame=10,
            end_frame=20,
            start_timestamp=1.0,
            end_timestamp=3.0,
            sample_count=5,
            worst_value=0.01,
            threshold=0.05,
            representative_frames=[],
        )

        converted = adapter.incident_to_events(
            incident, _context(stage_id="visual_quality"), producer=_producer("visual-check")
        )

        self.assertEqual(len(converted), 1)
        event = converted[0].event
        self.assertIsInstance(event, events.AuditEvent)
        self.assertEqual(event.code, "freeze")
        self.assertIs(event.severity, taxonomy.EventSeverity.ERROR)
        self.assertIs(event.category, taxonomy.EventCategory.RECORDING_FAULT)
        self.assertEqual(event.start_seconds, 1.0)
        self.assertEqual(event.end_seconds, 3.0)

        frames = [item for item in event.evidence if isinstance(item, events.FrameEvidence)]
        intervals = [item for item in event.evidence if isinstance(item, events.IntervalEvidence)]
        measurements = [
            item for item in event.evidence if isinstance(item, events.MeasurementEvidence)
        ]
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].camera, "cam_front")
        self.assertEqual(frames[0].frame, 10)
        self.assertEqual(frames[0].timestamp_seconds, 1.0)
        self.assertEqual(len(intervals), 1)
        self.assertEqual((intervals[0].start_seconds, intervals[0].end_seconds), (1.0, 3.0))
        self.assertEqual(intervals[0].camera, "cam_front")
        self.assertEqual(len(measurements), 1)
        self.assertEqual(measurements[0].value, 0.01)
        self.assertEqual(measurements[0].threshold, 0.05)
        self.assertEqual(converted[0].original["issue"], "freeze")

    def test_video_finding_uses_video_camera_and_time_evidence(self) -> None:
        finding = SimpleNamespace(
            code="blur",
            severity="warn",
            message="blurred frames",
            start_seconds=2.0,
            end_seconds=4.0,
            frame=7,
        )

        converted = adapter.video_finding_to_event(
            finding, _context(stage_id="visual_quality"), producer=_producer("video-inspection")
        )

        self.assertIsInstance(converted.event, events.AuditEvent)
        event = converted.event
        self.assertEqual(event.code, "blur")
        self.assertEqual(event.start_seconds, 2.0)
        self.assertEqual(event.end_seconds, 4.0)
        frames = [item for item in event.evidence if isinstance(item, events.FrameEvidence)]
        intervals = [item for item in event.evidence if isinstance(item, events.IntervalEvidence)]
        self.assertEqual((frames[0].camera, frames[0].frame), ("video", 7))
        self.assertEqual(
            (intervals[0].camera, intervals[0].start_seconds, intervals[0].end_seconds),
            ("video", 2.0, 4.0),
        )

    def test_finding_without_location_is_legacy_with_evidence_missing(self) -> None:
        source = SimpleNamespace(code="action_jump", severity="warn", message="no location")
        converted = adapter.finding_to_event(
            source,
            _context(),
            producer=_producer(),
            confidence=0.5,
        )

        self.assertIsInstance(converted.event, events.LegacyView)
        self.assertIn("evidence", converted.event.missing_fields)
        self.assertTrue(
            any("location" in note.lower() for note in converted.notes), converted.notes
        )
        self.assertEqual(converted.original["message"], "no location")

    def test_filter_detail_mapping_covers_all_stages(self) -> None:
        stages = (
            "visual_quality",
            "sudden_change",
            "state_action_alignment",
            "extreme_value",
            "kinematic_consistency",
            "orientation_alignment",
            "metadata_completeness",
            "multimodal_alignment",
        )
        for stage in stages:
            with self.subTest(stage=stage):
                detail = SimpleNamespace(
                    stage_id=stage,
                    episode_index=1,
                    title=stage,
                    status="review",
                    series={},
                    thresholds={},
                    table_rows=[],
                    parameters={},
                    findings=[],
                    skipped_reason=None,
                    visual_quality=None,
                )
                results = adapter.filter_detail_to_events(
                    detail, _context(stage_id=stage), producer=_producer()
                )
                self.assertIsInstance(results, tuple)

        visual_detail = SimpleNamespace(
            stage_id="visual_quality",
            episode_index=1,
            findings=[SimpleNamespace(code="visual_quality", severity="warn", message="summary")],
            table_rows=[],
            visual_quality=SimpleNamespace(
                incidents=[
                    SimpleNamespace(
                        id="i-freeze",
                        camera="cam_front",
                        issue="freeze",
                        start_frame=3,
                        end_frame=6,
                        start_timestamp=0.5,
                        end_timestamp=1.5,
                        sample_count=4,
                        worst_value="n/a",
                        threshold="n/a",
                        representative_frames=[],
                    )
                ]
            ),
        )
        visual_results = adapter.filter_detail_to_events(
            visual_detail, _context(stage_id="visual_quality"), producer=_producer()
        )
        visual_events = [item for item in visual_results if isinstance(item.event, events.AuditEvent)]
        self.assertEqual([event.event.code for event in visual_events], ["freeze"])
        self.assertEqual(visual_events[0].event.detail_target.stage_id, "visual_quality")

        metadata_detail = SimpleNamespace(
            stage_id="metadata_completeness",
            episode_index=1,
            findings=[
                SimpleNamespace(
                    code="metadata_completeness",
                    severity="warn",
                    message="metadata incomplete",
                ),
                SimpleNamespace(
                    code="task_description_missing",
                    severity="warn",
                    message="no task description",
                ),
            ],
            table_rows=[
                {
                    "signal": "metadata.task_description",
                    "start": 0.0,
                    "end": 1.0,
                    "issue": "metadata_completeness",
                },
                {"check": "task_description", "scope": "episode", "status": "warning"},
            ],
            visual_quality=None,
        )
        metadata_results = adapter.filter_detail_to_events(
            metadata_detail, _context(stage_id="metadata_completeness"), producer=_producer()
        )
        metadata_events = [
            item for item in metadata_results if isinstance(item.event, events.AuditEvent)
        ]
        metadata_views = [
            item for item in metadata_results if isinstance(item.event, events.LegacyView)
        ]
        self.assertEqual(len(metadata_events), 1)
        self.assertEqual(metadata_events[0].event.code, "metadata_completeness")
        self.assertEqual(metadata_events[0].event.detail_target.stage_id, "metadata_completeness")
        self.assertTrue(metadata_views)
        self.assertTrue(
            any("evidence" in item.event.missing_fields for item in metadata_views),
            [item.event.missing_fields for item in metadata_views],
        )


class DocxMappingTests(unittest.TestCase):
    """Spec 2.6: DOCX 3.1 legacy findings map to v1 without inventing fields."""

    def test_type_maps_to_category_and_fields_map_to_v1(self) -> None:
        finding = {
            "code": "task_description_missing",
            "type": "instruction_mismatch",
            "start_ts": 1.0,
            "end_ts": 2.5,
            "source": "vlm",
            "model": "gpt-4o",
            "prompt_version": "v3",
            "producer_name": "task-checker",
            "producer_version": "2.0",
            "summary": "missing task description",
            "evidence": [{"kind": "frame", "ts": 1.5, "uri": "cam/x.jpg"}],
        }
        converted = adapter.docx_finding_to_event(
            finding, _context(stage_id="metadata_completeness"), model_version="2024-08"
        )
        self.assertIsInstance(converted.event, events.AuditEvent)
        event = converted.event
        self.assertEqual(event.code, "task_description_missing")
        self.assertIs(event.category, taxonomy.EventCategory.INSTRUCTION_PROBLEM)
        self.assertEqual((event.start_seconds, event.end_seconds), (1.0, 2.5))
        self.assertEqual(event.producer.kind, "vlm")
        self.assertEqual(event.producer.name, "task-checker")
        self.assertEqual(event.producer.version, "2.0")
        self.assertEqual(event.producer.model_name, "gpt-4o")
        self.assertEqual(event.producer.model_version, "2024-08")
        self.assertEqual(event.producer.prompt_version, "v3")
        self.assertEqual(len(event.evidence), 1)
        evidence = event.evidence[0]
        self.assertIsInstance(evidence, events.ArtifactEvidence)
        self.assertEqual(evidence.artifact_ref, "cam/x.jpg")
        self.assertEqual(evidence.timestamp_seconds, 1.5)
        # A consistent category needs no note; the event category matches the DOCX type.
        self.assertFalse(any("category" in note for note in converted.notes))

    def test_type_conflicting_with_registry_category_is_legacy_view(self) -> None:
        finding = {
            "code": "blur",
            "type": "instruction_mismatch",
            "source": "deterministic",
            "producer_name": "checker",
            "producer_version": "1.0",
            "evidence": [{"kind": "frame", "ts": 1.0, "uri": "cam/x.jpg"}],
        }
        converted = adapter.docx_finding_to_event(finding, _context())
        self.assertIsInstance(converted.event, events.LegacyView)
        self.assertIn("type", converted.event.missing_fields)
        self.assertTrue(any("refusing to publish" in note for note in converted.notes))

    def test_signal_evidence_maps_field_and_range_to_interval(self) -> None:
        finding = {
            "code": "action_jump",
            "source": "deterministic",
            "producer_name": "checker",
            "producer_version": "1.0",
            "evidence": [{"kind": "signal", "field": "joint_0", "range": [2.0, 3.0]}],
        }
        converted = adapter.docx_finding_to_event(finding, _context())
        self.assertIsInstance(converted.event, events.AuditEvent)
        event = converted.event
        self.assertEqual(len(event.evidence), 1)
        evidence = event.evidence[0]
        self.assertIsInstance(evidence, events.IntervalEvidence)
        self.assertEqual(evidence.signal, "joint_0")
        self.assertEqual((evidence.start_seconds, evidence.end_seconds), (2.0, 3.0))

    def test_missing_producer_identity_is_legacy_view(self) -> None:
        finding = {
            "code": "blur",
            "source": "deterministic",
            "evidence": [{"kind": "frame", "ts": 1.0, "uri": "cam/x.jpg"}],
        }
        converted = adapter.docx_finding_to_event(finding, _context())
        self.assertIsInstance(converted.event, events.LegacyView)
        self.assertIn("producer", converted.event.missing_fields)
        self.assertTrue(any("producer_name" in note for note in converted.notes))

    def test_type_without_canonical_code_is_legacy_view(self) -> None:
        finding = {
            "type": "instruction_mismatch",
            "source": "deterministic",
            "producer_name": "checker",
            "producer_version": "1.0",
            "evidence": [{"kind": "frame", "ts": 1.0, "uri": "cam/x.jpg"}],
        }
        converted = adapter.docx_finding_to_event(finding, _context())
        self.assertIsInstance(converted.event, events.LegacyView)
        self.assertIn("code", converted.event.missing_fields)

    def test_vlm_without_injected_model_version_is_legacy_view(self) -> None:
        finding = {
            "code": "blur",
            "type": "recording_fault",
            "source": "vlm",
            "model": "gpt-4o",
            "prompt_version": "v3",
            "producer_name": "checker",
            "producer_version": "1.0",
            "evidence": [{"kind": "frame", "ts": 1.0, "uri": "cam/x.jpg"}],
        }
        converted = adapter.docx_finding_to_event(finding, _context())
        self.assertIsInstance(converted.event, events.LegacyView)
        self.assertIn("producer", converted.event.missing_fields)
        self.assertTrue(any("model_version" in note for note in converted.notes))


if __name__ == "__main__":
    unittest.main()
