"""Evidence-based multimodal alignment evaluation.

Alignment results are derived only from real, readable evidence supplied by the
dataset adapter, decoded video frames and an optional tactile evidence provider.
Missing or invalid evidence, uncached CLIP models and missing runtime
dependencies are reported explicitly and never replaced with default scores.
"""

from __future__ import annotations

import importlib.util
import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

from robot_data_studio.quality.cross_modal_alignment import (
    CrossModalAligner,
    CrossModalConfig,
    CrossModalResult,
)
from robot_data_studio.quality.filter_models import (
    FilterFinding,
    FilterSeverity,
    FilterStatus,
    MultiModalAlignmentConfig,
)
from robot_data_studio.quality.multimodal_models.model_cache import ModelCache
from robot_data_studio.quality.temporal_alignment import (
    SensorStream,
    TemporalAlignmentConfig,
    TemporalAlignmentResult,
    align_timeline,
)

logger = logging.getLogger("rslstudio.multimodal.alignment")

CLIP_MODEL_ID = "clip-vit-base-patch32"
MIN_ALIGNMENT_SAMPLES = 2
PASS_SCORE_THRESHOLD = 0.9
REVIEW_SCORE_THRESHOLD = 0.6
TEMPORAL_WEIGHT = 0.6
CROSS_MODAL_WEIGHT = 0.4
SEMANTICS_VERSION = "multimodal_alignment.v2"

REASON_NO_ALIGNMENT_EVIDENCE = "no_alignment_evidence"
REASON_INVALID_ALIGNMENT_EVIDENCE = "invalid_alignment_evidence"
REASON_VIDEO_EVIDENCE_UNAVAILABLE = "video_evidence_unavailable"
REASON_VIDEO_MISSING = "video_missing"
REASON_VIDEO_TIMING_UNAVAILABLE = "video_timing_unavailable"
REASON_DECODE_FAILED = "decode_failed"
REASON_TACTILE_EVIDENCE_UNAVAILABLE = "tactile_evidence_unavailable"
REASON_ACTION_VISION_EVIDENCE_UNAVAILABLE = "action_vision_evidence_unavailable"
REASON_MODEL_NOT_AVAILABLE = "model_not_available"
REASON_MISSING_DEPENDENCY = "missing_dependency"
REASON_AUDIO_TEXT_UNSUPPORTED = "audio_text_unsupported"
REASON_NO_CROSS_MODAL_PAIRS = "no_cross_modal_pairs"
REASON_CROSS_MODAL_DISABLED = "cross_modal_disabled"
REASON_ALIGNMENT_FAILED = "alignment_failed"

_MODEL_REASONS = {REASON_MODEL_NOT_AVAILABLE, REASON_MISSING_DEPENDENCY}
_CONFIG_REASONS = {
    REASON_AUDIO_TEXT_UNSUPPORTED,
    REASON_NO_CROSS_MODAL_PAIRS,
    REASON_CROSS_MODAL_DISABLED,
}


@dataclass(frozen=True)
class TactileEvidence:
    """Real tactile frames and their declared timestamps for one episode."""

    frames: npt.NDArray[np.uint8]
    timestamps: Sequence[float]


@runtime_checkable
class TactileEvidenceProvider(Protocol):
    """Optional adapter extension exposing declared tactile frame evidence."""

    def read_alignment_tactile_evidence(
        self, episode_index: int
    ) -> TactileEvidence | None: ...


@dataclass(frozen=True)
class VideoEvidence:
    """Decoded video frames and their timestamps in the episode clock."""

    camera: str
    frames: npt.NDArray[np.uint8]
    timestamps: Sequence[float]


@dataclass(frozen=True)
class MultimodalAlignmentEvidence:
    """Inputs extracted from the reader before any alignment is attempted."""

    episode_index: int
    frame_timestamps: tuple[float, ...]
    joint_positions: npt.NDArray[np.float64] | None = None
    joint_issue: str | None = None
    video_streams: tuple[VideoEvidence, ...] = ()
    declared_video_cameras: tuple[str, ...] = ()
    video_issues: tuple[tuple[str, str], ...] = ()
    tactile: TactileEvidence | None = None
    tactile_issue: str | None = None


@dataclass
class PairOutcome:
    pair: str
    available: bool
    score: float | None = None
    mean_similarity: float | None = None
    reason: str | None = None
    message: str | None = None
    result: CrossModalResult | None = None
    video_camera: str | None = None


@dataclass
class MultimodalAlignmentEvaluation:
    episode_index: int
    status: FilterStatus
    score: float | None
    skipped_reason: str | None
    limitation_reason: str | None
    severity: FilterSeverity
    count: int
    series: dict[str, list[float]] = field(default_factory=dict)
    thresholds: dict[str, dict[str, float]] = field(default_factory=dict)
    table_rows: list[dict[str, Any]] = field(default_factory=list)
    parameters: dict[str, Any] = field(default_factory=dict)
    findings: list[FilterFinding] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    temporal_result: TemporalAlignmentResult | None = None
    pair_outcomes: dict[str, PairOutcome] = field(default_factory=dict)
    available_checks: list[str] = field(default_factory=list)
    unavailable_checks: dict[str, list[str]] = field(default_factory=dict)

    @property
    def evidence_status(self) -> str:
        if not self.available_checks:
            return "unavailable"
        if self.unavailable_checks:
            return "partial"
        return "complete"


def _clip_runtime_available() -> bool:
    try:
        return importlib.util.find_spec("onnxruntime") is not None
    except (ImportError, ValueError):
        return False


def read_tactile_alignment_evidence(
    adapter: object,
    episode_index: int,
) -> tuple[TactileEvidence | None, str | None]:
    """Read real tactile evidence through the optional adapter protocol."""

    provider = getattr(adapter, "read_alignment_tactile_evidence", None)
    if not callable(provider):
        return None, REASON_TACTILE_EVIDENCE_UNAVAILABLE
    try:
        evidence = provider(episode_index)
    except Exception:
        logger.warning(
            "Tactile alignment evidence provider failed for episode %s",
            episode_index,
            exc_info=True,
        )
        return None, REASON_TACTILE_EVIDENCE_UNAVAILABLE
    if evidence is None:
        return None, REASON_TACTILE_EVIDENCE_UNAVAILABLE
    if not isinstance(evidence, TactileEvidence):
        frames = getattr(evidence, "frames", None)
        timestamps = getattr(evidence, "timestamps", None)
        if frames is None or timestamps is None:
            return None, REASON_INVALID_ALIGNMENT_EVIDENCE
        evidence = TactileEvidence(frames=frames, timestamps=timestamps)
    return evidence, None


def build_video_alignment_timestamps(
    *,
    start_seconds: object,
    end_seconds: object,
    frame_count: int,
    sample_fps: float,
) -> tuple[list[float] | None, str | None]:
    """Anchor decoded video sample frames to declared episode timing."""

    try:
        start = float(start_seconds)  # type: ignore[arg-type]
        end = float(end_seconds)  # type: ignore[arg-type]
        fps = float(sample_fps)
    except (TypeError, ValueError):
        return None, REASON_VIDEO_TIMING_UNAVAILABLE
    if (
        not math.isfinite(start)
        or not math.isfinite(end)
        or not math.isfinite(fps)
        or fps <= 0.0
        or end <= start
    ):
        return None, REASON_VIDEO_TIMING_UNAVAILABLE
    if frame_count < MIN_ALIGNMENT_SAMPLES:
        return None, REASON_DECODE_FAILED
    timestamps = [start + index / fps for index in range(frame_count)]
    # Sampling must stay within the declared episode video interval. Allow half
    # a sample interval for ffmpeg fps filter rounding at the end boundary.
    tolerance = 0.5 / fps
    if timestamps[0] < start - 1e-9 or timestamps[-1] > end + tolerance + 1e-9:
        return None, REASON_VIDEO_TIMING_UNAVAILABLE
    return timestamps, None


def build_joint_positions(
    observation_states: Sequence[Sequence[float]],
) -> tuple[npt.NDArray[np.float64] | None, str | None]:
    """Build finite, equally sized joint rows from real episode frames."""

    if len(observation_states) < MIN_ALIGNMENT_SAMPLES:
        return None, REASON_ACTION_VISION_EVIDENCE_UNAVAILABLE
    widths = {len(row) for row in observation_states}
    if len(widths) != 1 or next(iter(widths), 0) <= 0:
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    try:
        positions = np.asarray(observation_states, dtype=np.float64)
    except (TypeError, ValueError):
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    if positions.ndim != 2 or not np.all(np.isfinite(positions)):
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    return positions, None


def _valid_timestamps(
    values: Sequence[float],
    *,
    minimum: int = MIN_ALIGNMENT_SAMPLES,
    strict: bool = False,
) -> npt.NDArray[np.float64] | None:
    try:
        array = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if array.ndim != 1 or array.size < minimum or not np.all(np.isfinite(array)):
        return None
    diffs = np.diff(array)
    if strict:
        if not np.all(diffs > 0):
            return None
    elif not np.all(diffs >= 0) or array[-1] <= array[0]:
        return None
    return array


def _validated_frames(value: object) -> npt.NDArray[np.uint8] | None:
    if value is None:
        return None
    try:
        array = np.asarray(value)
    except (TypeError, ValueError):
        return None
    if (
        array.ndim != 4
        or array.shape[0] < MIN_ALIGNMENT_SAMPLES
        or array.shape[3] != 3
        or array.size == 0
    ):
        return None
    if array.dtype != np.uint8:
        if not np.issubdtype(array.dtype, np.integer):
            return None
        if array.min() < 0 or array.max() > 255:
            return None
        array = array.astype(np.uint8)
    return array


def _validated_video_streams(
    evidence: MultimodalAlignmentEvidence,
) -> tuple[
    list[tuple[VideoEvidence, npt.NDArray[np.uint8], npt.NDArray[np.float64]]],
    list[tuple[str, str]],
]:
    valid: list[tuple[VideoEvidence, npt.NDArray[np.uint8], npt.NDArray[np.float64]]] = []
    issues = list(evidence.video_issues)
    for stream in evidence.video_streams:
        frames = _validated_frames(stream.frames)
        timestamps = _valid_timestamps(stream.timestamps, strict=True)
        if frames is None or timestamps is None or len(frames) != len(timestamps):
            issues.append((stream.camera, REASON_INVALID_ALIGNMENT_EVIDENCE))
            continue
        valid.append((stream, frames, timestamps))
    return valid, issues


def _validated_joint_positions(
    evidence: MultimodalAlignmentEvidence,
    frame_timestamps: npt.NDArray[np.float64] | None,
) -> tuple[npt.NDArray[np.float64] | None, str | None]:
    if evidence.joint_issue:
        return None, evidence.joint_issue
    if evidence.joint_positions is None:
        return None, REASON_ACTION_VISION_EVIDENCE_UNAVAILABLE
    try:
        positions = np.asarray(evidence.joint_positions, dtype=np.float64)
    except (TypeError, ValueError):
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    if positions.ndim != 2 or positions.shape[1] <= 0:
        return None, REASON_ACTION_VISION_EVIDENCE_UNAVAILABLE
    if positions.shape[0] < MIN_ALIGNMENT_SAMPLES:
        return None, REASON_ACTION_VISION_EVIDENCE_UNAVAILABLE
    if not np.all(np.isfinite(positions)):
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    if frame_timestamps is None or len(frame_timestamps) != positions.shape[0]:
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    if not np.all(np.diff(frame_timestamps) > 0):
        return None, REASON_INVALID_ALIGNMENT_EVIDENCE
    return positions, None


def _aligner_config(config: MultiModalAlignmentConfig) -> CrossModalConfig:
    return CrossModalConfig(
        enable_vision_tactile=config.enable_vision_tactile,
        enable_audio_text=config.enable_audio_text,
        enable_action_vision=config.enable_action_vision,
        similarity_threshold=config.similarity_threshold,
        dtw_radius=config.dtw_radius,
        device=config.device,
    )


def _finite_score(value: object, *, maximum: float = 1.0) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0.0 or number > maximum:
        return None
    return number


def _pair_result_score(result: object) -> tuple[float | None, float | None]:
    if result is None:
        return None, None
    score = _finite_score(getattr(result, "alignment_score", None))
    mean_similarity = _finite_score(getattr(result, "mean_similarity", None))
    return score, mean_similarity


def evaluate_multimodal_alignment(
    evidence: MultimodalAlignmentEvidence,
    config: MultiModalAlignmentConfig,
    *,
    aligner_factory: Callable[[CrossModalConfig], CrossModalAligner] = CrossModalAligner,
    model_cache: ModelCache | None = None,
    clip_runtime_available: Callable[[], bool] | None = None,
) -> MultimodalAlignmentEvaluation:
    """Evaluate multimodal alignment from real evidence only."""

    findings: list[FilterFinding] = []
    limitations: list[str] = []
    reasons: list[str] = []
    unavailable_checks: dict[str, list[str]] = {}
    available_checks: list[str] = []

    def record_unavailable(
        check: str,
        reason: str,
        message: str,
        *,
        camera: str | None = None,
    ) -> None:
        unavailable_checks.setdefault(check, [])
        if reason not in unavailable_checks[check]:
            unavailable_checks[check].append(reason)
        if reason not in reasons:
            reasons.append(reason)
        detail = f"camera {camera}: {message}" if camera else message
        limitations.append(detail)
        code = _finding_code(check, reason)
        if not any(
            finding.code == code and finding.message == detail for finding in findings
        ):
            findings.append(FilterFinding(code=code, severity="warn", message=detail))

    # ── Temporal alignment evidence ───────────────────────────────────
    temporal_result: TemporalAlignmentResult | None = None
    raw_frame_timestamps = list(evidence.frame_timestamps)
    frame_timestamps: npt.NDArray[np.float64] | None = None
    if len(raw_frame_timestamps) < MIN_ALIGNMENT_SAMPLES:
        record_unavailable(
            "temporal_alignment",
            REASON_NO_ALIGNMENT_EVIDENCE,
            "Episode provides fewer than two timestamps for temporal alignment.",
        )
    else:
        frame_timestamps = _valid_timestamps(raw_frame_timestamps)
        if frame_timestamps is None:
            record_unavailable(
                "temporal_alignment",
                REASON_INVALID_ALIGNMENT_EVIDENCE,
                "Episode timestamps must be finite, monotonic and span a positive duration.",
            )

    valid_videos, video_issues = _validated_video_streams(evidence)
    if evidence.declared_video_cameras:
        if video_issues:
            for camera, reason in video_issues:
                message = {
                    REASON_VIDEO_MISSING: "declared video file is missing.",
                    REASON_VIDEO_TIMING_UNAVAILABLE: (
                        "declared video timing is missing or invalid."
                    ),
                    REASON_DECODE_FAILED: "declared video could not be decoded.",
                    REASON_INVALID_ALIGNMENT_EVIDENCE: (
                        "decoded video frames or timestamps are invalid."
                    ),
                }.get(reason, "declared video evidence is unavailable.")
                record_unavailable(
                    "video_streams",
                    reason,
                    message,
                    camera=camera,
                )
        else:
            available_checks.append("video_streams")

    if frame_timestamps is not None:
        streams = [
            SensorStream(
                name="robot_state",
                timestamps=frame_timestamps.tolist(),
                modality="joint",
            )
        ]
        for _stream, _frames, timestamps in valid_videos:
            streams.append(
                SensorStream(
                    name=_stream.camera,
                    timestamps=timestamps.tolist(),
                    modality="vision",
                )
            )
        temporal_config = TemporalAlignmentConfig(
            target_fps=config.target_fps,
            interpolation=config.interpolation,
            max_gap_fill_ms=config.max_gap_fill_ms,
            timestamp_jitter_threshold_ms=config.timestamp_jitter_threshold_ms,
        )
        try:
            candidate = align_timeline(streams, temporal_config)
            candidate_score = _finite_score(candidate.alignment_score)
            if candidate_score is None:
                raise ValueError("temporal alignment produced a non-finite score")
            temporal_result = candidate
            available_checks.append("temporal_alignment")
        except Exception as exc:  # noqa: BLE001
            record_unavailable(
                "temporal_alignment",
                REASON_ALIGNMENT_FAILED,
                f"Temporal alignment failed: {exc}",
            )

    if temporal_result is not None:
        for issue in temporal_result.issues:
            from robot_data_studio.audit.taxonomy import (
                canonical_code_for_temporal_issue,
            )

            findings.append(
                FilterFinding(
                    code=canonical_code_for_temporal_issue(issue.issue_type),
                    severity=issue.severity,
                    message=f"[{issue.sensor_name}] {issue.detail}",
                )
            )

    # ── Cross-modal pair evidence ─────────────────────────────────────
    pair_outcomes: dict[str, PairOutcome] = {}
    aligner: CrossModalAligner | None = None
    used_video_cameras: list[str] = []

    def get_aligner() -> CrossModalAligner:
        nonlocal aligner
        if aligner is None:
            aligner = aligner_factory(_aligner_config(config))
        return aligner

    def first_video() -> (
        tuple[VideoEvidence, npt.NDArray[np.uint8], npt.NDArray[np.float64]] | None
    ):
        if not valid_videos:
            return None
        return min(valid_videos, key=lambda item: item[0].camera)

    if config.enable_cross_modal:
        if not any(
            (
                config.enable_vision_tactile,
                config.enable_action_vision,
                config.enable_audio_text,
            )
        ):
            record_unavailable(
                "cross_modal",
                REASON_NO_CROSS_MODAL_PAIRS,
                "Cross-modal alignment is enabled but no pair is enabled.",
            )

        if config.enable_action_vision:
            video = first_video()
            positions, joint_reason = _validated_joint_positions(
                evidence,
                frame_timestamps,
            )
            if video is None:
                record_unavailable(
                    "action_vision",
                    REASON_VIDEO_EVIDENCE_UNAVAILABLE,
                    "Action-vision alignment requires a valid decoded video stream.",
                )
                pair_outcomes["action_vision"] = PairOutcome(
                    pair="action_vision",
                    available=False,
                    reason=REASON_VIDEO_EVIDENCE_UNAVAILABLE,
                )
            elif joint_reason is not None or positions is None:
                reason = joint_reason or REASON_ACTION_VISION_EVIDENCE_UNAVAILABLE
                record_unavailable(
                    "action_vision",
                    reason,
                    "Action-vision alignment requires finite observation.state rows with "
                    "matching strictly increasing timestamps.",
                )
                pair_outcomes["action_vision"] = PairOutcome(
                    pair="action_vision",
                    available=False,
                    reason=reason,
                )
            else:
                try:
                    result = get_aligner().align_action_vision(
                        positions.astype(np.float32),
                        [float(value) for value in video[2]],
                        frame_timestamps.astype(np.float64).tolist(),
                    )
                    score, similarity = _pair_result_score(result)
                    if score is None or similarity is None:
                        raise ValueError("alignment returned invalid scores")
                    pair_outcomes["action_vision"] = PairOutcome(
                        pair="action_vision",
                        available=True,
                        score=score,
                        mean_similarity=similarity,
                        result=result,
                        video_camera=video[0].camera,
                    )
                    available_checks.append("action_vision")
                    if video[0].camera not in used_video_cameras:
                        used_video_cameras.append(video[0].camera)
                except Exception as exc:  # noqa: BLE001
                    reason = (
                        REASON_MISSING_DEPENDENCY
                        if isinstance(exc, ImportError)
                        else REASON_ALIGNMENT_FAILED
                    )
                    record_unavailable(
                        "action_vision",
                        reason,
                        f"Action-vision alignment failed: {exc}",
                    )
                    pair_outcomes["action_vision"] = PairOutcome(
                        pair="action_vision",
                        available=False,
                        reason=reason,
                    )

        if config.enable_vision_tactile:
            video = first_video()
            tactile_frames = _validated_frames(
                evidence.tactile.frames if evidence.tactile is not None else None
            )
            tactile_timestamps = (
                _valid_timestamps(evidence.tactile.timestamps, strict=True)
                if evidence.tactile is not None
                else None
            )
            if video is None:
                reason = REASON_VIDEO_EVIDENCE_UNAVAILABLE
                message = "Vision-tactile alignment requires a valid decoded video stream."
            elif evidence.tactile is None:
                reason = evidence.tactile_issue or REASON_TACTILE_EVIDENCE_UNAVAILABLE
                message = (
                    "Vision-tactile alignment requires declared tactile frames; "
                    "none are available."
                )
            elif tactile_frames is None or tactile_timestamps is None:
                reason = evidence.tactile_issue or REASON_INVALID_ALIGNMENT_EVIDENCE
                message = "Declared tactile evidence frames or timestamps are invalid."
            elif len(tactile_frames) != len(tactile_timestamps):
                reason = evidence.tactile_issue or REASON_INVALID_ALIGNMENT_EVIDENCE
                message = "Declared tactile evidence frames and timestamps differ in length."
            else:
                reason = None
                message = None

            if reason is not None:
                record_unavailable("vision_tactile", reason, message or reason)
                pair_outcomes["vision_tactile"] = PairOutcome(
                    pair="vision_tactile",
                    available=False,
                    reason=reason,
                )
            else:
                cache = model_cache or ModelCache()
                runtime_check = clip_runtime_available or _clip_runtime_available
                if not cache.is_cached(CLIP_MODEL_ID):
                    reason = REASON_MODEL_NOT_AVAILABLE
                    message = (
                        "CLIP model is not cached; download it from the alignment models "
                        "page before running vision-tactile alignment."
                    )
                elif not runtime_check():
                    reason = REASON_MISSING_DEPENDENCY
                    message = (
                        "CLIP ONNX runtime is not installed; install onnxruntime before "
                        "running vision-tactile alignment."
                    )
                else:
                    reason = None
                    message = None

                if reason is not None:
                    record_unavailable("vision_tactile", reason, message or reason)
                    pair_outcomes["vision_tactile"] = PairOutcome(
                        pair="vision_tactile",
                        available=False,
                        reason=reason,
                    )
                else:
                    assert video is not None
                    assert tactile_frames is not None
                    assert tactile_timestamps is not None
                    result: CrossModalResult | None = None
                    failure_reason: str | None = None
                    failure_message: str | None = None
                    try:
                        result = get_aligner().align_vision_tactile(
                            video[1],
                            tactile_frames,
                            [float(value) for value in video[2]],
                            [float(value) for value in tactile_timestamps],
                        )
                    except ImportError as exc:
                        failure_reason = REASON_MISSING_DEPENDENCY
                        failure_message = (
                            f"Vision-tactile alignment dependency failed: {exc}"
                        )
                    except (OSError, RuntimeError) as exc:
                        failure_reason = REASON_MODEL_NOT_AVAILABLE
                        failure_message = (
                            f"Vision-tactile model failed to load: {exc}"
                        )
                    except Exception as exc:  # noqa: BLE001
                        failure_reason = REASON_ALIGNMENT_FAILED
                        failure_message = f"Vision-tactile alignment failed: {exc}"

                    score: float | None = None
                    similarity: float | None = None
                    if result is None and failure_reason is None:
                        failure_reason = REASON_ALIGNMENT_FAILED
                        failure_message = (
                            "Vision-tactile alignment returned no result."
                        )
                    if result is not None:
                        score, similarity = _pair_result_score(result)
                        if score is None or similarity is None:
                            failure_reason = REASON_ALIGNMENT_FAILED
                            failure_message = (
                                "Vision-tactile alignment returned invalid scores."
                            )

                    if failure_reason is not None:
                        record_unavailable(
                            "vision_tactile",
                            failure_reason,
                            failure_message or "Vision-tactile alignment failed.",
                        )
                        pair_outcomes["vision_tactile"] = PairOutcome(
                            pair="vision_tactile",
                            available=False,
                            reason=failure_reason,
                        )
                    else:
                        assert result is not None
                        assert score is not None and similarity is not None
                        pair_outcomes["vision_tactile"] = PairOutcome(
                            pair="vision_tactile",
                            available=True,
                            score=score,
                            mean_similarity=similarity,
                            result=result,
                            video_camera=video[0].camera,
                        )
                        available_checks.append("vision_tactile")
                        if video[0].camera not in used_video_cameras:
                            used_video_cameras.append(video[0].camera)

    else:
        # Explicitly disabled cross-modal evaluation is not an error when the
        # temporal check can run, but the parameter is recorded for consumers.
        pair_outcomes = {}

    if config.enable_audio_text:
        record_unavailable(
            "audio_text",
            REASON_AUDIO_TEXT_UNSUPPORTED,
            "Audio-text alignment is not implemented.",
        )

    # ── Combine real scores and decide status ─────────────────────────
    enabled_pairs = [
        pair
        for pair, enabled in (
            ("action_vision", config.enable_action_vision),
            ("vision_tactile", config.enable_vision_tactile),
        )
        if config.enable_cross_modal and enabled
    ]
    cross_available = all(
        pair_outcomes.get(pair) is not None and pair_outcomes[pair].available
        for pair in enabled_pairs
    ) and not any(
        check in unavailable_checks
        for check in ("audio_text", "cross_modal", *enabled_pairs)
    )
    cross_modal_score: float | None = None
    composite: float | None = None
    if config.enable_cross_modal and cross_available and enabled_pairs:
        pair_scores = [
            pair_outcomes[pair].score
            for pair in enabled_pairs
            if pair_outcomes[pair].score is not None
        ]
        if len(pair_scores) == len(enabled_pairs):
            cross_modal_score = round(float(np.mean(pair_scores)), 4)

    temporal_score = (
        _finite_score(temporal_result.alignment_score)
        if temporal_result is not None
        else None
    )
    all_available = not unavailable_checks
    if all(
        (
            all_available,
            temporal_score is not None,
            not config.enable_cross_modal or cross_modal_score is not None,
        )
    ):
        if config.enable_cross_modal:
            assert cross_modal_score is not None
            composite = round(
                TEMPORAL_WEIGHT * temporal_score
                + CROSS_MODAL_WEIGHT * cross_modal_score,
                4,
            )
        else:
            composite = round(temporal_score, 4)
        composite = max(0.0, min(1.0, composite))

    any_available = any(item.available for item in pair_outcomes.values()) or (
        temporal_result is not None
    )

    threshold_findings: list[FilterFinding] = []
    if composite is not None and all_available:
        for pair in enabled_pairs:
            outcome = pair_outcomes[pair]
            if (
                outcome.mean_similarity is not None
                and outcome.mean_similarity < config.similarity_threshold
            ):
                threshold_findings.append(
                    FilterFinding(
                        code="multimodal_alignment",
                        severity="warn",
                        message=(
                            f"{pair} mean similarity {outcome.mean_similarity:.3f} is "
                            f"below threshold {config.similarity_threshold:.2f}."
                        ),
                    )
                )
        if composite < PASS_SCORE_THRESHOLD:
            code = (
                "low_multimodal_alignment"
                if composite < 0.5
                else "multimodal_alignment"
            )
            threshold_findings.append(
                FilterFinding(
                    code=code,
                    severity="warn",
                    message=(
                        f"Composite alignment score {composite:.3f} is below pass "
                        f"threshold {PASS_SCORE_THRESHOLD:.2f}."
                    ),
                )
            )
        findings.extend(threshold_findings)

    def _primary_reason() -> str:
        if reasons:
            return reasons[0]
        return REASON_NO_ALIGNMENT_EVIDENCE

    if not any_available:
        status: FilterStatus = "skipped"
        skipped_reason: str | None = _primary_reason()
        limitation_reason: str | None = None
        severity: FilterSeverity = "none"
        count = 0
    elif not all_available:
        status = "review"
        skipped_reason = None
        limitation_reason = _primary_reason()
        severity = "warning"
        count = len(findings)
    elif composite is None or composite < PASS_SCORE_THRESHOLD or threshold_findings:
        status = "review"
        skipped_reason = None
        limitation_reason = None
        severity = "warning"
        count = max(len(findings), 1)
    else:
        status = "passed"
        skipped_reason = None
        limitation_reason = None
        severity = "warning" if findings else "none"
        count = len(findings)

    series: dict[str, list[float]] = {}
    if temporal_score is not None:
        series["temporal_score"] = [round(temporal_score, 4)]
    if config.enable_cross_modal and cross_modal_score is not None:
        series["cross_modal_score"] = [cross_modal_score]
    for pair, outcome in pair_outcomes.items():
        if outcome.available and outcome.score is not None:
            series[f"{pair}_score"] = [round(outcome.score, 4)]

    table_rows: list[dict[str, Any]] = []
    if temporal_result is not None:
        table_rows = [
            {
                "sensor": name,
                "native_fps": stat.native_fps,
                "coverage": f"{stat.coverage_ratio:.1%}",
                "jitter_ms": stat.avg_jitter_ms,
                "resample": f"{stat.resample_ratio:.1f}x",
            }
            for name, stat in temporal_result.sensor_stats.items()
        ]

    model_ready: bool | None = None
    if config.enable_cross_modal and config.enable_vision_tactile:
        vision_outcome = pair_outcomes.get("vision_tactile")
        if vision_outcome is not None and vision_outcome.available:
            model_ready = True
        elif vision_outcome is not None and vision_outcome.reason in _MODEL_REASONS:
            model_ready = False

    parameters: dict[str, Any] = {
        "target_fps": config.target_fps,
        "interpolation": config.interpolation,
        "max_gap_fill_ms": config.max_gap_fill_ms,
        "timestamp_jitter_threshold_ms": config.timestamp_jitter_threshold_ms,
        "cross_modal_enabled": config.enable_cross_modal,
        "vision_tactile_enabled": config.enable_vision_tactile,
        "action_vision_enabled": config.enable_action_vision,
        "audio_text_enabled": config.enable_audio_text,
        "similarity_threshold": config.similarity_threshold,
        "dtw_radius": config.dtw_radius,
        "device": config.device,
        "model_ready": model_ready,
        "semantics_version": SEMANTICS_VERSION,
        "evidence_status": (
            "unavailable"
            if not available_checks
            else "partial"
            if unavailable_checks
            else "complete"
        ),
        "available_checks": list(available_checks),
        "unavailable_checks": {
            key: list(value) for key, value in unavailable_checks.items()
        },
        "reasons": list(reasons),
        "declared_video_cameras": list(evidence.declared_video_cameras),
        "used_video_cameras": list(used_video_cameras),
    }

    return MultimodalAlignmentEvaluation(
        episode_index=evidence.episode_index,
        status=status,
        score=composite,
        skipped_reason=skipped_reason,
        limitation_reason=limitation_reason,
        severity=severity,
        count=count,
        series=series,
        thresholds={
            "alignment_score": {
                "pass": PASS_SCORE_THRESHOLD,
                "review": REVIEW_SCORE_THRESHOLD,
            },
            "temporal_jitter_ms": {
                "max": config.timestamp_jitter_threshold_ms,
            },
            "similarity_threshold": {"min": config.similarity_threshold},
        },
        table_rows=table_rows,
        parameters=parameters,
        findings=findings,
        limitations=list(dict.fromkeys(limitations)),
        reasons=reasons,
        temporal_result=temporal_result,
        pair_outcomes=pair_outcomes,
        available_checks=available_checks,
        unavailable_checks=unavailable_checks,
    )


def _finding_code(check: str, reason: str) -> str:
    if reason in _MODEL_REASONS:
        return "model_not_available"
    if check in {"audio_text", "cross_modal"} or reason in _CONFIG_REASONS:
        return "not_configured"
    return "multimodal_alignment"
