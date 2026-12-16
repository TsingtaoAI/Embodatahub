from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from robot_data_studio.audit import events
from robot_data_studio.identity import Actor
from robot_data_studio.labeling.store import TimelinePackageStore
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeSummary
from robot_data_studio.projects.labeling_service import LabelingBoundaryService
from robot_data_studio.projects.models import Project
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.artifact_reader import read_filter_summary
from robot_data_studio.quality.audit_adapter import ConvertedFinding
from robot_data_studio.quality.models import (
    EpisodeDecisionRequest,
    EpisodeReview,
    StageDecision,
    VlmSettings,
)
from robot_data_studio.quality.review_trace import (
    build_basis_event_index,
    build_review_trace_parts,
    finding_matches_episode,
)


def _filter_finding(code: str, *, producer: dict | None = None, episode_id="ep-0") -> dict:
    return {
        "code": code,
        "severity": "warn",
        "message": f"finding {code}",
        "episode_id": episode_id,
        "stage_id": "state_action_alignment",
        "created_at": "2026-01-01T00:00:00Z",
        "confidence": 0.9,
        "producer": producer
        or {"kind": "deterministic", "name": "quality-checker", "version": "1.0"},
        "evidence": [
            {
                "kind": "interval",
                "start_seconds": 1.0,
                "end_seconds": 2.5,
                "signal": "observation.state",
            }
        ],
    }


def _filter_findings(*findings: dict) -> list[ConvertedFinding]:
    return read_filter_summary(
        {"episodes": [{"episode_index": 0, "critical_findings": list(findings)}]},
        project_id="proj-1",
        run_id="run-1",
        dataset_id="proj-1",
    )


def _cleaning_finding(*, producer: dict | None = None, episode_index: int = 0) -> dict:
    return {
        "code": "extreme_value",
        "severity": "warn",
        "message": "finding extreme_value",
        "episode_index": episode_index,
        "stage_id": "extreme_value",
        "created_at": "2026-01-01T00:00:00Z",
        "producer": producer
        or {"kind": "deterministic", "name": "quality-checker", "version": "1.0"},
        "evidence": [
            {"kind": "interval", "start_seconds": 0.5, "end_seconds": 1.5, "signal": "action"}
        ],
    }


def _assert_audit_events(findings: list[ConvertedFinding]) -> list[events.AuditEvent]:
    result = []
    for finding in findings:
        assert isinstance(finding.event, events.AuditEvent)
        result.append(finding.event)
    return result


def test_legacy_review_payload_decodes_with_explicit_empty_trace() -> None:
    review = EpisodeReview.model_validate(
        {
            "verification": {
                "action": "verify",
                "actor": {"uuid": "u1", "anonymous": False},
                "at": "2026-01-01T00:00:00Z",
                "note": "looked",
            }
        }
    )
    decision = review.verification
    assert decision is not None
    assert decision.basis_event_ids == []
    assert decision.basis_events == []
    assert decision.producer_snapshots == []
    assert decision.vlm_snapshot is None
    assert decision.effective_status is None
    assert decision.gate_denial_reasons == []
    assert EpisodeReview().stage == "pending"
    assert StageDecision.model_validate(
        {"action": "verify", "actor": {"anonymous": True}, "at": "2026-01-01T00:00:00Z"}
    ).basis_event_ids == []


def test_build_parts_captures_cited_producers_timeline_and_stored_vlm() -> None:
    producer = {
        "kind": "vlm",
        "name": "vlm-task-success",
        "version": "2.0",
        "model_name": "gpt-4o-mini",
        "model_version": "2026-01",
        "prompt_version": "prompt-v3",
    }
    findings = _assert_audit_events(
        _filter_findings(
            _filter_finding("state_action_alignment"),
            _filter_finding("bad_frame", producer=producer),
        )
    )
    finding_list = _filter_findings(
        _filter_finding("state_action_alignment"),
        _filter_finding("bad_frame", producer=producer),
    )
    ids = [findings[0].event_id, findings[1].event_id]
    prompt = "Evaluate the episode."
    parts = build_review_trace_parts(
        basis_event_ids=ids,
        findings=finding_list,
        project_id="proj-1",
        episode_index=0,
        vlm_config=VlmSettings(
            enabled=True,
            provider="OpenAI",
            model="gpt-4o-mini",
            model_version=None,
            prompt=prompt,
        ),
        timeline_producer={
            "source": "label_timeline",
            "kind": "model",
            "name": "timeline-vlm",
            "version": "timeline-v1",
            "model_name": "gpt-4o",
            "model_version": "2026-02",
            "prompt_version": "tl-prompt",
        },
    )
    assert list(parts.basis_event_ids) == ids
    assert [event.event_id for event in parts.basis_events] == ids
    deterministic, vlm = parts.basis_events
    assert deterministic.producer.model_name is None
    assert deterministic.producer.model_version is None
    assert deterministic.producer.prompt_version is None
    assert vlm.producer.kind == "vlm"
    assert vlm.producer.model_name == "gpt-4o-mini"
    assert vlm.producer.model_version == "2026-01"
    assert vlm.producer.prompt_version == "prompt-v3"
    assert [snapshot.source for snapshot in parts.producer_snapshots] == [
        "audit_event",
        "audit_event",
        "label_timeline",
    ]
    assert parts.producer_snapshots[2].version == "timeline-v1"
    assert parts.producer_snapshots[2].model_name == "gpt-4o"
    assert parts.vlm_snapshot is not None
    assert parts.vlm_snapshot.model == "gpt-4o-mini"
    assert parts.vlm_snapshot.model_version is None
    assert parts.vlm_snapshot.prompt_version == (
        "sha256:" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    )


def test_vlm_snapshot_absent_when_disabled_or_missing() -> None:
    findings = _filter_findings(_filter_finding("state_action_alignment"))
    parts = build_review_trace_parts(
        basis_event_ids=None,
        findings=findings,
        project_id="proj-1",
        episode_index=0,
        vlm_config=VlmSettings(enabled=False),
    )
    assert parts.basis_events == ()
    assert parts.producer_snapshots == ()
    assert parts.vlm_snapshot is None

    no_producer = build_review_trace_parts(
        basis_event_ids=None,
        findings=findings,
        project_id="proj-1",
        episode_index=0,
        vlm_config=None,
        timeline_producer=None,
    )
    assert no_producer.vlm_snapshot is None


def test_invalid_duplicate_blank_unknown_and_legacy_citations_are_rejected() -> None:
    findings = _filter_findings(_filter_finding("state_action_alignment"))
    event_id = _assert_audit_events(findings)[0].event_id
    with pytest.raises(ValueError, match="duplicate"):
        build_review_trace_parts(
            basis_event_ids=[event_id, event_id],
            findings=findings,
            project_id="proj-1",
            episode_index=0,
            vlm_config=None,
        )
    with pytest.raises(ValueError, match="non-empty"):
        build_review_trace_parts(
            basis_event_ids=[""],
            findings=findings,
            project_id="proj-1",
            episode_index=0,
            vlm_config=None,
        )
    with pytest.raises(ValueError, match="not a current v1"):
        build_review_trace_parts(
            basis_event_ids=["missing-event"],
            findings=findings,
            project_id="proj-1",
            episode_index=0,
            vlm_config=None,
        )

    legacy = read_filter_summary(
        {
            "episodes": [
                {
                    "episode_index": 0,
                    "critical_findings": [
                        {
                            "type": "mystery",
                            "episode_index": 0,
                            "message": "unknown legacy finding",
                        }
                    ],
                }
            ]
        },
        project_id="proj-1",
        run_id="run-1",
        dataset_id="proj-1",
    )
    assert isinstance(legacy[0].event, events.LegacyView)
    with pytest.raises(ValueError, match="not a current v1"):
        build_review_trace_parts(
            basis_event_ids=["legacy-view"],
            findings=legacy,
            project_id="proj-1",
            episode_index=0,
            vlm_config=None,
        )


def test_foreign_episode_and_conflicting_duplicate_ids_are_not_citable() -> None:
    finding_0 = _filter_findings(_filter_finding("state_action_alignment", episode_id="ep-0"))[0]
    finding_1 = _filter_findings(_filter_finding("state_action_alignment", episode_id="ep-1"))[0]
    event_0 = finding_0.event
    event_1 = finding_1.event
    assert isinstance(event_0, events.AuditEvent)
    assert isinstance(event_1, events.AuditEvent)
    with pytest.raises(ValueError, match="not a current v1"):
        build_review_trace_parts(
            basis_event_ids=[event_1.event_id],
            findings=[finding_0, finding_1],
            project_id="proj-1",
            episode_index=0,
            vlm_config=None,
        )
    conflicting = ConvertedFinding(
        event=events.AuditEvent(
            **{**event_0.__dict__, "summary": "different body"},
        ),
        original=dict(finding_0.original),
    )
    with pytest.raises(ValueError, match="conflicting duplicate"):
        build_basis_event_index("proj-1", 0, [finding_0, conflicting])


def test_dataset_scope_event_matches_episode_but_foreign_dataset_does_not() -> None:
    base = _assert_audit_events(_filter_findings(_filter_finding("state_action_alignment")))[0]
    dataset_event = events.AuditEvent(
        **{**base.__dict__, "scope": "dataset", "episode_id": None}
    )
    dataset_finding = ConvertedFinding(event=dataset_event, original={})
    assert finding_matches_episode(dataset_finding, "proj-1", 0) is True
    foreign = events.AuditEvent(
        **{**dataset_event.__dict__, "dataset_id": "other-project"}
    )
    assert finding_matches_episode(
        ConvertedFinding(event=foreign, original={}), "proj-1", 0
    ) is False


class _Reader:
    def __init__(self) -> None:
        self.root = Path("/tmp/review-trace-dataset")

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        episodes = [
            EpisodeSummary(
                episode_index=index,
                length=10,
                duration_seconds=1.0,
                tasks=["pick"],
                data_file=f"episode_{index}.parquet",
                video_files={},
                video_start_seconds={},
                video_end_seconds={},
            )
            for index in range(2)
        ]
        return episodes[:limit] if limit else episodes

    def episode(self, index: int) -> EpisodeSummary:
        if index < 0 or index >= 2:
            raise KeyError(f"Episode {index} not found")
        return self.list_episodes()[index]

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="act_hdf5",
            version="1.0",
            robot_type="unknown",
            total_episodes=2,
            total_frames=20,
            fps=10.0,
            video_keys=[],
            scalar_keys=["action"],
            features={},
        )


def _service(tmp_path: Path) -> ProjectService:
    service = ProjectService(tmp_path)
    reader = _Reader()
    project = Project(id="proj-1", dataset=reader.metadata())
    service.project_artifact_dir(project.id).mkdir(parents=True, exist_ok=True)
    service._projects[project.id] = (project, reader)  # type: ignore[assignment]
    return service


def test_service_merges_filter_and_cleaning_findings_for_selected_episode(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service._filter_summary_store("proj-1").write_text(
        json.dumps(
            {
                "episodes": [
                    {
                        "episode_index": 0,
                        "critical_findings": [
                            _filter_finding("state_action_alignment", episode_id="ep-0")
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    cleaning_path = service._cleaning_store("proj-1").path
    cleaning_path.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "episode_index": 0,
                        "findings": [_cleaning_finding(episode_index=0)],
                    },
                    {
                        "episode_index": 1,
                        "findings": [_cleaning_finding(episode_index=1)],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    episode_0 = _assert_audit_events(service.episode_normalized_events("proj-1", 0))
    episode_1 = _assert_audit_events(service.episode_normalized_events("proj-1", 1))
    assert {event.code for event in episode_0} == {"state_action_alignment", "extreme_value"}
    assert {event.code for event in episode_1} == {"extreme_value"}
    assert episode_0[0].event_id == service.episode_normalized_events("proj-1", 0)[0].event.event_id

    cleaning_path.unlink()
    filtered = _assert_audit_events(service.episode_normalized_events("proj-1", 0))
    assert [event.code for event in filtered] == ["state_action_alignment"]


REVIEWER = Actor(
    uuid="u-1",
    name="Reviewer",
    email="reviewer@example.com",
    role="USER",
    anonymous=False,
)


def _seed_decision_state(
    service: ProjectService,
    *,
    vlm_enabled: bool = True,
    legacy_review: dict | None = None,
) -> None:
    service._filter_summary_store("proj-1").write_text(
        json.dumps(
            {
                "episodes": [
                    {
                        "episode_index": 0,
                        "critical_findings": [
                            _filter_finding("state_action_alignment", episode_id="ep-0")
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    vlm_config = {
        "enabled": vlm_enabled,
        "provider": "OpenAI",
        "model": "gpt-4o-mini",
        "model_version": "2026-01",
        "prompt": "Judge success.",
    }
    results = []
    for index in (0, 1):
        result = {
            "episode_index": index,
            "score": 0.5,
            "status": "review",
            "source": "auto",
            "per_attribute_scores": {},
            "findings": [_cleaning_finding(episode_index=index)],
            "updated_at": "2026-01-01T00:00:00Z",
        }
        if legacy_review is not None and index == 0:
            result["review"] = legacy_review
        results.append(result)
    service._cleaning_store("proj-1").path.write_text(
        json.dumps(
            {
                "total": 2,
                "passed_count": 0,
                "review_count": 2,
                "excluded_count": 0,
                "unscored_count": 0,
                "results": results,
                "config": {"overwrite_manual": False, "vlm": vlm_config},
                "scorer_version": service._scorer.scorer_version,
            }
        ),
        encoding="utf-8",
    )


def test_decision_captures_basis_snapshots_versions_and_effective_status(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    _seed_decision_state(service)
    events_for_episode = _assert_audit_events(service.episode_normalized_events("proj-1", 0))
    ids = [event.event_id for event in events_for_episode]
    assert len(ids) == 2

    updated = service.update_episode_decision(
        "proj-1",
        0,
        EpisodeDecisionRequest(action="verify", note="checked", basis_event_ids=ids),
        REVIEWER,
        timeline_producer={
            "source": "label_timeline",
            "kind": "model",
            "name": "timeline-vlm",
            "version": "tl-v1",
            "model_name": "gpt-4o",
            "model_version": "2026-02",
            "prompt_version": "tl-prompt",
        },
    )

    assert updated.review is not None
    decision = updated.review.verification
    assert decision is not None
    assert decision.actor == REVIEWER
    assert decision.basis_event_ids == ids
    assert [event.event_id for event in decision.basis_events] == ids
    assert decision.effective_status == "review"
    assert decision.gate_denial_reasons == []
    assert decision.vlm_snapshot is not None
    assert decision.vlm_snapshot.model == "gpt-4o-mini"
    assert decision.vlm_snapshot.model_version == "2026-01"
    assert decision.vlm_snapshot.prompt_version == (
        "sha256:" + hashlib.sha256(b"Judge success.").hexdigest()
    )
    assert [snapshot.source for snapshot in decision.producer_snapshots] == [
        "audit_event",
        "label_timeline",
    ]
    timeline_snapshot = decision.producer_snapshots[-1]
    assert timeline_snapshot.name == "timeline-vlm"
    assert timeline_snapshot.version == "tl-v1"


def test_invalid_decision_citation_does_not_mutate_state(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed_decision_state(service)

    with pytest.raises(ValueError, match="not a current v1"):
        service.update_episode_decision(
            "proj-1",
            0,
            EpisodeDecisionRequest(action="verify", basis_event_ids=["missing-id"]),
            REVIEWER,
        )

    unchanged = next(
        result
        for result in service.cleaning_summary("proj-1").results
        if result.episode_index == 0
    )
    assert unchanged.status == "review"
    assert unchanged.source == "auto"
    assert unchanged.review is None
    assert unchanged.review_note is None


def test_legacy_review_record_reads_with_unrecorded_trace_and_survives_approval(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    _seed_decision_state(
        service,
        vlm_enabled=False,
        legacy_review={
            "verification": {
                "action": "verify",
                "actor": {"uuid": "old", "anonymous": False},
                "at": "2026-01-01T00:00:00Z",
                "note": "old verification",
            }
        },
    )
    legacy = next(
        result
        for result in service.cleaning_summary("proj-1").results
        if result.episode_index == 0
    )
    assert legacy.review is not None
    assert legacy.review.verification is not None
    assert legacy.review.verification.effective_status is None

    updated = service.update_episode_decision(
        "proj-1",
        0,
        EpisodeDecisionRequest(action="approve", note="ok"),
        REVIEWER,
    )
    assert updated.review is not None
    assert updated.review.verification is not None
    assert updated.review.verification.basis_event_ids == []
    assert updated.review.verification.effective_status is None
    assert updated.review.approval is not None
    assert updated.review.approval.effective_status == "review"
    assert updated.review.approval.gate_denial_reasons
    assert updated.review.approval.vlm_snapshot is None
    assert "passed gate denied" in (updated.review_note or "")


def test_request_supplied_version_fields_cannot_forge_snapshots(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed_decision_state(service)
    event_id = _assert_audit_events(service.episode_normalized_events("proj-1", 0))[0].event_id

    request = EpisodeDecisionRequest.model_validate(
        {
            "action": "verify",
            "basis_event_ids": [event_id],
            "model_name": "forged-model",
            "model_version": "forged-version",
            "prompt_version": "forged-prompt",
            "vlm_snapshot": {"provider": "forged", "model": "forged"},
            "producer_snapshots": [{"source": "audit_event", "name": "forged"}],
        }
    )
    updated = service.update_episode_decision("proj-1", 0, request, REVIEWER)

    assert updated.review is not None
    decision = updated.review.verification
    assert decision is not None
    assert decision.vlm_snapshot is not None
    assert decision.vlm_snapshot.model == "gpt-4o-mini"
    assert decision.vlm_snapshot.prompt_version == (
        "sha256:" + hashlib.sha256(b"Judge success.").hexdigest()
    )
    forged_values = [
        value
        for snapshot in decision.producer_snapshots
        for value in snapshot.model_dump().values()
        if isinstance(value, str) and "forged" in value
    ]
    assert forged_values == []


def test_identical_producer_snapshots_are_deduplicated(tmp_path: Path) -> None:
    producer = {"kind": "deterministic", "name": "quality-checker", "version": "1.0"}
    findings = _filter_findings(
        _filter_finding("state_action_alignment", producer=producer),
        _filter_finding("bad_frame", producer=producer),
    )
    ids = [event.event_id for event in _assert_audit_events(findings)]

    parts = build_review_trace_parts(
        basis_event_ids=ids,
        findings=findings,
        project_id="proj-1",
        episode_index=0,
        vlm_config=None,
    )

    assert len(parts.basis_events) == 2
    assert len(parts.producer_snapshots) == 1
    assert parts.producer_snapshots[0].name == "quality-checker"
    assert parts.producer_snapshots[0].version == "1.0"


def test_corrupt_timeline_package_yields_no_producer_snapshot(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    store = TimelinePackageStore(root)
    episode_id = LabelingBoundaryService.episode_id("proj-1", 0)
    published = store.publish(
        {"episode_id": episode_id},
        producer_identity="timeline-vlm",
        producer_versions={
            "kind": "model",
            "version": "tl-v1",
            "declaration": {
                "name": "timeline-vlm",
                "kind": "model",
                "provenance": {
                    "model": "gpt-4o",
                    "model_version": "2026-02",
                    "prompt_version": "tl-prompt",
                },
            },
        },
        canonical_inputs=[],
        set_current=True,
    )
    boundary = LabelingBoundaryService(None, root)
    assert boundary.current_producer_snapshot("proj-1", 0) is not None

    (root / published.reference).write_text("{not-json", encoding="utf-8")

    assert boundary.current_producer_snapshot("proj-1", 0) is None
