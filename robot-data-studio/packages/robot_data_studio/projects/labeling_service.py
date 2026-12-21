"""Boundary service that produces and reads LabelTimeline packages.

This module resolves dataset and artifact context; the pure `labeling` package
never performs IO. API handlers delegate to this service without implementing
annotation decisions inline.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from robot_data_studio.audit import events
from robot_data_studio.labeling import export as labeling_export
from robot_data_studio.labeling import generator, instructions, models, store, validator
from robot_data_studio.labeling.declarations import (
    ProducerRegistry,
    ReplayPlan,
    validate_declaration,
)
from robot_data_studio.labeling.evidence import collect_evidence_paths, resolve_evidence
from robot_data_studio.quality.visual_quality import extract_video_frame_jpeg
from robot_data_studio.quality.vlm import VlmTaskSuccessEvaluator
from robot_data_studio.sidecar_notes import (
    build_companion_payload,
    load_export_sidecar_notes,
)

from .labeling_vlm import LabelTimelineSemanticResult, LabelTimelineVlmAdapter

_LEGACY_SUMMARY_VIEW = "label-timeline-summary"
_MISSING_V1_FIELDS = (
    "confidence",
    "limitation",
    "producer",
    "evidence",
    "status",
    "label_version",
    "artifact_ref",
    "linked_event_ids",
)
_PRODUCER_VERSION_KEYS = ("model", "model_version", "prompt_version", "taxonomy_version")
_EVIDENCE_ARTIFACT_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


class SemanticVerifierLike(Protocol):
    def verify(
        self, declaration: instructions.InstructionDeclaration
    ) -> instructions.SemanticVerdict: ...


@dataclass(frozen=True)
class EvidenceArtifact:
    reference: str
    content: bytes
    media_type: str


@dataclass(frozen=True)
class LabelPackageEvidence:
    reference: str
    label_version: str
    sha256: str


@dataclass(frozen=True)
class TimelineProduction:
    timeline: dict[str, Any]
    reference: str
    label_version: str
    artifact: dict[str, Any]
    evidence_paths: tuple[str, ...]
    writeback: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "timeline": self.timeline,
            "reference": self.reference,
            "label_version": self.label_version,
            "artifact": self.artifact,
            "evidence_paths": list(self.evidence_paths),
            "writeback": self.writeback,
        }


class _MappedVerifier:
    """Expose model-produced verdicts through the domain verifier protocol."""

    def __init__(self, verdicts: Mapping[str, instructions.SemanticVerdict]) -> None:
        self._verdicts = dict(verdicts)

    def verify(
        self, declaration: instructions.InstructionDeclaration
    ) -> instructions.SemanticVerdict:
        return self._verdicts.get(
            declaration.reference,
            instructions.SemanticVerdict(
                "indeterminate",
                "no model verdict was produced for this instruction",
                None,
                available=False,
                cause="missing instruction verdict",
            ),
        )


class LabelingBoundaryService:
    """Resolve external context and orchestrate the stdlib-only labeling domain."""

    def __init__(self, project_service: Any, artifact_root: Path) -> None:
        self._projects = project_service
        self._root = Path(artifact_root).resolve()
        self._packages = store.TimelinePackageStore(self._root)
        self._registry = ProducerRegistry()

    @staticmethod
    def episode_id(project_id: str, episode_index: int) -> str:
        return f"{project_id}/ep-{episode_index}"

    def _artifact_exists(self, reference: str) -> bool:
        target = (self._root / reference).resolve()
        if target != self._root and self._root not in target.parents:
            return False
        return target.is_file()

    def _known_event_ids(self, project_id: str) -> set[str]:
        return {
            finding.event.event_id
            for finding in self._projects.filter_summary_normalized(project_id)
            if isinstance(finding.event, events.AuditEvent)
        }

    def _episode_identifiers(self, project_id: str, episode_index: int) -> set[str]:
        return {
            str(episode_index),
            f"ep-{episode_index}",
            self.episode_id(project_id, episode_index),
        }

    def _finding_matches_episode(
        self,
        finding: Any,
        project_id: str,
        episode_index: int,
    ) -> bool:
        event = finding.event
        identifiers = self._episode_identifiers(project_id, episode_index)
        if isinstance(event, events.AuditEvent):
            if event.scope != "episode":
                return False
            if event.dataset_id != project_id:
                return False
            if event.episode_id is not None and str(event.episode_id) in identifiers:
                return True
            original = finding.original if isinstance(finding.original, Mapping) else {}
            original_episode = original.get("episode_id")
            if isinstance(original_episode, str) and original_episode.strip() in identifiers:
                return True
            original_index = original.get("episode_index")
            if original_index is not None and not isinstance(original_index, bool):
                return str(original_index) == str(episode_index)
            return False
        if isinstance(event, events.LegacyView):
            original = finding.original if isinstance(finding.original, Mapping) else event.original
            if not isinstance(original, Mapping):
                return False
            original_episode = original.get("episode_id")
            if isinstance(original_episode, str) and original_episode.strip() in identifiers:
                return True
            original_index = original.get("episode_index")
            if original_index is not None and not isinstance(original_index, bool):
                return str(original_index) == str(episode_index)
            return False
        return False

    def _episode_event_artifact_refs(
        self,
        project_id: str,
        episode_index: int,
    ) -> tuple[str, ...]:
        references: list[str] = []
        for finding in self._projects.filter_summary_normalized(project_id):
            if not self._finding_matches_episode(finding, project_id, episode_index):
                continue
            event = finding.event
            if not isinstance(event, events.AuditEvent):
                continue
            for evidence in event.evidence:
                reference = getattr(evidence, "artifact_ref", None)
                if isinstance(reference, str) and reference and reference not in references:
                    references.append(reference)
        return tuple(references)

    def _timeline_evidence_refs(self, project_id: str, episode_index: int) -> tuple[str, ...]:
        episode_id = self.episode_id(project_id, episode_index)
        reference = self._packages.current_ref(episode_id)
        if reference is None:
            return ()
        try:
            package = self._packages.resolve(reference)
        except store.TimelinePackageError:
            return ()
        timeline = package.get("timeline")
        if not isinstance(timeline, Mapping):
            return ()
        if timeline.get("episode_id") != episode_id:
            return ()
        return collect_evidence_paths(timeline)

    def _validate_evidence_reference(self, reference: str) -> str:
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError("evidence reference is required")
        if reference != reference.strip() or "\x00" in reference or "\\" in reference:
            raise ValueError(f"invalid evidence reference: {reference!r}")
        candidate = Path(reference)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError(f"evidence reference escapes the artifact root: {reference!r}")
        normalized = candidate.as_posix()
        if normalized in {"", "."}:
            raise ValueError(f"invalid evidence reference: {reference!r}")
        return normalized

    def evidence_artifact(
        self,
        project_id: str,
        episode_index: int,
        reference: str,
    ) -> EvidenceArtifact:
        """Read one evidence image reference recorded for the episode.

        Only references present in the current timeline's collected evidence paths or the
        episode's normalized audit-event evidence are readable, and only raster image files
        confined to the configured artifact root are served.
        """
        self._projects.project(project_id)
        reader = self._projects.reader(project_id)
        reader.episode(episode_index)
        normalized = self._validate_evidence_reference(reference)
        suffix = Path(normalized).suffix.lower()
        media_type = _EVIDENCE_ARTIFACT_MEDIA_TYPES.get(suffix)
        if media_type is None:
            raise ValueError(f"evidence artifact {normalized!r} is not a supported image")

        allowed = set(self._timeline_evidence_refs(project_id, episode_index))
        allowed.update(self._episode_event_artifact_refs(project_id, episode_index))
        if normalized not in allowed:
            raise KeyError(
                f"evidence artifact {normalized!r} is not recorded for "
                f"project {project_id} episode {episode_index}"
            )

        target = (self._root / normalized).resolve()
        if target == self._root or self._root not in target.parents:
            raise ValueError(
                f"evidence reference escapes the artifact root: {normalized!r}"
            )
        if not target.is_file():
            raise KeyError(f"evidence artifact {normalized!r} not found")
        try:
            content = target.read_bytes()
        except OSError as error:
            raise KeyError(f"evidence artifact {normalized!r} not found") from error
        return EvidenceArtifact(normalized, content, media_type)

    def _episode_event_ids(self, project_id: str, episode_index: int) -> tuple[str, ...]:
        candidates = []
        for finding in self._projects.filter_summary_normalized(project_id):
            event = finding.event
            if not isinstance(event, events.AuditEvent):
                continue
            if event.scope != "episode" or str(event.episode_id) != str(episode_index):
                continue
            if event.dataset_id == project_id:
                candidates.append(event.event_id)
        resolved, _unresolved = instructions.resolve_event_links(
            candidates, self._known_event_ids(project_id)
        )
        return resolved

    def _producer_declaration(self, producer: models.ProducerDeclaration) -> dict[str, Any]:
        return producer.as_dict()

    def _field_dictionary_basis(self, project_id: str) -> models.FieldDictionaryBasis:
        """Resolve the project's dictionary reference into an annotation basis."""
        config_getter = getattr(self._projects, "filter_config", None)
        if not callable(config_getter):
            return models.FieldDictionaryBasis(
                None,
                None,
                None,
                "unavailable",
                "project service cannot supply field rules for annotation production",
            )
        config = config_getter(project_id)
        profile = getattr(config, "field_rules", None)
        dictionary_id = getattr(profile, "dictionary_id", None)
        if dictionary_id is None:
            return models.FieldDictionaryBasis(
                None,
                None,
                None,
                "unavailable",
                "no field dictionary reference is configured for annotation production",
            )
        dictionary_version = getattr(profile, "dictionary_version", None)
        dictionary_digest = getattr(profile, "dictionary_digest", None)
        resolver = getattr(self._projects, "resolve_field_dictionary", None)
        if not callable(resolver):
            return models.FieldDictionaryBasis(
                dictionary_id,
                dictionary_version,
                dictionary_digest,
                "unavailable",
                "project service cannot resolve field dictionary references",
            )
        resolution = resolver(
            project_id,
            dictionary_id,
            dictionary_version,
            dictionary_digest,
        )
        if resolution.dictionary is None:
            return models.FieldDictionaryBasis(
                dictionary_id,
                dictionary_version,
                dictionary_digest,
                "unavailable",
                resolution.error or "field dictionary reference could not be resolved",
            )
        dictionary = resolution.dictionary
        declarations = tuple(
            models.FieldDeclarationRef(
                path=declaration.path,
                unit=declaration.unit,
                axis=declaration.axis,
                sampling_rate_hz=declaration.sampling_rate_hz,
                action_target=declaration.action_target,
            )
            for declaration in dictionary.fields
        )
        resolved_basis = models.FieldDictionaryBasis(
            dictionary.dictionary_id,
            dictionary.version,
            dictionary.content_digest(),
            "resolved",
            "",
            declarations,
        )
        limitation = generator.field_dictionary_limitation(resolved_basis)
        if limitation is not None:
            return models.FieldDictionaryBasis(
                resolved_basis.dictionary_id,
                resolved_basis.dictionary_version,
                resolved_basis.dictionary_digest,
                "missing_declaration",
                limitation,
                declarations,
            )
        return resolved_basis

    def _deterministic_producer(self) -> models.ProducerDeclaration:
        return models.ProducerDeclaration(
            name="deterministic-stage",
            kind="deterministic",
            inputs=("observation.state", "action"),
            output="stage/subgoal/outcome",
            confidence_semantics="gripper open/close and displacement anchors",
            source="label-timeline-service",
        )

    def _semantic_result(
        self,
        project_id: str,
        episode_index: int,
        anchors: tuple[generator.StageAnchor, ...],
        frames: tuple[generator.TrajectoryFrame, ...],
        declarations: tuple[instructions.InstructionDeclaration, ...],
    ) -> LabelTimelineSemanticResult:
        reader = self._projects.reader(project_id)
        settings = self._projects.vlm_settings(project_id)
        result = LabelTimelineVlmAdapter(
            reader, episode_index, settings, anchors, frames, declarations
        ).analyze()
        if result.available and result.producer is not None:
            self._registry.register(self._producer_declaration(result.producer))
        return result

    def _producer_versions(
        self,
        producer: models.ProducerDeclaration,
        override: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        declaration = self._producer_declaration(producer)
        if override:
            for key in _PRODUCER_VERSION_KEYS:
                if key in override:
                    declaration["provenance"][key] = override[key]
        result = validate_declaration(declaration)
        if not result.valid:
            raise ValueError(f"producer declaration is invalid: {result.first_error}")
        versions = dict(declaration["provenance"])
        versions["kind"] = declaration["kind"]
        versions["declaration"] = declaration
        return versions

    def _thumbnail_timestamp(
        self,
        evidence: Mapping[str, Any],
        frames: tuple[generator.TrajectoryFrame, ...],
    ) -> float | None:
        seconds = evidence.get("start_seconds")
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
            return float(seconds)
        frame = evidence.get("start_frame")
        if isinstance(frame, int):
            matches = [item.timestamp for item in frames if item.frame_index == frame]
            return matches[0] if matches else None
        return None

    def _write_thumbnail(
        self,
        video_path: Path | None,
        timestamp: float | None,
        cache: dict[tuple[str, float], str | None],
    ) -> str | None:
        if video_path is None or timestamp is None:
            return None
        key = (str(video_path), round(timestamp, 3))
        if key in cache:
            return cache[key]
        try:
            image = extract_video_frame_jpeg(video_path, timestamp, 320)
        except Exception:  # noqa: BLE001 - evidence artifacts are optional when decoding fails
            cache[key] = None
            return None
        digest = hashlib.sha256(image).hexdigest()
        reference = f"artifacts/label-timeline/evidence/{digest}.jpg"
        target = self._root / reference
        if not target.exists():
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(image)
            except OSError:
                cache[key] = None
                return None
        cache[key] = reference
        return reference

    def _resolve_item_evidence(
        self,
        item: dict[str, Any],
        semantic_key: str | None,
        frame_count: int,
        cache: dict[tuple[str, float], str | None],
        video_path: Path | None,
    ) -> None:
        evidence = item.get("evidence")
        if not isinstance(evidence, dict):
            return
        timestamp = self._thumbnail_timestamp(evidence, ())
        reference = self._write_thumbnail(video_path, timestamp, cache)
        if reference:
            evidence["artifact_ref"] = reference
        resolution = resolve_evidence(
            item,
            artifact_exists=self._artifact_exists,
            frame_count=frame_count,
        )
        updated = resolution.apply(item, semantic_key)
        item.clear()
        item.update(updated)

    def _attach_evidence_paths(
        self,
        timeline: dict[str, Any],
        reader: Any,
        episode: Any,
        frames: tuple[generator.TrajectoryFrame, ...],
    ) -> None:
        video_path = VlmTaskSuccessEvaluator()._select_video_path(reader.root, episode.video_files)
        cache: dict[tuple[str, float], str | None] = {}
        frame_count = len(frames)
        groups: tuple[tuple[str, str | None], ...] = (
            ("stages", "name"),
            ("subgoals", "status"),
            ("mistakes", "type"),
            ("instruction_verifications", "verdict"),
        )
        for key, semantic_key in groups:
            for item in timeline.get(key, []):
                if not isinstance(item, dict):
                    continue
                self._resolve_item_evidence(item, semantic_key, frame_count, cache, video_path)
                recovery = item.get("recovery")
                if isinstance(recovery, dict):
                    self._resolve_item_evidence(recovery, None, frame_count, cache, video_path)
        outcome = timeline.get("outcome")
        if isinstance(outcome, dict):
            self._resolve_item_evidence(outcome, "status", frame_count, cache, video_path)

    def produce(
        self,
        project_id: str,
        episode_index: int,
        *,
        semantic: LabelTimelineSemanticResult | None = None,
        producer_override: Mapping[str, Any] | None = None,
        publish_current: bool = True,
    ) -> TimelineProduction:
        """Produce, validate and publish a v1 timeline for one episode."""
        self._projects.project(project_id)
        reader = self._projects.reader(project_id)
        episode = reader.episode(episode_index)
        raw_frames = reader.read_episode_frames(episode_index)
        frames = tuple(
            generator.TrajectoryFrame(
                frame_index=frame.frame_index,
                timestamp=frame.timestamp,
                state=tuple(float(value) for value in frame.observation_state),
                action=tuple(float(value) for value in frame.action),
            )
            for frame in raw_frames
        )
        episode_id = self.episode_id(project_id, episode_index)
        deterministic = self._deterministic_producer()
        self._registry.register(self._producer_declaration(deterministic))

        declarations = tuple(
            instructions.InstructionDeclaration(
                reference=f"task-{index}",
                text=task,
                declared_language=None,
                declared_task_type=None,
            )
            for index, task in enumerate(episode.tasks)
        )
        field_basis = self._field_dictionary_basis(project_id)
        anchors = generator.derive_stage_anchors(frames, field_basis=field_basis)
        semantic_result = semantic or self._semantic_result(
            project_id, episode_index, anchors, frames, declarations
        )
        producer = semantic_result.producer or deterministic
        if producer_override:
            declaration = self._producer_declaration(producer)
            for key in _PRODUCER_VERSION_KEYS:
                if key in producer_override:
                    declaration["provenance"][key] = producer_override[key]
            producer = models.ProducerDeclaration.from_dict(declaration)
            self._registry.register(self._producer_declaration(producer))

        stages = generator.stages_from_anchors(anchors, producer)
        if semantic_result.available and semantic_result.stage_names:
            stages = generator.apply_stage_names(
                stages, anchors, semantic_result.stage_names, producer
            )
        subgoals = generator.derive_subgoals(
            anchors,
            frames,
            producer,
            field_basis=field_basis,
        )
        outcome = generator.derive_outcome(subgoals, producer)
        mistakes = generator.annotate_mistakes(
            semantic_result.mistakes if semantic_result.available else (), producer
        )
        verifier: SemanticVerifierLike | None
        if semantic_result.available:
            verifier = _MappedVerifier(semantic_result.verdicts)
        else:
            verifier = instructions.UnavailableVerifier(
                semantic_result.reason or "vlm provider is unavailable"
            )
        verifications = instructions.verify_instructions(declarations, verifier, producer)
        if semantic_result.available and semantic_result.score:
            score_value, score_reason = semantic_result.score
            execution = generator.build_execution_score(score_value, producer.name, score_reason)
        else:
            limitation = (
                f"no execution score producer: {semantic_result.reason}"
                if semantic_result.reason
                else "no execution score producer was recorded"
            )
            execution = generator.build_execution_score(None, None, limitation)

        canonical_inputs = generator.timeline_inputs(episode_id, frames)
        timeline = models.LabelTimeline(
            episode_id=episode_id,
            label_version="0" * 64,
            artifact_ref="artifacts/label-timeline/pending.json",
            producer_identity=producer.name,
            canonical_inputs=canonical_inputs,
            stages=stages,
            subgoals=subgoals,
            mistakes=mistakes,
            outcome=outcome,
            execution_score=execution,
            linked_event_ids=self._episode_event_ids(project_id, episode_index),
            instruction_verifications=verifications,
            field_dictionary=field_basis,
        ).as_dict()
        self._attach_evidence_paths(timeline, reader, episode, frames)

        result = validator.validate_document(
            timeline,
            known_event_ids=self._known_event_ids(project_id),
            artifact_exists=self._artifact_exists,
            frame_count=len(frames),
        )
        if not result.valid:
            raise ValueError(f"generated timeline is invalid: {result.first_error}")

        published = self._packages.publish(
            timeline,
            producer_identity=producer.name,
            producer_versions=self._producer_versions(producer, producer_override),
            canonical_inputs=canonical_inputs,
            set_current=publish_current,
        )
        artifact = self._packages.resolve(published.reference)
        evidence_paths = collect_evidence_paths(artifact["timeline"])
        summary = {
            "view": _LEGACY_SUMMARY_VIEW,
            "reference": published.reference,
            "label_version": published.label_version,
            "episode_id": episode_id,
            "evidence_paths": list(evidence_paths),
        }
        writeback: dict[str, Any] = {"status": "skipped", "reason": "replay does not write back"}
        if publish_current:
            persister = getattr(self._projects, "persist_timeline_summary", None)
            writeback = (
                persister(project_id, episode_index, summary)
                if persister
                else {"status": "skipped", "reason": "project service has no summary writer"}
            )
        else:
            self._projects.remember_timeline_summary(project_id, episode_index, summary)
        attach_cost = getattr(self._projects, "attach_labeling_cost", None)
        if attach_cost and semantic_result.available:
            project_settings = getattr(self._projects, "vlm_settings", None)
            vlm_settings = project_settings(project_id) if project_settings else None
            attach_cost(
                project_id,
                episode_index,
                semantic_result.token_usage,
                prompt=vlm_settings.prompt if vlm_settings else "",
                image_count=semantic_result.image_count or 0,
                duration_seconds=episode.duration_seconds,
            )
        return TimelineProduction(
            artifact["timeline"],
            published.reference,
            published.label_version,
            artifact,
            evidence_paths,
            writeback,
        )

    def read(self, project_id: str, episode_index: int) -> dict[str, Any]:
        """Read the current timeline, failing explicitly when none was produced."""
        self._projects.project(project_id)
        reference = self._packages.current_ref(self.episode_id(project_id, episode_index))
        if reference is None:
            raise KeyError(f"no label timeline for project {project_id} episode {episode_index}")
        return self._packages.resolve(reference)["timeline"]

    def current_producer_snapshot(
        self, project_id: str, episode_index: int
    ) -> dict[str, Any] | None:
        """Return the current v1 timeline producer metadata, or None when unavailable."""
        episode_id = self.episode_id(project_id, episode_index)
        try:
            reference = self._packages.current_ref(episode_id)
            if reference is None:
                return None
            package = self._packages.resolve(reference)
            timeline = package.get("timeline")
            if not isinstance(timeline, Mapping) or timeline.get("episode_id") != episode_id:
                return None
            versions = package.get("producer_versions")
            if not isinstance(versions, Mapping):
                return None
        except (store.TimelinePackageError, OSError, ValueError):
            return None
        declaration = versions.get("declaration")
        provenance: Mapping[str, Any] = {}
        if isinstance(declaration, Mapping):
            raw_provenance = declaration.get("provenance")
            if isinstance(raw_provenance, Mapping):
                provenance = raw_provenance
            kind = declaration.get("kind")
            name = declaration.get("name")
        else:
            kind = versions.get("kind")
            name = package.get("producer_identity")
            provenance = versions
        return {
            "source": "label_timeline",
            "kind": kind,
            "name": name or package.get("producer_identity"),
            "version": versions.get("version"),
            "model_name": provenance.get("model"),
            "model_version": provenance.get("model_version"),
            "prompt_version": provenance.get("prompt_version"),
        }

    def _iter_annotation_items(self, timeline: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
        items: list[Mapping[str, Any]] = []
        for key in (
            "stages",
            "subgoals",
            "mistakes",
            "instruction_verifications",
            "object_states",
            "target_frames",
            "multimodal_evidence",
        ):
            for item in timeline.get(key) or []:
                if not isinstance(item, Mapping):
                    continue
                items.append(item)
                if key == "mistakes":
                    recovery = item.get("recovery")
                    if isinstance(recovery, Mapping):
                        items.append(recovery)
                if key == "object_states":
                    for transition in item.get("transitions") or []:
                        if isinstance(transition, Mapping):
                            items.append(transition)
        outcome = timeline.get("outcome")
        if isinstance(outcome, Mapping):
            items.append(outcome)
        return tuple(items)

    def _export_evidence_error(self, timeline: Mapping[str, Any]) -> str | None:
        for reference in collect_evidence_paths(timeline):
            if not self._artifact_exists(reference):
                return f"evidence artifact does not resolve: {reference}"
        for item in self._iter_annotation_items(timeline):
            evidence = item.get("evidence")
            if not isinstance(evidence, Mapping):
                continue
            if evidence.get("resolved") is False:
                unresolved = [
                    str(reason)
                    for reason in (evidence.get("unresolved_references") or [])
                    if str(reason).strip()
                ]
                detail = "; ".join(unresolved) if unresolved else "evidence is unresolved"
                return f"unresolved export evidence: {detail}"
        return None

    def _package_raw_sha256(self, reference: str) -> str:
        target = (self._root / reference).resolve()
        if target == self._root or self._root not in target.parents:
            raise ValueError(
                f"label_package: package reference escapes the artifact root: {reference!r}"
            )
        try:
            data = target.read_bytes()
        except OSError as error:
            raise ValueError(
                f"label_package: package {reference} could not be read: {error}"
            ) from error
        return hashlib.sha256(data).hexdigest()

    def _validate_package_contents(
        self,
        project_id: str,
        episode_index: int,
        reference: str,
    ) -> tuple[dict[str, Any], LabelPackageEvidence]:
        self._projects.project(project_id)
        reader = self._projects.reader(project_id)
        episode = reader.episode(episode_index)
        episode_id = self.episode_id(project_id, episode_index)
        try:
            package = self._packages.resolve(reference)
        except store.TimelinePackageError as error:
            raise ValueError(f"label_package: {error}") from error
        timeline = package.get("timeline")
        if not isinstance(timeline, Mapping):
            raise store.TimelinePackageError(
                "label_package: timeline package is missing a timeline document"
            )
        if timeline.get("episode_id") != episode_id:
            raise ValueError(
                f"label_package: timeline package {reference} belongs to "
                f"{timeline.get('episode_id')!r}, not {episode_id!r}"
            )
        producer_identity = package.get("producer_identity")
        producer_versions = package.get("producer_versions")
        if not isinstance(producer_identity, str) or not producer_identity:
            raise ValueError("label_package: timeline package is missing producer_identity")
        if not isinstance(producer_versions, Mapping):
            raise store.TimelinePackageError(
                "label_package: timeline package is missing producer_versions"
            )
        known_event_ids = self._known_event_ids(project_id)
        frame_count = int(episode.length)
        validation = validator.validate_document(
            timeline,
            known_event_ids=known_event_ids,
            artifact_exists=self._artifact_exists,
            frame_count=frame_count,
        )
        if not validation.valid:
            raise ValueError(
                f"label_package: timeline validation failed: {validation.first_error}"
            )
        evidence_error = self._export_evidence_error(timeline)
        if evidence_error:
            raise ValueError(f"label_package: {evidence_error}")
        label_version = package.get("label_version")
        if not isinstance(label_version, str) or not label_version:
            raise ValueError("label_package: timeline package is missing label_version")
        sha256 = self._package_raw_sha256(reference)
        return package, LabelPackageEvidence(reference, label_version, sha256)

    def current_label_package(
        self,
        project_id: str,
        episode_index: int,
    ) -> LabelPackageEvidence | None:
        """Return the validated current published label package, or None when absent."""
        self._projects.project(project_id)
        self._projects.reader(project_id).episode(episode_index)
        episode_id = self.episode_id(project_id, episode_index)
        reference = self._packages.current_ref(episode_id)
        if reference is None:
            return None
        _, evidence = self._validate_package_contents(
            project_id, episode_index, reference
        )
        return evidence

    def verify_label_package(
        self,
        project_id: str,
        episode_index: int,
        reference: str,
        *,
        expected_sha256: str,
        label_version: str | None = None,
    ) -> LabelPackageEvidence:
        """Re-verify a stored package reference selected by an archive bundle."""
        self._projects.project(project_id)
        self._projects.reader(project_id).episode(episode_index)
        episode_id = self.episode_id(project_id, episode_index)
        if reference not in self._packages.history(episode_id):
            raise ValueError(
                f"label_package: package {reference} is not recorded for "
                f"project {project_id} episode {episode_index}"
            )
        _, evidence = self._validate_package_contents(
            project_id, episode_index, reference
        )
        if evidence.sha256 != expected_sha256:
            raise ValueError(
                f"label_package: content hash mismatch for package {reference}"
            )
        if label_version is not None and evidence.label_version != label_version:
            raise ValueError(
                f"label_package: version {evidence.label_version!r} does not match "
                f"recorded version {label_version!r}"
            )
        return evidence

    def export(
        self,
        project_id: str,
        episode_index: int,
        *,
        format: str = "json",
        reference: str | None = None,
    ) -> labeling_export.ExportArtifact:
        """Export one validated timeline package without mutating stored state."""
        if format not in labeling_export.SUPPORTED_EXPORT_FORMATS:
            raise ValueError(f"unsupported export format: {format}")
        self._projects.project(project_id)
        reader = self._projects.reader(project_id)
        episode = reader.episode(episode_index)
        episode_id = self.episode_id(project_id, episode_index)

        if reference is None:
            selected = self._packages.current_ref(episode_id)
            if selected is None:
                raise KeyError(
                    f"no label timeline for project {project_id} episode {episode_index}"
                )
        else:
            history = self._packages.history(episode_id)
            if reference not in history:
                raise KeyError(
                    f"label timeline package {reference} is not recorded for "
                    f"project {project_id} episode {episode_index}"
                )
            selected = reference

        package = self._packages.resolve(selected)
        timeline = package.get("timeline")
        if not isinstance(timeline, Mapping):
            raise store.TimelinePackageError("timeline package is missing a timeline document")
        if timeline.get("episode_id") != episode_id:
            raise ValueError(
                f"timeline package {selected} belongs to {timeline.get('episode_id')!r}, "
                f"not {episode_id!r}"
            )
        producer_identity = package.get("producer_identity")
        producer_versions = package.get("producer_versions")
        if not isinstance(producer_identity, str) or not producer_identity:
            raise store.TimelinePackageError("timeline package is missing producer_identity")
        if not isinstance(producer_versions, Mapping):
            raise store.TimelinePackageError("timeline package is missing producer_versions")

        known_event_ids = self._known_event_ids(project_id)
        frame_count = int(episode.length)
        validation = validator.validate_document(
            timeline,
            known_event_ids=known_event_ids,
            artifact_exists=self._artifact_exists,
            frame_count=frame_count,
        )
        if not validation.valid:
            raise ValueError(f"timeline export validation failed: {validation.first_error}")
        evidence_error = self._export_evidence_error(timeline)
        if evidence_error:
            raise ValueError(evidence_error)

        sidecar_notes = build_companion_payload(
            load_export_sidecar_notes(
                reader.root,
                episode_index=episode_index,
            )
        )
        from ..governance.annotation import build_dense_fields_view

        export_timeline = dict(timeline)
        export_timeline["dense_fields"] = build_dense_fields_view(timeline)
        artifact = labeling_export.export_timeline(
            export_timeline,
            reference=selected,
            producer_identity=producer_identity,
            producer_versions=producer_versions,
            format=format,
            episode_index=episode_index,
            sidecar_notes=sidecar_notes,
        )
        if format == "json":
            assembled = json.loads(artifact.content.decode("utf-8"))
            exported_timeline = assembled.get("timeline")
            exported_validation = validator.validate_document(
                exported_timeline,
                known_event_ids=known_event_ids,
                artifact_exists=self._artifact_exists,
                frame_count=frame_count,
            )
            if not exported_validation.valid:
                raise ValueError(
                    "exported timeline validation failed: "
                    f"{exported_validation.first_error}"
                )
        return artifact

    def replay(
        self,
        project_id: str,
        episode_index: int,
        *,
        reference: str | None = None,
        producer_version: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Re-run a recorded producer version without replacing the current package."""
        episode_id = self.episode_id(project_id, episode_index)
        selected = reference or self._packages.current_ref(episode_id)
        if selected is None:
            raise KeyError(f"no label timeline for project {project_id} episode {episode_index}")
        package = self._packages.resolve(selected)
        declaration = dict((package.get("producer_versions") or {}).get("declaration") or {})
        if not declaration:
            plan = ReplayPlan(
                str(package.get("producer_identity", "")),
                str((package.get("producer_versions") or {}).get("version", "")),
                tuple(package.get("canonical_inputs", ())),
                False,
                "recorded producer declaration is missing",
            )
            return {
                "reference": selected,
                "current_ref": self._packages.current_ref(episode_id),
                "replay": plan.as_dict(),
                "semantic": {"available": False, "reason": plan.unavailable_reason},
            }
        if producer_version:
            provenance = dict(declaration.get("provenance") or {})
            for key in _PRODUCER_VERSION_KEYS:
                if key in producer_version:
                    provenance[key] = producer_version[key]
            declaration["provenance"] = provenance
        validation = validate_declaration(declaration)
        if not validation.valid:
            plan = ReplayPlan(
                str(declaration.get("name", "")),
                "",
                tuple(package.get("canonical_inputs", ())),
                False,
                f"invalid recorded producer: {validation.first_error}",
            )
            return {
                "reference": selected,
                "current_ref": self._packages.current_ref(episode_id),
                "replay": plan.as_dict(),
                "semantic": {"available": False, "reason": plan.unavailable_reason},
            }
        self._registry.register(declaration)
        plan = self._registry.plan_replay(package)
        if not plan.available:
            return {
                "reference": selected,
                "current_ref": self._packages.current_ref(episode_id),
                "replay": plan.as_dict(),
                "semantic": {"available": False, "reason": plan.unavailable_reason},
            }

        declared_producer = models.ProducerDeclaration.from_dict(declaration)
        semantic = LabelTimelineSemanticResult(
            True,
            None,
            declared_producer if declared_producer.kind == "model" else None,
        )
        if declared_producer.kind == "model":
            reader = self._projects.reader(project_id)
            episode = reader.episode(episode_index)
            frames = tuple(
                generator.TrajectoryFrame(
                    frame_index=frame.frame_index,
                    timestamp=frame.timestamp,
                    state=tuple(float(value) for value in frame.observation_state),
                    action=tuple(float(value) for value in frame.action),
                )
                for frame in reader.read_episode_frames(episode_index)
            )
            anchors = generator.derive_stage_anchors(
                frames,
                field_basis=self._field_dictionary_basis(project_id),
            )
            declarations = tuple(
                instructions.InstructionDeclaration(reference=f"task-{index}", text=task)
                for index, task in enumerate(episode.tasks)
            )
            discovered = self._semantic_result(
                project_id, episode_index, anchors, frames, declarations
            )
            semantic = LabelTimelineSemanticResult(
                discovered.available,
                discovered.reason,
                declared_producer,
                discovered.stage_names,
                discovered.verdicts,
                discovered.mistakes,
                discovered.score,
            )
        produced = self.produce(
            project_id,
            episode_index,
            semantic=semantic,
            producer_override=declaration["provenance"],
            publish_current=False,
        )
        replayed = self._packages.resolve(produced.reference)
        return {
            "reference": produced.reference,
            "current_ref": self._packages.current_ref(episode_id),
            "replay": self._registry.plan_replay(replayed).as_dict(),
            "semantic": {
                "available": semantic.available,
                "reason": semantic.reason,
            },
        }

    def legacy_view(self, project_id: str, episode_index: int) -> dict[str, Any]:
        """Expose dataset-provided subtasks as a read-only legacy view."""
        reader = self._projects.reader(project_id)
        episode = reader.episode(episode_index)
        subtasks = [
            dict(item)
            for item in (episode.subtasks or [])
            if not (isinstance(item, dict) and item.get("view") == _LEGACY_SUMMARY_VIEW)
        ]
        return models.legacy_view(
            self.episode_id(project_id, episode_index),
            subtasks,
            _MISSING_V1_FIELDS,
        )
