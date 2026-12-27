"""Project-scoped delivery compliance, graded authorization and packaging."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import ConfigDict, Field

from robot_data_studio.quality.delivery_compliance import (
    FIDELITY_STATUSES,
    GRADES,
    PRICING_OUT_OF_SCOPE,
    REQUIRED_PACKAGE_MEMBERS,
    SOURCES,
    UNCLASSIFIED,
    AuditFinding,
    DeliveryComplianceError,
    DimensionEvidence,
    PackageError,
    aggregate_audit,
    assemble_delivery_package,
    authorize_graded_access,
    build_data_card,
    build_self_check,
    grading_basis_for,
    pricing_response,
)
from robot_data_studio.quality.motioncore_signals import MotionCoreSignalStore

from .common import (
    GovernanceConflictError,
    GovernanceForbiddenError,
    GovernanceNotFoundError,
    GovernanceUnavailableError,
    GovernanceValidationError,
    GovernanceWritePayload,
    build_audit_event,
    parse_model_payload,
    parse_write_payload,
    utc_now,
    validate_confirmation,
)
from .storage import GovernanceJsonStore, read_json_artifact

DELIVERY_DIR = "governance/delivery"


class DeliveryAuthorizationBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    grade: Any = Field(default=None)


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GovernanceValidationError(f"{field} must be a non-empty string", field=field)
    return value.strip()


def _actor_label(actor: Any) -> str:
    return str(
        getattr(actor, "name", None)
        or getattr(actor, "email", None)
        or getattr(actor, "uuid", None)
        or "authenticated-user"
    )


class DeliveryGovernanceService:
    def __init__(self, projects: Any) -> None:
        self.projects = projects

    # ── paths and stores ────────────────────────────────────────────────
    def _project_dir(self, project_id: str) -> Path:
        return self.projects.project_artifact_dir(project_id)

    def _store(self, project_id: str, relative: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(
            self._project_dir(project_id), f"{DELIVERY_DIR}/{relative}"
        )

    def _read_optional(
        self, project_id: str, relative: str
    ) -> tuple[dict[str, Any] | None, str | None]:
        result = self._store(project_id, relative).read()
        if result.status == "unavailable":
            return None, result.reason or f"{relative} is unavailable"
        if result.status != "recorded":
            return None, None
        return dict(result.data), None

    @staticmethod
    def authorization_target(project_id: str) -> str:
        return f"{project_id}/delivery/authorization"

    @staticmethod
    def package_target(project_id: str) -> str:
        return f"{project_id}/delivery/package"

    # ── project facts ───────────────────────────────────────────────────
    def _project(self, project_id: str) -> Any:
        try:
            return self.projects.project(project_id)
        except KeyError as error:
            raise GovernanceNotFoundError(f"Project {project_id!r} not found") from error

    def _provenance(self, project_id: str) -> list[dict[str, Any]]:
        try:
            return list(self.projects.provenance_index(project_id))
        except KeyError as error:
            raise GovernanceNotFoundError(f"Project {project_id!r} not found") from error

    def _dataset_source(self, project_id: str) -> str:
        records = self._provenance(project_id)
        if not records:
            return UNCLASSIFIED
        origins = {
            record.get("origin")
            if record.get("origin") in SOURCES
            else UNCLASSIFIED
            for record in records
        }
        if origins == {"real"}:
            return "real"
        if origins == {"synthetic"}:
            return "synthetic"
        if origins <= {"real", "synthetic", "mixed"} and "unclassified" not in origins:
            return "mixed" if len(origins) > 1 or "mixed" in origins else next(iter(origins))
        return UNCLASSIFIED

    def _dataset_provenance_reference(
        self, project_id: str
    ) -> tuple[str | None, str | None]:
        records = self._provenance(project_id)
        refs = {
            (record.get("provenance_ref"), record.get("provenance_sha256"))
            for record in records
            if isinstance(record.get("provenance_ref"), str)
            and record.get("provenance_ref")
            and isinstance(record.get("provenance_sha256"), str)
            and record.get("provenance_sha256")
        }
        if len(refs) == 1:
            ref, digest = next(iter(refs))
            return str(ref), str(digest)
        return None, None

    # ── findings resolution ─────────────────────────────────────────────
    def _recorded_findings(
        self, project_id: str, raw: Any
    ) -> tuple[list[AuditFinding], str | None]:
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return [], "recorded findings must be a list"
        self._project(project_id)
        findings: list[AuditFinding] = []
        for position, entry in enumerate(raw):
            if not isinstance(entry, Mapping):
                return [], f"recorded finding {position} must be an object"
            values = (
                entry.get("scene"),
                entry.get("task"),
                entry.get("severity"),
                entry.get("code"),
                entry.get("at"),
            )
            if not all(isinstance(value, str) and value for value in values):
                return [], f"recorded finding {position} is missing required fields"
            source = entry.get("source")
            if not isinstance(source, str) or source not in SOURCES:
                source = UNCLASSIFIED
            findings.append(
                AuditFinding(
                    dataset_id=project_id,
                    scene=str(values[0]),
                    task=str(values[1]),
                    source=source,
                    severity=str(values[2]),
                    code=str(values[3]),
                    at=str(values[4]),
                )
            )
        if findings:
            return findings, None
        return findings, None

    def _derived_findings(
        self, project_id: str
    ) -> tuple[list[AuditFinding], str, str | None]:
        project_dir = self._project_dir(project_id)
        cleaning_path = project_dir / "cleaning_state.json"
        filter_path = project_dir / "filter_summary.json"
        if not cleaning_path.exists() and not filter_path.exists():
            return (
                [],
                "unavailable",
                "no audit findings or evaluated quality results are recorded for this project",
            )
        project = self._project(project_id)
        provenance = {
            record["episode_index"]: record for record in self._provenance(project_id)
        }
        scene = project.scene or "unrecorded"
        findings: list[AuditFinding] = []

        if cleaning_path.exists():
            result = read_json_artifact(cleaning_path)
            if result.status == "unavailable":
                return [], "unavailable", result.reason or "cleaning state is unavailable"
            if result.status == "recorded":
                raw_results = result.data.get("results", [])
                if not isinstance(raw_results, list):
                    return [], "unavailable", "cleaning state results are corrupt"
                for raw in raw_results:
                    if not isinstance(raw, Mapping):
                        continue
                    episode_index = raw.get("episode_index")
                    if isinstance(episode_index, bool) or not isinstance(episode_index, int):
                        continue
                    origin = provenance.get(episode_index, {}).get("origin", UNCLASSIFIED)
                    if origin not in SOURCES:
                        origin = UNCLASSIFIED
                    at = str(raw.get("updated_at") or "")
                    for finding in raw.get("findings", []) or []:
                        if not isinstance(finding, Mapping):
                            continue
                        code = finding.get("code")
                        severity = finding.get("severity")
                        if not isinstance(code, str) or not isinstance(severity, str):
                            continue
                        findings.append(
                            AuditFinding(
                                dataset_id=project_id,
                                scene=scene,
                                task=project.task_version or "unrecorded",
                                source=origin,
                                severity=severity,
                                code=code,
                                at=at or "unrecorded",
                            )
                        )
        if filter_path.exists():
            result = read_json_artifact(filter_path)
            if result.status == "unavailable":
                return [], "unavailable", result.reason or "filter summary is unavailable"
            if result.status == "recorded":
                episodes = result.data.get("episodes", [])
                if not isinstance(episodes, list):
                    return [], "unavailable", "filter summary episodes are corrupt"
                for raw in episodes:
                    if not isinstance(raw, Mapping):
                        continue
                    episode_index = raw.get("episode_index")
                    if isinstance(episode_index, bool) or not isinstance(episode_index, int):
                        continue
                    origin = provenance.get(episode_index, {}).get("origin", UNCLASSIFIED)
                    if origin not in SOURCES:
                        origin = UNCLASSIFIED
                    for finding in raw.get("critical_findings", []) or []:
                        if not isinstance(finding, Mapping):
                            continue
                        code = finding.get("code")
                        severity = finding.get("severity")
                        if not isinstance(code, str) or not isinstance(severity, str):
                            continue
                        findings.append(
                            AuditFinding(
                                dataset_id=project_id,
                                scene=scene,
                                task=project.task_version or "unrecorded",
                                source=origin,
                                severity=severity,
                                code=code,
                                at="unrecorded",
                            )
                        )
        status = "recorded" if findings else "evaluated_empty"
        return findings, status, None

    def _resolve_findings(
        self, project_id: str
    ) -> tuple[list[AuditFinding], str, str | None]:
        document, error = self._read_optional(project_id, "findings.json")
        if error is not None:
            return [], "unavailable", error
        if document is not None:
            findings, finding_error = self._recorded_findings(
                project_id, document.get("findings", [])
            )
            if finding_error is not None:
                return [], "unavailable", finding_error
            return findings, ("recorded" if findings else "evaluated_empty"), None
        return self._derived_findings(project_id)

    # ── audit dashboard ─────────────────────────────────────────────────
    def audit_dashboard(
        self,
        project_id: str,
        *,
        source: str | None = None,
        task: str | None = None,
        scene: str | None = None,
        severity: str | None = None,
    ) -> dict[str, Any]:
        if source is not None and source not in SOURCES:
            raise GovernanceValidationError(
                f"source must be one of {SOURCES}", field="source"
            )
        for label, value in (("task", task), ("scene", scene), ("severity", severity)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise GovernanceValidationError(
                    f"{label} filter must be a non-empty string", field=label
                )
        findings, findings_status, reason = self._resolve_findings(project_id)
        filters = {
            "dataset_id": project_id,
            "scene": scene,
            "task": task,
            "source": source,
            "severity": severity,
        }
        if findings_status == "unavailable":
            return {
                "status": "unavailable",
                "reason": reason,
                "filters": filters,
                "total": None,
                "by_source": {},
                "by_severity": {},
                "by_task": {},
                "by_scene": {},
                "trend": {},
            }
        dashboard = aggregate_audit(
            findings,
            dataset_id=project_id,
            scene=scene,
            task=task,
            source=source,
            severity=severity,
        )
        return {
            "status": findings_status,
            "reason": None,
            **dashboard.as_dict(),
        }

    # ── data card ───────────────────────────────────────────────────────
    def data_card(self, project_id: str) -> dict[str, Any]:
        project = self._project(project_id)
        override, error = self._read_optional(project_id, "data-card.json")
        if error is not None:
            return {
                "status": "unavailable",
                "reason": error,
                "dataset_id": project_id,
            }
        findings, findings_status, findings_reason = self._resolve_findings(project_id)
        if findings_status == "unavailable":
            # The card can still show project metadata, but the issue distribution is
            # explicitly unavailable and never presented as zero issues.
            findings = []
        dataset = project.dataset
        if override is not None and "scale" in override:
            scale = override.get("scale")
        else:
            scale = {
                "total_episodes": dataset.total_episodes,
                "total_frames": dataset.total_frames,
                "fps": dataset.fps,
                "format": dataset.format,
                "robot_type": dataset.robot_type,
            }
        if override is not None and "scenes" in override:
            scenes = override.get("scenes")
        else:
            scenes = [project.scene] if project.scene else None
        if override is not None and "tasks" in override:
            tasks = override.get("tasks")
        else:
            try:
                episode_tasks = {
                    task
                    for episode in self.projects.reader(project_id).list_episodes()
                    for task in (episode.tasks or [])
                    if isinstance(task, str) and task
                }
            except (KeyError, ValueError):
                episode_tasks = set()
            tasks = sorted(episode_tasks) if episode_tasks else None
        if override is not None and "collection_conditions" in override:
            collection_conditions = override.get("collection_conditions")
        else:
            collection_conditions = None
        if override is not None and "sensors" in override:
            sensors = override.get("sensors")
        else:
            sensor_names = sorted(
                {
                    *[
                        item
                        for item in (dataset.video_keys or [])
                        if isinstance(item, str) and item
                    ],
                    *[
                        item
                        for item in (dataset.scalar_keys or [])
                        if isinstance(item, str) and item
                    ],
                }
            )
            sensors = sensor_names or None
        card = build_data_card(
            dataset_id=project_id,
            scale=scale if isinstance(scale, Mapping) else None,
            scenes=scenes if isinstance(scenes, Sequence) and not isinstance(scenes, str) else None,
            tasks=tasks if isinstance(tasks, Sequence) and not isinstance(tasks, str) else None,
            collection_conditions=(
                collection_conditions if isinstance(collection_conditions, Mapping) else None
            ),
            sensors=(
                sensors if isinstance(sensors, Sequence) and not isinstance(sensors, str) else None
            ),
            findings=findings,
        )
        response = {"status": "recorded", **card.as_dict()}
        if findings_status == "unavailable":
            response["issue_distribution_status"] = "unavailable"
            response["issue_distribution_reason"] = findings_reason
        elif findings_status == "evaluated_empty":
            response["issue_distribution_status"] = "evaluated_empty"
        else:
            response["issue_distribution_status"] = "recorded"
        return response

    # ── fidelity basis ──────────────────────────────────────────────────
    def _resolve_fidelity(self, project_id: str) -> dict[str, Any]:
        document, error = self._read_optional(project_id, "fidelity.json")
        if error is not None:
            return {"status": "unavailable", "reason": error}
        if document is not None:
            status = document.get("fidelity_status")
            if status not in FIDELITY_STATUSES:
                return {
                    "status": "unavailable",
                    "reason": "recorded fidelity_status is invalid",
                }
            value = document.get("fidelity_value")
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    return {
                        "status": "unavailable",
                        "reason": "recorded fidelity_value is not a number",
                    }
                value = float(value)
            reason = document.get("fidelity_reason")
            if reason is not None and not isinstance(reason, str):
                return {
                    "status": "unavailable",
                    "reason": "recorded fidelity_reason must be a string",
                }
            return {
                "fidelity_status": status,
                "fidelity_value": value,
                "fidelity_reason": reason,
            }
        try:
            summary = self.projects.cleaning_summary(project_id)
        except (KeyError, ValueError) as error:
            return {"status": "unavailable", "reason": str(error)}
        fidelity_items = [
            result.fidelity
            for result in summary.results
            if result.fidelity is not None
        ]
        if not fidelity_items:
            return {
                "fidelity_status": "unrecorded",
                "fidelity_value": None,
                "fidelity_reason": "no fidelity dimension is recorded for this project",
            }
        unavailable_reasons = sorted(
            {
                reason
                for item in fidelity_items
                if item.status == "unavailable"
                for reason in (item.unavailable_reasons or ["fidelity unavailable"])
            }
        )
        if any(item.status == "unavailable" for item in fidelity_items):
            return {
                "fidelity_status": "unavailable",
                "fidelity_value": None,
                "fidelity_reason": "; ".join(unavailable_reasons),
            }
        if all(item.status == "recorded" for item in fidelity_items):
            values = {item.value for item in fidelity_items}
            if len(values) == 1 and None not in values:
                return {
                    "fidelity_status": "recorded",
                    "fidelity_value": float(next(iter(values))),
                    "fidelity_reason": None,
                }
            return {
                "fidelity_status": "unverified",
                "fidelity_value": None,
                "fidelity_reason": "episode fidelity values differ or are incomplete",
            }
        return {
            "fidelity_status": "unverified",
            "fidelity_value": None,
            "fidelity_reason": "fidelity is not recorded for every episode",
        }

    def grading_basis(self, project_id: str) -> dict[str, Any]:
        self._project(project_id)
        fidelity = self._resolve_fidelity(project_id)
        if fidelity.get("status") == "unavailable":
            return {
                "status": "unavailable",
                "reason": fidelity.get("reason"),
                "source": self._dataset_source(project_id),
                "fidelity_status": "unavailable",
                "fidelity_value": None,
                "fidelity_reason": fidelity.get("reason"),
                "evidence_refs": [],
                "pricing": PRICING_OUT_OF_SCOPE,
                "pricing_response": pricing_response(),
            }
        source = self._dataset_source(project_id)
        provenance_ref, provenance_hash = self._dataset_provenance_reference(project_id)
        basis = grading_basis_for(
            {
                "source": source,
                "provenance_ref": provenance_ref,
                "provenance_hash": provenance_hash,
                "fidelity_status": fidelity["fidelity_status"],
                "fidelity_value": fidelity["fidelity_value"],
                "fidelity_reason": fidelity["fidelity_reason"],
            }
        ).as_dict()
        return {
            "status": "recorded",
            **basis,
            "pricing_response": pricing_response(),
        }

    # ── eight-dimension self-check ──────────────────────────────────────
    def _derived_rds_evidence(self, project_id: str) -> list[DimensionEvidence]:
        project = self._project(project_id)
        records = self._provenance(project_id)
        evidence: list[DimensionEvidence] = []
        if records:
            origins = {
                record.get("origin")
                if record.get("origin") in SOURCES
                else UNCLASSIFIED
                for record in records
            }
            conclusion = (
                "recorded"
                if origins <= {"real", "synthetic", "mixed"} and UNCLASSIFIED not in origins
                else "partial"
            )
            evidence.append(
                DimensionEvidence(
                    dimension="provenance",
                    source="rds",
                    conclusion=conclusion,
                    reference="provenance_index",
                    note=f"{len(records)} episodes",
                )
            )
        dataset = project.dataset
        sensors = sorted(
            {
                *[
                    item
                    for item in (dataset.video_keys or [])
                    if isinstance(item, str) and item
                ],
                *[
                    item
                    for item in (dataset.scalar_keys or [])
                    if isinstance(item, str) and item
                ],
            }
        )
        if sensors:
            evidence.append(
                DimensionEvidence(
                    dimension="sensor_coverage",
                    source="rds",
                    conclusion="recorded",
                    reference="dataset_metadata",
                    note=f"{len(sensors)} sensor channels",
                )
            )
        try:
            summary = self.projects.cleaning_summary(project_id)
        except (KeyError, ValueError):
            summary = None
        if summary is not None:
            reviewed = [
                result.episode_index
                for result in summary.results
                if result.review is not None
            ]
            if reviewed:
                evidence.append(
                    DimensionEvidence(
                        dimension="review_trace",
                        source="rds",
                        conclusion="recorded",
                        reference="cleaning_state",
                        note=f"{len(reviewed)} reviewed episodes",
                    )
                )
        fidelity = self._resolve_fidelity(project_id)
        if fidelity.get("status") == "unavailable":
            if fidelity.get("reason") not in {
                None,
                "no fidelity dimension is recorded for this project",
            }:
                evidence.append(
                    DimensionEvidence(
                        dimension="fidelity",
                        source="rds",
                        conclusion="unavailable",
                        reference="fidelity_basis",
                        note=str(fidelity.get("reason") or ""),
                    )
                )
        elif fidelity.get("fidelity_status") not in {None, "unrecorded"}:
            evidence.append(
                DimensionEvidence(
                    dimension="fidelity",
                    source="rds",
                    conclusion=str(fidelity["fidelity_status"]),
                    reference="fidelity_basis",
                    note=str(fidelity.get("fidelity_reason") or ""),
                )
            )
        return evidence

    def _derived_motioncore_evidence(
        self, project_id: str
    ) -> tuple[list[DimensionEvidence], str, str | None]:
        store = MotionCoreSignalStore(self._project_dir(project_id))
        production: list[tuple[int, Mapping[str, Any]]] = []
        mock_count = 0
        try:
            for episode in self.projects.reader(project_id).list_episodes():
                record = store.episode(episode.episode_index)
                if not record.get("signals"):
                    continue
                if record.get("mode") == "production":
                    production.append((episode.episode_index, record))
                elif record.get("mode") == "mock":
                    mock_count += 1
        except (OSError, ValueError, TypeError, AttributeError) as error:
            return [], "unavailable", f"MotionCore evidence could not be read: {error}"

        evidence = []
        for episode_index, record in production:
            lineage = record.get("lineage")
            if not isinstance(lineage, Mapping):
                continue
            provenance_ref = lineage.get("provenance_ref")
            provenance_hash = lineage.get("provenance_hash")
            remote_task_id = lineage.get("remote_task_id")
            if not all(
                isinstance(value, str) and value
                for value in (provenance_ref, provenance_hash, remote_task_id)
            ):
                continue
            evidence.append(
                DimensionEvidence(
                    dimension="provenance",
                    source="motioncore",
                    conclusion="recorded",
                    reference=provenance_ref,
                    note=(
                        f"episode {episode_index}; task {remote_task_id}; "
                        f"SHA-256 {provenance_hash}"
                    ),
                )
            )
        if evidence:
            return evidence, "recorded", None
        if mock_count:
            return (
                [],
                "not_recorded",
                f"only mock MotionCore artifacts were found in {mock_count} episode(s)",
            )
        return [], "not_recorded", "no production MotionCore artifact is recorded"

    def self_check(self, project_id: str) -> dict[str, Any]:
        self._project(project_id)
        document, error = self._read_optional(project_id, "self-check.json")
        if error is not None:
            base = build_self_check([])
            return {
                "status": "unavailable",
                "reason": error,
                "motioncore_status": "unavailable",
                **base.as_dict(),
            }
        evidence = self._derived_rds_evidence(project_id)
        motioncore_evidence, motioncore_status, motioncore_gap = (
            self._derived_motioncore_evidence(project_id)
        )
        evidence.extend(motioncore_evidence)
        seen = {(item.dimension, item.source) for item in evidence}
        recorded_evidence: list[DimensionEvidence] = []
        if document is not None:
            raw_evidence = document.get("evidence", [])
            if not isinstance(raw_evidence, list):
                base = build_self_check([])
                return {
                    "status": "unavailable",
                    "reason": "recorded self-check evidence must be a list",
                    "motioncore_status": "unavailable",
                    **base.as_dict(),
                }
            for position, entry in enumerate(raw_evidence):
                if not isinstance(entry, Mapping):
                    base = build_self_check([])
                    return {
                        "status": "unavailable",
                        "reason": f"self-check evidence {position} must be an object",
                        "motioncore_status": "unavailable",
                        **base.as_dict(),
                    }
                dimension = entry.get("dimension")
                source = entry.get("source")
                conclusion = entry.get("conclusion")
                reference = entry.get("reference")
                note = entry.get("note", "")
                if not all(
                    isinstance(value, str) and value
                    for value in (dimension, source, conclusion, reference)
                ) or not isinstance(note, str):
                    base = build_self_check([])
                    return {
                        "status": "unavailable",
                        "reason": f"self-check evidence {position} is incomplete",
                        "motioncore_status": "unavailable",
                        **base.as_dict(),
                    }
                try:
                    item = DimensionEvidence(
                        dimension=str(dimension),
                        source=str(source),
                        conclusion=str(conclusion),
                        reference=str(reference),
                        note=note,
                    )
                except DeliveryComplianceError as error:
                    base = build_self_check([])
                    return {
                        "status": "unavailable",
                        "reason": str(error),
                        "motioncore_status": "unavailable",
                        **base.as_dict(),
                    }
                recorded_evidence.append(item)
                if item.source == "motioncore":
                    motioncore_status = "recorded"
        for item in recorded_evidence:
            key = (item.dimension, item.source)
            if key in seen:
                evidence = [
                    existing
                    for existing in evidence
                    if (existing.dimension, existing.source) != key
                ]
            evidence.append(item)
            seen.add(key)
        report = build_self_check(evidence)
        return {
            "status": "recorded",
            "motioncore_status": motioncore_status,
            "motioncore_gap": motioncore_gap,
            **report.as_dict(),
        }

    # ── graded authorization ────────────────────────────────────────────
    def _append_access_audit(self, project_id: str, audit: Mapping[str, Any]) -> None:
        store = self._store(project_id, "access-audit.json")

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            base = dict(current or {})
            entries = base.get("audits", [])
            if not isinstance(entries, list):
                raise GovernanceUnavailableError("access audit is corrupt")
            return {"audits": [*entries, dict(audit)]}, None

        store.mutate(update)

    def _access_audits(self, project_id: str) -> list[Mapping[str, Any]]:
        document, error = self._read_optional(project_id, "access-audit.json")
        if error is not None:
            return []
        if document is None:
            return []
        audits = document.get("audits", [])
        if not isinstance(audits, list):
            return []
        return [entry for entry in audits if isinstance(entry, Mapping)]

    def _denials(self, project_id: str) -> list[Mapping[str, Any]]:
        document, error = self._read_optional(project_id, "authorization-denials.json")
        if error is not None or document is None:
            return []
        entries = document.get("denials", [])
        if not isinstance(entries, list):
            return []
        return [entry for entry in entries if isinstance(entry, Mapping)]

    def _append_denial(self, project_id: str, entry: Mapping[str, Any]) -> None:
        store = self._store(project_id, "authorization-denials.json")

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            base = dict(current or {})
            entries = base.get("denials", [])
            if not isinstance(entries, list):
                raise GovernanceUnavailableError("authorization denials store is corrupt")
            return {"denials": [*entries, dict(entry)]}, None

        store.mutate(update)

    def _read_authorization(
        self, project_id: str
    ) -> tuple[dict[str, Any] | None, str | None]:
        document, error = self._read_optional(project_id, "authorization.json")
        if error is not None:
            return None, error
        if document is None:
            return None, None
        grade = document.get("grade")
        if grade not in GRADES:
            return None, f"recorded authorization grade {grade!r} is invalid"
        audits = document.get("audits", [])
        if not isinstance(audits, list):
            return None, "recorded authorization audits are corrupt"
        return {
            "grade": grade,
            "updated_at": document.get("updated_at"),
            "updated_by": document.get("updated_by"),
            "audits": [entry for entry in audits if isinstance(entry, Mapping)],
        }, None

    def get_authorization(self, project_id: str, actor: Any) -> dict[str, Any]:
        self._project(project_id)
        config, error = self._read_authorization(project_id)
        target = self.authorization_target(project_id)
        if error is not None:
            return {
                "status": "unavailable",
                "grade": None,
                "reason": error,
                "audits": [],
                "access_audits": [dict(entry) for entry in self._access_audits(project_id)],
                "denials": [dict(entry) for entry in self._denials(project_id)],
                "confirmation_target": target,
            }
        if config is None:
            return {
                "status": "not_recorded",
                "grade": None,
                "reason": "graded authorization is not recorded for this project",
                "audits": [],
                "access_audits": [dict(entry) for entry in self._access_audits(project_id)],
                "denials": [dict(entry) for entry in self._denials(project_id)],
                "caller_access": None,
                "confirmation_target": target,
            }
        source = self._dataset_source(project_id)
        caller_access = authorize_graded_access(
            grade=config["grade"],
            dataset_source=source,
            actor=_actor_label(actor),
            dataset_id=project_id,
            at=utc_now(),
            path_sandbox_allows=True,
        ).as_dict()
        return {
            "status": "recorded",
            "grade": config["grade"],
            "source": source,
            "updated_at": config["updated_at"],
            "updated_by": config["updated_by"],
            "audits": [dict(entry) for entry in config["audits"]],
            "access_audits": [dict(entry) for entry in self._access_audits(project_id)],
            "denials": [dict(entry) for entry in self._denials(project_id)],
            "caller_access": caller_access,
            "confirmation_target": target,
        }

    def update_authorization(
        self,
        project_id: str,
        payload: object,
        actor: Any,
        *,
        sync_main_site: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        self._project(project_id)
        body = parse_model_payload(DeliveryAuthorizationBody, payload)
        target = self.authorization_target(project_id)
        at = utc_now()
        if (getattr(actor, "role", None) or "").upper() != "ADMIN":
            denial = build_audit_event(
                action="change_delivery_authorization",
                confirmation_action="change_delivery_authorization",
                target=target,
                actor=actor,
                at=at,
                reason=str(body.reason or "administrator role is required"),
                details={"denied": True, "attempted_grade": body.grade},
            ).as_dict()
            self._append_denial(project_id, denial)
            raise GovernanceForbiddenError(
                "administrator role is required to change graded authorization",
                reasons=("forbidden",),
            )
        decision = validate_confirmation(
            body,
            allowed_actions=("change_delivery_authorization",),
            allowed_targets=(target,),
            canonical_action="change_delivery_authorization",
            require_reason=True,
        )
        grade = body.grade
        if grade not in GRADES:
            raise GovernanceValidationError(
                f"grade must be one of {GRADES}", field="grade"
            )
        store = self._store(project_id, "authorization.json")
        before_grade: str | None = None
        audit_payload: dict[str, Any] = {}

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            nonlocal before_grade, audit_payload
            base = dict(current or {})
            previous = base.get("grade")
            if previous is not None and previous not in GRADES:
                raise GovernanceUnavailableError("stored authorization grade is invalid")
            before_grade = previous if isinstance(previous, str) else None
            previous_audits = base.get("audits", [])
            if not isinstance(previous_audits, list):
                raise GovernanceUnavailableError("stored authorization audits are corrupt")
            audit_payload = build_audit_event(
                action="change_delivery_authorization",
                confirmation_action=decision.action,
                target=target,
                actor=actor,
                at=at,
                reason=decision.reason,
                before={"grade": before_grade} if before_grade else None,
                after={"grade": grade},
            ).as_dict()
            if sync_main_site is not None:
                try:
                    sync_main_site(grade)
                except OSError as error:
                    raise GovernanceUnavailableError(
                        f"main-site authorization synchronization failed: {error}"
                    ) from error
            return {
                "grade": grade,
                "updated_at": at,
                "updated_by": _actor_label(actor),
                "audits": [*previous_audits, audit_payload],
            }, None

        store.mutate(update)
        response = self.get_authorization(project_id, actor)
        response["before"] = {"grade": before_grade} if before_grade else None
        response["after"] = {"grade": grade}
        response["audit"] = audit_payload
        return response

    def authorize_data_access(
        self, project_id: str, actor: Any, *, path_sandbox_allows: bool = True
    ) -> dict[str, Any]:
        config, error = self._read_authorization(project_id)
        if error is not None:
            raise GovernanceUnavailableError(f"graded authorization is unavailable: {error}")
        if config is None:
            return {"status": "not_recorded"}
        source = self._dataset_source(project_id)
        at = utc_now()
        audit = authorize_graded_access(
            grade=config["grade"],
            dataset_source=source,
            actor=_actor_label(actor),
            dataset_id=project_id,
            at=at,
            path_sandbox_allows=path_sandbox_allows,
        )
        self._append_access_audit(project_id, audit.as_dict())
        if not audit.allowed:
            raise GovernanceForbiddenError(
                audit.reason,
                reasons=(audit.reason,),
            )
        return {"status": "recorded", "audit": audit.as_dict()}

    # ── delivery package ────────────────────────────────────────────────
    def _resolve_member(
        self,
        name: str,
        project_id: str,
        project: Any,
        findings_status: str,
    ) -> dict[str, Any]:
        project_dir = self._project_dir(project_id)
        if name == "dataset":
            return {
                "available": True,
                "reference": f"projects/{project_id}/dataset",
                "reason": None,
            }
        if name == "data_card":
            card = self.data_card(project_id)
            if card.get("status") == "recorded":
                return {
                    "available": True,
                    "reference": "governance/delivery/data-card",
                    "reason": None,
                }
            return {
                "available": False,
                "reference": None,
                "reason": str(card.get("reason") or "data card is unavailable"),
            }
        if name == "quality_report":
            explicit, error = self._read_optional(project_id, "quality-report.json")
            if error is not None:
                return {"available": False, "reference": None, "reason": error}
            if explicit is not None:
                return {
                    "available": True,
                    "reference": "governance/delivery/quality-report.json",
                    "reason": None,
                }
            for relative in ("cleaning_state.json", "filter_summary.json"):
                path = project_dir / relative
                if path.exists():
                    result = read_json_artifact(path)
                    if result.status == "recorded":
                        return {
                            "available": True,
                            "reference": relative,
                            "reason": None,
                        }
                    if result.status == "unavailable":
                        return {
                            "available": False,
                            "reference": None,
                            "reason": result.reason,
                        }
            return {
                "available": False,
                "reference": None,
                "reason": "quality report is not recorded",
            }
        if name == "provenance_manifest":
            explicit, error = self._read_optional(project_id, "provenance-manifest.json")
            if error is not None:
                return {"available": False, "reference": None, "reason": error}
            if explicit is not None:
                reference = explicit.get("reference")
                if isinstance(reference, str) and reference.strip():
                    return {
                        "available": True,
                        "reference": reference.strip(),
                        "reason": None,
                    }
                return {
                    "available": True,
                    "reference": "governance/delivery/provenance-manifest.json",
                    "reason": None,
                }
            records = self._provenance(project_id)
            if not records:
                return {
                    "available": False,
                    "reference": None,
                    "reason": "provenance manifest is missing",
                }
            missing = [
                record.get("episode_index")
                for record in records
                if not (
                    isinstance(record.get("provenance_ref"), str)
                    and record.get("provenance_ref")
                    and isinstance(record.get("provenance_sha256"), str)
                    and record.get("provenance_sha256")
                )
            ]
            if missing:
                return {
                    "available": False,
                    "reference": None,
                    "reason": (
                        "provenance manifest is missing for episodes: "
                        + ", ".join(str(index) for index in missing)
                    ),
                }
            refs = sorted(
                {str(record["provenance_ref"]) for record in records}
            )
            return {
                "available": True,
                "reference": refs[0] if len(refs) == 1 else "provenance_manifest",
                "reason": None,
            }
        if name == "audit_evidence":
            explicit, error = self._read_optional(project_id, "audit-evidence.json")
            if error is not None:
                return {"available": False, "reference": None, "reason": error}
            if explicit is not None:
                return {
                    "available": True,
                    "reference": "governance/delivery/audit-evidence.json",
                    "reason": None,
                }
            evidence_dir = project_dir / "archive-evidence"
            if evidence_dir.is_dir():
                candidates = sorted(
                    path
                    for path in evidence_dir.glob("audit-report-*.json")
                    if path.is_file()
                )
                if candidates:
                    return {
                        "available": True,
                        "reference": str(candidates[0].relative_to(project_dir)),
                        "reason": None,
                    }
            if findings_status == "recorded":
                return {
                    "available": True,
                    "reference": "governance/delivery/findings",
                    "reason": None,
                }
            return {
                "available": False,
                "reference": None,
                "reason": "audit evidence is not recorded",
            }
        return {
            "available": False,
            "reference": None,
            "reason": f"unknown delivery package member {name!r}",
        }

    def _resolve_package_members(self, project_id: str) -> dict[str, dict[str, Any]]:
        project = self._project(project_id)
        _, findings_status, _ = self._resolve_findings(project_id)
        return {
            name: self._resolve_member(name, project_id, project, findings_status)
            for name in REQUIRED_PACKAGE_MEMBERS
        }

    def package_status(self, project_id: str) -> dict[str, Any]:
        self._project(project_id)
        target = self.package_target(project_id)
        members = self._resolve_package_members(project_id)
        missing = [
            name
            for name in REQUIRED_PACKAGE_MEMBERS
            if not members[name]["available"]
        ]
        recorded, error = self._read_optional(project_id, "package.json")
        if error is not None:
            return {
                "status": "unavailable",
                "reason": error,
                "ready": False,
                "members": members,
                "missing_members": missing,
                "required_members": list(REQUIRED_PACKAGE_MEMBERS),
                "package": None,
                "confirmation_target": target,
            }
        audits = []
        package = None
        if recorded is not None:
            package = recorded.get("package")
            raw_audits = recorded.get("audits", [])
            if isinstance(raw_audits, list):
                audits = [entry for entry in raw_audits if isinstance(entry, Mapping)]
        return {
            "status": "blocked" if missing else "ready",
            "reason": (
                "required delivery members are missing"
                if missing
                else None
            ),
            "ready": not missing,
            "members": members,
            "missing_members": missing,
            "required_members": list(REQUIRED_PACKAGE_MEMBERS),
            "package": package,
            "audits": [dict(entry) for entry in audits],
            "confirmation_target": target,
        }

    def assemble_package(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        self._project(project_id)
        body = parse_write_payload(payload)
        target = self.package_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=("assemble_delivery_package",),
            allowed_targets=(target,),
            canonical_action="assemble_delivery_package",
            require_reason=True,
        )
        members = self._resolve_package_members(project_id)
        missing = [
            name
            for name in REQUIRED_PACKAGE_MEMBERS
            if not members[name]["available"]
        ]
        if missing:
            raise GovernanceConflictError(
                "delivery package is blocked by missing members: " + ", ".join(missing),
                missing=missing,
                conflicts=tuple(missing),
            )
        refs = {name: str(members[name]["reference"]) for name in REQUIRED_PACKAGE_MEMBERS}
        try:
            package = assemble_delivery_package(dataset_id=project_id, members=refs)
        except PackageError as error:
            raise GovernanceConflictError(
                str(error), missing=tuple(REQUIRED_PACKAGE_MEMBERS)
            ) from error
        at = utc_now()
        store = self._store(project_id, "package.json")
        audit_payload: dict[str, Any] = {}
        audits: list[Mapping[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            nonlocal audit_payload
            base = dict(current or {})
            previous_audits = base.get("audits", [])
            if not isinstance(previous_audits, list):
                raise GovernanceUnavailableError("package audits are corrupt")
            previous_package = base.get("package")
            audit_payload = build_audit_event(
                action="assemble_delivery_package",
                confirmation_action=decision.action,
                target=target,
                actor=actor,
                at=at,
                reason=decision.reason,
                before=previous_package if isinstance(previous_package, Mapping) else None,
                after=package.as_dict(),
            ).as_dict()
            audits.extend(entry for entry in previous_audits if isinstance(entry, Mapping))
            audits.append(audit_payload)
            return {
                "package": package.as_dict(),
                "members": members,
                "assembled_at": at,
                "assembled_by": _actor_label(actor),
                "audits": [dict(entry) for entry in audits],
            }, None

        store.mutate(update)
        return {
            "status": "assembled",
            "ready": True,
            "package": package.as_dict(),
            "members": members,
            "missing_members": [],
            "manifest_digest": package.manifest_digest,
            "audits": [dict(entry) for entry in audits],
            "audit": audit_payload,
            "confirmation_target": target,
        }


__all__ = ["DeliveryGovernanceService"]
