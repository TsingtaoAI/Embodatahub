"""Production VLM adapter for LabelTimeline semantic annotations.

This module is the only place where the labeling domain is connected to a model
provider. The domain package itself stays stdlib-only and never performs IO.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError

from robot_data_studio.formats.models import DatasetAdapter
from robot_data_studio.labeling.generator import (
    MistakeObservation,
    StageAnchor,
    StageNameProposal,
    TrajectoryFrame,
)
from robot_data_studio.labeling.instructions import InstructionDeclaration, SemanticVerdict
from robot_data_studio.labeling.models import EvidenceRef, ProducerDeclaration, Recovery
from robot_data_studio.quality.cost import extract_token_usage, normalize_provider_response
from robot_data_studio.quality.field_rules import FieldRuleProfile
from robot_data_studio.quality.models import VlmSettings
from robot_data_studio.quality.vlm import VlmTaskSuccessEvaluator

_VERDICTS = frozenset({"match", "partial_match", "mismatch"})
_MISTAKE_TYPES = frozenset(
    {"drop", "slip", "missed_grasp", "ineffective_attempt", "repeated_attempt", "collision"}
)


@dataclass(frozen=True)
class LabelTimelineSemanticResult:
    available: bool
    reason: str | None = None
    producer: ProducerDeclaration | None = None
    stage_names: tuple[StageNameProposal, ...] = ()
    verdicts: Mapping[str, SemanticVerdict] = field(default_factory=dict)
    mistakes: tuple[MistakeObservation, ...] = ()
    score: tuple[float, str] | None = None
    token_usage: Mapping[str, int] | None = None
    image_count: int | None = None
    object_states: tuple[Mapping[str, Any], ...] | None = None
    target_frames: tuple[Mapping[str, Any], ...] | None = None
    prompt_binding: Mapping[str, str] | None = None
    prompt_content: str | None = None

    @classmethod
    def unavailable(cls, reason: str) -> LabelTimelineSemanticResult:
        return cls(False, reason)


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_unit_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= float(value) <= 1:
        return None
    return float(value)


class LabelTimelineVlmAdapter:
    """Translate a configured VLM response into evidence-backed domain proposals."""

    def __init__(
        self,
        reader: DatasetAdapter,
        episode_index: int,
        settings: VlmSettings,
        anchors: Sequence[StageAnchor],
        frames: Sequence[TrajectoryFrame],
        declarations: Sequence[InstructionDeclaration],
        dense_scopes: Sequence[str] = (),
        window_context: Mapping[str, Any] | None = None,
        sampling_offset_seconds: float = 0.0,
        field_rules: FieldRuleProfile | None = None,
    ) -> None:
        self._reader = reader
        self._episode_index = episode_index
        self._settings = settings
        self._anchors = anchors
        self._frames = frames
        self._declarations = declarations
        self._dense_scopes = frozenset(dense_scopes)
        self._window_context = dict(window_context) if window_context is not None else None
        self._sampling_offset_seconds = sampling_offset_seconds
        self._field_rules = field_rules
        self._last_token_usage: Mapping[str, int] | None = None
        self._last_image_count: int | None = None

    def analyze(self) -> LabelTimelineSemanticResult:
        self._last_token_usage = None
        self._last_image_count = None
        blocker = self._availability_blocker()
        if blocker:
            return LabelTimelineSemanticResult.unavailable(blocker)
        try:
            response_text = self._call_provider()
            parsed = self._parse_response(response_text)
        except Exception as error:  # noqa: BLE001 - provider failures must be explicit
            return LabelTimelineSemanticResult.unavailable(f"vlm provider failed: {error}")
        try:
            object_states = self._dense_items(parsed, "object_states")
            target_frames = self._dense_items(parsed, "target_frames")
        except (TypeError, ValueError) as error:
            return LabelTimelineSemanticResult.unavailable(str(error))
        return LabelTimelineSemanticResult(
            available=True,
            reason=None,
            producer=self._producer(),
            stage_names=self._stage_names(parsed),
            verdicts=self._verdicts(parsed),
            mistakes=self._mistakes(parsed),
            score=self._score(parsed),
            token_usage=self._last_token_usage,
            image_count=self._last_image_count,
            object_states=object_states,
            target_frames=target_frames,
        )

    def _dense_items(
        self, parsed: Mapping[str, Any], field: str
    ) -> tuple[Mapping[str, Any], ...] | None:
        if field not in self._dense_scopes:
            return None
        raw_items = parsed.get(field)
        if not isinstance(raw_items, list):
            raise ValueError(f"VLM response is missing requested dense field {field}")
        if any(not isinstance(item, Mapping) for item in raw_items):
            raise ValueError(f"VLM response contains an invalid {field} item")
        return tuple(dict(item) for item in raw_items)

    def _availability_blocker(self) -> str | None:
        if not self._settings.enabled:
            return "vlm provider is not enabled for this project"
        if self._settings.provider == "Local":
            return "local provider is a stub and cannot emit produced semantics"
        if not self._settings.model_version:
            return "vlm model_version is not declared"
        if self._settings.provider == "Gemini":
            if not (self._settings.api_key or os.environ.get("GOOGLE_API_KEY")):
                return "GOOGLE_API_KEY is not configured"
            return None
        if not (self._settings.api_key or os.environ.get("OPENAI_API_KEY")):
            return "OPENAI_API_KEY is not configured"
        return None

    def availability_reason(self) -> str | None:
        """Return why the configured provider cannot make a production request."""
        return self._availability_blocker()

    def _producer(self) -> ProducerDeclaration:
        prompt_version = hashlib.sha256(self._settings.prompt.encode("utf-8")).hexdigest()[:16]
        return ProducerDeclaration(
            name="label-timeline-vlm",
            kind="model",
            inputs=("frame", "observation.state", "stage_anchors", "instructions"),
            output="stage_names/instruction_verdicts/mistakes/execution_score"
            + ("/object_states" if "object_states" in self._dense_scopes else "")
            + ("/target_frames" if "target_frames" in self._dense_scopes else ""),
            confidence_semantics="model confidence reported for each annotation",
            source="project-vlm-settings",
            model=self._settings.model,
            model_version=self._settings.model_version,
            prompt_version=prompt_version,
        )

    def _prompt(self) -> str:
        anchors = [
            {
                "start_frame": anchor.start_frame,
                "end_frame": anchor.end_frame,
                "start_seconds": anchor.start_seconds,
                "end_seconds": anchor.end_seconds,
            }
            for anchor in self._anchors
        ]
        instructions = [
            {
                "reference": declaration.reference,
                "text": declaration.text,
                "declared_language": declaration.declared_language,
                "declared_task_type": declaration.declared_task_type,
            }
            for declaration in self._declarations
        ]
        frame_count = len(self._frames)
        schema: dict[str, Any] = {
            "stage_names": [
                {
                    "start_frame": 0,
                    "end_frame": 1,
                    "name": "short_stage_name",
                    "confidence": 0.9,
                    "reason": "why this name fits the confirmed interval",
                }
            ],
            "instruction_verdicts": [
                {
                    "reference": "task-0",
                    "verdict": "match | partial_match | mismatch",
                    "confidence": 0.9,
                    "reason": "brief evidence-based explanation",
                    "start_frame": 0,
                    "end_frame": 1,
                }
            ],
            "mistakes": [
                {
                    "type": "drop | slip | missed_grasp | ineffective_attempt | "
                    "repeated_attempt | collision",
                    "start_frame": 0,
                    "end_frame": 1,
                    "confidence": 0.9,
                    "reason": "observable evidence",
                    "recovery_start_frame": 1,
                    "recovery_end_frame": 2,
                }
            ],
            "execution_score": {"value": 0.9, "reason": "brief explanation"},
        }
        if "object_states" in self._dense_scopes:
            schema["object_states"] = [
                {
                    "object_id": "stable_episode_object_id",
                    "category": "grasp_target | placement_location | operated_object",
                    "transitions": [
                        {
                            "from_state": "visible state before",
                            "to_state": "visible state after",
                            "start_frame": 0,
                            "end_frame": 1,
                            "confidence": 0.8,
                            "reason": "visible evidence for the transition",
                        }
                    ],
                }
            ]
        if "target_frames" in self._dense_scopes:
            schema["target_frames"] = [
                {
                    "object_id": "stable_episode_object_id",
                    "kind": "first_target | final_result",
                    "status": "recorded | unavailable",
                    "frame": 0,
                    "confidence": 0.8,
                    "reason": "visible evidence or why the frame is unavailable",
                }
            ]
        prompt: dict[str, Any] = {
                "instruction": self._settings.prompt,
                "stage_anchors": anchors,
                "instructions": instructions,
                "frame_count": frame_count,
                "schema": schema,
                "rules": [
                    "Only name stages whose start_frame and end_frame exactly match a supplied anchor.",
                    "Do not invent stage boundaries, mistakes, recovery intervals or scores.",
                    "Omit non-dense fields when there is no supporting visual evidence.",
                    "Return an array for every requested dense scope; use an empty array when none is supported.",
                    "Use only declared language and task type metadata; do not infer them from text.",
                    "Return JSON only.",
                ],
            }
        if self._window_context is not None:
            prompt["window"] = self._window_context
            prompt["rules"].append(
                "All frame and time coordinates in the response must be local to this window."
            )
        return json.dumps(prompt, ensure_ascii=False)

    def _call_provider(self) -> str:
        evaluator = VlmTaskSuccessEvaluator()
        episode = self._reader.episode(self._episode_index)
        video_path = evaluator._select_video_path(self._reader.root, episode.video_files)
        if video_path is None:
            raise RuntimeError("no local video file is available for VLM evidence")
        if self._settings.provider == "Gemini":
            return self._call_gemini(video_path, evaluator)
        return self._call_openai_compatible(video_path, episode.duration_seconds, evaluator)

    def _call_gemini(self, video_path: Any, evaluator: VlmTaskSuccessEvaluator) -> str:
        api_key = self._settings.api_key or os.environ.get("GOOGLE_API_KEY")
        try:
            import google.generativeai as genai  # type: ignore[import-not-found]
        except ImportError as error:
            raise RuntimeError("google-generativeai is not installed") from error
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(self._settings.model)
        response = model.generate_content(
            [
                {"mime_type": "video/mp4", "data": Path(video_path).read_bytes()},
                self._prompt(),
            ],
            generation_config={
                "response_mime_type": "application/json",
                "temperature": 0.0,
            },
        )
        raw_response = normalize_provider_response(response)
        self._last_token_usage = extract_token_usage(raw_response)
        self._last_image_count = 1
        return str(raw_response.get("text") or "")

    def _call_openai_compatible(
        self,
        video_path: Any,
        duration_seconds: float,
        evaluator: VlmTaskSuccessEvaluator,
    ) -> str:
        api_key = self._settings.api_key or os.environ.get("OPENAI_API_KEY")
        sample_times = [
            timestamp + self._sampling_offset_seconds
            for timestamp in evaluator._keyframe_times(
                list(self._frames),
                self._settings.sample_frames,
                field_rules=self._field_rules,
            )
        ]
        sampled = evaluator._sample_video_frames(
            video_path,
            duration_seconds,
            self._settings.sample_frames,
            sample_times=sample_times,
        )
        if not sampled:
            raise RuntimeError("could not sample frames for semantic verification")
        content: list[dict[str, Any]] = [{"type": "text", "text": self._prompt()}]
        for index, frame in enumerate(sampled, start=1):
            label = frame.label or f"frame {index}"
            if frame.timestamp is not None:
                label = f"{label} at {frame.timestamp:.2f}s"
            content.append({"type": "text", "text": label})
            encoded = base64.b64encode(frame.image).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded}", "detail": "high"},
                }
            )
        actual_image_count = sum(
            1 for item in content if isinstance(item, Mapping) and item.get("type") == "image_url"
        )
        payload = {
            "model": self._settings.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You produce LabelTimeline semantic annotations from robot episode "
                        "frames. Return JSON only and never invent unsupported evidence."
                    ),
                },
                {"role": "user", "content": content},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        base_url = (
            self._settings.api_base_url
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        )
        request = urlrequest.Request(
            f"{base_url.rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "api-key": api_key,
                "Content-Type": "application/json",
            },
        )
        try:
            with urlrequest.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenAI-compatible VLM request failed: {detail}") from error
        except (OSError, URLError, json.JSONDecodeError) as error:
            raise RuntimeError(f"OpenAI-compatible VLM request failed: {error}") from error
        self._last_token_usage = extract_token_usage(result)
        self._last_image_count = actual_image_count
        return evaluator._response_content_text(result)

    @staticmethod
    def _parse_response(text: str) -> dict[str, Any]:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start == -1 or end <= start:
                raise ValueError("VLM returned non-JSON content")
            parsed = json.loads(text[start : end + 1])
        if not isinstance(parsed, dict):
            raise TypeError("VLM response is not a JSON object")
        return parsed

    def _stage_names(self, parsed: Mapping[str, Any]) -> tuple[StageNameProposal, ...]:
        anchors = {(anchor.start_frame, anchor.end_frame): anchor for anchor in self._anchors}
        proposals: list[StageNameProposal] = []
        seen: set[tuple[int, int]] = set()
        for raw in parsed.get("stage_names", []):
            if not isinstance(raw, Mapping):
                continue
            start = _as_int(raw.get("start_frame"))
            end = _as_int(raw.get("end_frame"))
            key = (start, end)
            if key not in anchors or key in seen:
                continue
            name = str(raw.get("name", "")).strip()
            if not name:
                continue
            seen.add(key)
            proposals.append(
                StageNameProposal(
                    start_frame=start,
                    end_frame=end,
                    name=name,
                    confidence=_as_unit_float(raw.get("confidence")),
                    reason=str(raw.get("reason", "VLM confirmed deterministic boundary")),
                )
            )
        return tuple(proposals)

    def _timestamp(self, frame_index: int) -> float | None:
        matches = [frame.timestamp for frame in self._frames if frame.frame_index == frame_index]
        return matches[0] if matches else None

    def _evidence(self, start: int, end: int) -> EvidenceRef:
        return EvidenceRef(
            start_frame=start,
            end_frame=end,
            start_seconds=self._timestamp(start),
            end_seconds=self._timestamp(end),
        )

    def _verdicts(self, parsed: Mapping[str, Any]) -> dict[str, SemanticVerdict]:
        entries = {
            str(raw.get("reference")): raw
            for raw in parsed.get("instruction_verdicts", [])
            if isinstance(raw, Mapping) and raw.get("reference") is not None
        }
        verdicts: dict[str, SemanticVerdict] = {}
        for declaration in self._declarations:
            raw = entries.get(declaration.reference)
            verdict = str(raw.get("verdict", "")) if raw else ""
            confidence = _as_unit_float(raw.get("confidence")) if raw else None
            start = _as_int(raw.get("start_frame")) if raw else None
            end = _as_int(raw.get("end_frame")) if raw else None
            evidence = self._evidence(start, end) if start is not None and end is not None else EvidenceRef()
            if verdict not in _VERDICTS or confidence is None:
                verdicts[declaration.reference] = SemanticVerdict(
                    "indeterminate",
                    "VLM did not produce a usable instruction verdict",
                    None,
                    evidence=EvidenceRef(),
                    available=False,
                    cause="unparseable or missing instruction verdict",
                )
                continue
            verdicts[declaration.reference] = SemanticVerdict(
                verdict,
                str(raw.get("reason", "model verdict")).strip() or "model verdict",
                confidence,
                evidence=evidence,
            )
        return verdicts

    def _mistakes(self, parsed: Mapping[str, Any]) -> tuple[MistakeObservation, ...]:
        frame_count = len(self._frames)
        observations: list[MistakeObservation] = []
        for raw in parsed.get("mistakes", []):
            if not isinstance(raw, Mapping):
                continue
            start = _as_int(raw.get("start_frame"))
            end = _as_int(raw.get("end_frame"))
            start_seconds = self._timestamp(start) if start is not None else None
            end_seconds = self._timestamp(end) if end is not None else None
            if (
                start is None
                or end is None
                or start < 0
                or end < start
                or end >= frame_count
                or start_seconds is None
                or end_seconds is None
            ):
                continue
            raw_type = str(raw.get("type", "")).strip()
            mistake_type = raw_type if raw_type in _MISTAKE_TYPES else "indeterminate"
            recovery = None
            recovery_start = _as_int(raw.get("recovery_start_frame"))
            recovery_end = _as_int(raw.get("recovery_end_frame"))
            recovery_start_seconds = (
                self._timestamp(recovery_start) if recovery_start is not None else None
            )
            recovery_end_seconds = self._timestamp(recovery_end) if recovery_end is not None else None
            if (
                recovery_start is not None
                and recovery_end is not None
                and recovery_start_seconds is not None
                and recovery_end_seconds is not None
                and 0 <= recovery_start <= recovery_end < frame_count
            ):
                recovery = Recovery(
                    start_frame=recovery_start,
                    end_frame=recovery_end,
                    start_seconds=recovery_start_seconds,
                    end_seconds=recovery_end_seconds,
                    evidence=self._evidence(recovery_start, recovery_end),
                )
            observations.append(
                MistakeObservation(
                    type=mistake_type,
                    start_frame=start,
                    end_frame=end,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    evidence=self._evidence(start, end),
                    confidence=_as_unit_float(raw.get("confidence")),
                    limitation=str(raw.get("reason", "VLM mistake observation")).strip()
                    or "VLM mistake observation",
                    recovery=recovery,
                )
            )
        return tuple(observations)

    def _score(self, parsed: Mapping[str, Any]) -> tuple[float, str] | None:
        raw = parsed.get("execution_score")
        if not isinstance(raw, Mapping):
            return None
        value = _as_unit_float(raw.get("value"))
        reason = str(raw.get("reason", "")).strip()
        if value is None or not reason:
            return None
        return value, reason
