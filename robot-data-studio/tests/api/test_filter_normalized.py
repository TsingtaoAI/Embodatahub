"""Contract for serializing normalized v1 filter-summary findings for the API.

The HTTP route is a thin wrapper mapping ``service.filter_summary_normalized``
through ``converted_finding_to_dict``. This module pins the serialization, which
carries the contract semantics, and checks that the endpoint is registered. The
HTTP request path itself needs dataset sample fixtures for project creation and
is covered by the API smoke tests where those fixtures are available.
"""

from robot_data_studio.audit import events
from robot_data_studio.quality.audit_adapter import converted_finding_to_dict

from apps.api.main import create_app


def test_route_is_registered() -> None:
    """The normalized endpoint is wired onto the app without a request."""
    app = create_app(artifact_root="/tmp/rds-normalized-route-check")
    paths = app.openapi()["paths"]
    assert "/api/projects/{project_id}/filters/normalized" in paths


def test_converted_event_serializes_to_valid_v1_document() -> None:
    """An AuditEvent serializes to a v1 wire document that validates round-trip."""
    from robot_data_studio.quality.artifact_reader import read_filter_summary

    payload = {
        "episodes": [
            {
                "episode_index": 7,
                "critical_findings": [
                    {
                        "code": "state_action_alignment",
                        "severity": "warn",
                        "message": "state and action streams drifted",
                        "episode_id": "ep-7",
                        "stage_id": "state_action_alignment",
                        "created_at": "2026-01-01T00:00:00Z",
                        "confidence": 0.9,
                        "producer": {
                            "kind": "deterministic",
                            "name": "quality-checker",
                            "version": "1.0",
                        },
                        "evidence": [
                            {
                                "kind": "interval",
                                "start_seconds": 1.0,
                                "end_seconds": 2.5,
                                "signal": "observation.state",
                            }
                        ],
                    }
                ],
            }
        ]
    }
    findings = read_filter_summary(
        payload, project_id="p1", run_id="r1", dataset_id="d1"
    )
    assert len(findings) == 1

    serialized = converted_finding_to_dict(findings[0])

    assert set(serialized) == {"event", "original", "notes"}
    event = serialized["event"]
    assert event["schema_version"] == "1.0"
    assert event["code"] == "state_action_alignment"
    assert event["category"] == "recording_fault"
    assert event["detail_target"]["stage_id"] == "state_action_alignment"
    assert event["evidence"][0]["kind"] == "interval"
    assert event["evidence"][0]["signal"] == "observation.state"
    assert serialized["original"]["code"] == "state_action_alignment"
    assert isinstance(serialized["notes"], list)
    # The emitted document is a valid v1 event and round-trips without loss.
    original_event = findings[0].event
    assert isinstance(original_event, events.AuditEvent)
    assert events.parse_event_document(event) == original_event


def test_legacy_view_serializes_and_round_trips() -> None:
    """A legacy view serializes without rewriting original and validates back."""
    view = events.validate_legacy_view(
        {
            "view": "legacy",
            "original": {"type": "sudden_change", "unknown": "kept"},
            "taxonomy_status": "legacy-alias",
            "missing_fields": ["code", "evidence"],
        }
    )
    document = events.legacy_view_to_document(view)
    assert document["original"]["unknown"] == "kept"
    assert events.parse_event_document(document) == view
