from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from robot_data_studio.identity import Actor
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary
from robot_data_studio.projects.models import Project
from robot_data_studio.projects.provenance_boundary import persist_provenance_binding
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality import (
    ReviewTransitionError,
)
from robot_data_studio.quality.models import (
    CleaningConfig,
    EpisodeDecisionRequest,
    EpisodeQualityResult,
    EpisodeReview,
    QualityFinding,
    StageDecision,
)
from robot_data_studio.quality.store import build_summary

REVIEWER = Actor(uuid="u-1", name="核验员", email="reviewer@demo.com", role="USER", anonymous=False)
APPROVER = Actor(uuid="u-2", name="批准人", email="approver@demo.com", role="ADMIN", anonymous=False)

AT = datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc)


class FakeReader:
    """只要够 list_episodes / episode / metadata 用就行 —— 审核逻辑不碰帧数据。"""

    def __init__(self, episode_count: int = 2) -> None:
        self.root = Path("/tmp/review-dataset")
        self._episodes = [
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
            for index in range(episode_count)
        ]

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        return self._episodes[:limit] if limit else self._episodes

    def episode(self, index: int) -> EpisodeSummary:
        if index >= len(self._episodes):
            raise KeyError(f"Episode {index} not found")
        return self._episodes[index]

    def read_episode_frames(self, index: int, limit: int | None = None) -> list[EpisodeFrame]:
        # 重跑清洗会顺带跑一遍 filters, 那边是要读帧的 —— 给一段平直的轨迹即可。
        return [
            EpisodeFrame(
                frame_index=frame,
                timestamp=frame / 10,
                observation_state=[0.0] * 7,
                action=[0.0] * 7,
            )
            for frame in range(self._episodes[index].length)
        ]

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="act_hdf5",
            version="1.0",
            robot_type="unknown",
            total_episodes=len(self._episodes),
            total_frames=sum(item.length for item in self._episodes),
            fps=10.0,
            video_keys=[],
            scalar_keys=["action"],
            features={},
        )


def _service(tmp_path: Path, episode_count: int = 2, *, provenance: bool = True) -> ProjectService:
    service = ProjectService(tmp_path)
    reader = FakeReader(episode_count)
    project = Project(id="proj-1", dataset=reader.metadata())
    service.project_artifact_dir(project.id).mkdir(parents=True, exist_ok=True)
    service._projects[project.id] = (project, reader)  # type: ignore[assignment]
    if provenance:
        _bind_real_provenance(service)
    return service


def _bind_real_provenance(service: ProjectService) -> None:
    """落一份真机声明: 人工批准要放行成 passed, 门禁要求 real + recorded 信号。"""
    persist_provenance_binding(
        {
            "schema_version": "1.0",
            "asset_type": "dataset",
            "asset_id": "proj-1",
            "source": "real",
            "signals": [
                {"signal": "observation.state", "derivation": "recorded"},
                {"signal": "action", "derivation": "recorded"},
            ],
        },
        service.project_artifact_dir("proj-1") / "provenance",
    )


def _seed(service: ProjectService, statuses: dict[int, str]) -> None:
    """先落一份"已经跑过清洗"的状态, 否则 cleaning_summary 里全是 unscored。"""
    reader = service.reader("proj-1")
    episodes = reader.list_episodes()
    results = [
        EpisodeQualityResult(
            episode_index=index,
            score=0.9 if status == "passed" else 0.5,
            status=status,  # type: ignore[arg-type]
            source="auto",
            per_attribute_scores={},
            findings=[QualityFinding(code="extreme_value", severity="warn", message="spike")],
            updated_at=AT,
        )
        for index, status in statuses.items()
    ]
    summary = build_summary(episodes, results, CleaningConfig(), service._scorer.scorer_version)
    service._cleaning_store("proj-1").save(summary)


def test_verify_then_approve_records_both_actors(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})

    verified = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(action="verify"), REVIEWER
    )
    assert verified.review is not None
    assert verified.review.stage == "verified"
    assert verified.review.verification is not None
    assert verified.review.verification.actor.email == "reviewer@demo.com"
    # 核验不动 status: 它只是「我看过了」, 不是对数据的裁决。
    assert verified.status == "review"

    approved = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(action="approve", note="ok"), APPROVER
    )
    assert approved.review is not None
    assert approved.review.stage == "approved"
    assert approved.status == "passed"
    assert approved.review.approval is not None
    assert approved.review.approval.actor.email == "approver@demo.com"
    # 核验那一段必须还在, 否则「谁核验的」就丢了。
    assert approved.review.verification is not None
    assert approved.review.verification.actor.email == "reviewer@demo.com"


def test_approving_without_verifying_is_rejected(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})

    with pytest.raises(ReviewTransitionError):
        service.update_episode_decision(
            "proj-1", 0, EpisodeDecisionRequest(action="approve"), APPROVER
        )


def test_approval_without_provenance_cannot_reach_passed(tmp_path: Path) -> None:
    """没有 real + recorded 声明时, 人工批准也不得把数据标成 real-data passed。"""
    service = _service(tmp_path, provenance=False)
    _seed(service, {0: "review", 1: "review"})
    service.update_episode_decision("proj-1", 0, EpisodeDecisionRequest(action="verify"), REVIEWER)

    approved = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(action="approve", note="ok"), APPROVER
    )

    assert approved.status == "review"
    assert approved.review is not None
    # 被门禁拦下的是 status, 不是「谁批准了」: 裁决留痕必须还在。
    assert approved.review.approval is not None
    assert approved.review_note is not None
    assert "ok" in approved.review_note
    assert "passed gate denied" in approved.review_note
    assert "origin=real" in approved.review_note


def test_a_decided_episode_is_terminal(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})
    service.update_episode_decision("proj-1", 0, EpisodeDecisionRequest(action="verify"), REVIEWER)
    service.update_episode_decision("proj-1", 0, EpisodeDecisionRequest(action="approve"), APPROVER)

    # 终态不再接受任何动作: 要改就重跑, 而不是在同一集上反复盖章。
    for action in ("verify", "approve", "reject"):
        with pytest.raises(ReviewTransitionError):
            service.update_episode_decision(
                "proj-1", 0, EpisodeDecisionRequest(action=action), APPROVER  # type: ignore[arg-type]
            )


def test_rejecting_before_verification_is_marked_as_a_verification_rejection(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})

    rejected = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(action="reject", note="动作全错"), REVIEWER
    )

    assert rejected.status == "excluded"
    assert rejected.review is not None
    assert rejected.review.stage == "rejected"
    # 「核验时就被否」和「核验过了、批准时才否」是两回事, 留痕要分得清。
    assert rejected.review.rejected_at == "verification"


def test_rejecting_after_verification_is_marked_as_an_approval_rejection(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})
    service.update_episode_decision("proj-1", 0, EpisodeDecisionRequest(action="verify"), REVIEWER)

    rejected = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(action="reject"), APPROVER
    )

    assert rejected.review is not None
    assert rejected.review.rejected_at == "approval"
    assert rejected.review.verification is not None


def test_legacy_status_request_lands_in_the_manual_slot(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})

    updated = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(status="passed"), APPROVER
    )

    assert updated.status == "passed"
    assert updated.review is not None
    assert updated.review.stage == "approved"
    assert updated.review.manual is not None
    assert updated.review.manual.actor.email == "approver@demo.com"
    # 关键: 不替用户伪造一次核验 —— 老接口是跳过流程的直接裁决。
    assert updated.review.verification is None


def test_the_audit_trail_survives_a_rerun(tmp_path: Path) -> None:
    """重跑清洗会把 results 整个重建; 留痕只在老结果里, 漏搬就永久蒸发了。"""
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})
    service.update_episode_decision("proj-1", 0, EpisodeDecisionRequest(action="verify"), REVIEWER)
    service.update_episode_decision("proj-1", 0, EpisodeDecisionRequest(action="approve"), APPROVER)

    service.run_cleaning("proj-1", CleaningConfig(overwrite_manual=False))

    after = service.cleaning_summary("proj-1")
    result = next(item for item in after.results if item.episode_index == 0)
    assert result.status == "passed"
    assert result.source == "manual"
    assert result.review is not None
    assert result.review.stage == "approved"
    assert result.review.verification is not None
    assert result.review.verification.actor.email == "reviewer@demo.com"


def test_an_anonymous_operator_still_leaves_a_mark(tmp_path: Path) -> None:
    """认不出人也要落痕 —— 一次没有署名的裁决, 好过被拦下的裁决。"""
    service = _service(tmp_path)
    _seed(service, {0: "review", 1: "review"})

    updated = service.update_episode_decision(
        "proj-1", 0, EpisodeDecisionRequest(action="verify"), None
    )

    assert updated.review is not None
    assert updated.review.verification is not None
    assert updated.review.verification.actor.anonymous is True


def test_empty_review_is_pending() -> None:
    assert EpisodeReview().stage == "pending"
    assert EpisodeReview().rejected_at is None


def test_stage_derivation_prefers_the_furthest_slot() -> None:
    review = EpisodeReview(
        verification=StageDecision(action="verify", actor=REVIEWER, at=AT),
        approval=StageDecision(action="approve", actor=APPROVER, at=AT),
    )
    assert review.stage == "approved"

    # 批准槽里的驳压倒核验槽: 先核验过、最后被否 —— 结论是否掉的。
    overturned = EpisodeReview(
        verification=StageDecision(action="verify", actor=REVIEWER, at=AT),
        approval=StageDecision(action="reject", actor=APPROVER, at=AT),
    )
    assert overturned.stage == "rejected"
    assert overturned.rejected_at == "approval"
