"""Read-only golden-corpus status and episode multimodal evidence status."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from robot_data_studio.quality.golden_acceptance import (
    FIXTURE_NOTE,
    GOLDEN_ACCEPTANCE_METRICS,
)
from robot_data_studio.quality.golden_corpus import (
    DEFAULT_ACCEPTANCE_TARGETS,
    GoldenCorpusError,
    GoldenCorpusStore,
)
from robot_data_studio.quality.multimodal_evidence import (
    ALIGNMENT_STATUSES,
    DECISIONS,
    AlignmentThresholdStore,
    MultimodalEvidenceError,
    SensorTruthAdapterStore,
)

from .common import GovernanceValidationError
from .delivery import DeliveryGovernanceService
from .storage import (
    ArtifactRead,
    ProjectBindingResolver,
    read_json_artifact,
)

_GOLDEN_REPORT_NAMES = (
    "golden-acceptance-report.json",
    "acceptance-report.json",
    "golden_report.json",
)
_FIXTURE_REPORT_NAMES = (
    "golden-fixture-validation.json",
    "fixture-validation.json",
)
_MULTIMODAL_RESULT_PATHS = (
    "governance/multimodal/episodes/{episode}.json",
    "governance/multimodal/episode-{episode}.json",
    "governance/multimodal/evidence/{episode}.json",
)


def _optional_text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise GovernanceValidationError(
            f"{field} must be a non-empty string", field=field
        )
    return value.strip()


def _unavailable_golden_metrics(
    targets: Mapping[str, Mapping[str, float]],
    reason: str,
    *,
    sample_size: int = 0,
    scope: str = "golden_set",
) -> list[dict[str, Any]]:
    metrics: list[dict[str, Any]] = []
    for metric in GOLDEN_ACCEPTANCE_METRICS:
        metrics.append(
            {
                "metric": metric,
                "target": dict(targets.get(metric, {})),
                "value": None,
                "sample_size": sample_size,
                "status": "unavailable",
                "verification": "unverified",
                "met": None,
                "reason": reason,
                "scope": scope,
                "production_accuracy_claim": False,
                "note": FIXTURE_NOTE if scope == "fixture_validation" else None,
                "details": {},
            }
        )
    return metrics


class EvidenceGovernanceService:
    def __init__(self, projects: Any) -> None:
        self.projects = projects

    def _project_dir(self, project_id: str) -> Path:
        return self.projects.project_artifact_dir(project_id)

    def _artifact_root(self) -> Path:
        return Path(getattr(self.projects, "artifact_root", "."))

    def _resolver(self, project_id: str) -> ProjectBindingResolver:
        return ProjectBindingResolver(self._project_dir(project_id), self._artifact_root())

    @staticmethod
    def _binding_candidates(
        data: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        raw = data.get("candidates")
        if raw is None:
            return [dict(data)]
        if not isinstance(raw, list) or not raw:
            return []
        return [dict(entry) for entry in raw if isinstance(entry, Mapping)]

    def _select_golden_identifiers(
        self,
        project_id: str,
        corpus_id: str | None,
        version: str | None,
    ) -> tuple[str | None, str | None, Mapping[str, Any], dict[str, Any]]:
        selection: dict[str, Any] = {
            "requested": {"corpus_id": corpus_id, "version": version},
            "source": "none",
            "candidates": [],
            "historical": False,
        }
        binding = self._resolver(project_id).resolve("golden")
        bound_data: Mapping[str, Any] = {}
        candidates: list[dict[str, Any]] = []
        if binding.status == "unavailable":
            selection["reason"] = binding.reason or "golden binding is unavailable"
            return None, None, {}, selection
        if binding.status == "recorded":
            bound_data = binding.data
            candidates = self._binding_candidates(bound_data)
            selection["candidates"] = candidates
            if len(candidates) == 1:
                selection["binding"] = candidates[0]

        def matched_candidates(
            target_id: str | None, target_version: str | None
        ) -> list[dict[str, Any]]:
            return [
                entry
                for entry in candidates
                if (target_id is None or entry.get("corpus_id") == target_id)
                and (
                    target_version is None
                    or entry.get("version") == target_version
                    or entry.get("corpus_version") == target_version
                )
            ]

        def reference_candidate() -> Mapping[str, Any] | None:
            if len(candidates) == 1:
                return candidates[0]
            if bound_data:
                return bound_data
            return None

        if corpus_id is not None or version is not None:
            matching = matched_candidates(corpus_id, version)
            if corpus_id is None and len(matching) > 1:
                selection["reason"] = (
                    "multiple golden bindings match; specify corpus_id and version"
                )
                return None, None, {}, selection
            if corpus_id is None and version is None and len(matching) != 1:
                selection["reason"] = (
                    "multiple golden bindings match; specify corpus_id and version"
                    if matching
                    else "requested golden version does not match the recorded binding"
                )
                return None, None, {}, selection
            bound = matching[0] if len(matching) == 1 else None
            if (corpus_id is None or version is None) and bound is None:
                selection["reason"] = (
                    "golden selection requires both corpus_id and version"
                )
                return None, None, {}, selection
            resolved_id = corpus_id
            if resolved_id is None and bound is not None:
                resolved_id = bound.get("corpus_id")
            resolved_version = version
            if resolved_version is None and bound is not None:
                resolved_version = bound.get("version") or bound.get(
                    "corpus_version"
                )
            if not isinstance(resolved_id, str) or not resolved_id.strip() or not isinstance(
                resolved_version, str
            ) or not resolved_version.strip():
                selection["reason"] = (
                    "no golden corpus binding is recorded for this project"
                    if binding.status != "recorded"
                    else "golden binding is missing corpus_id or version"
                )
                return None, None, {}, selection
            reference = bound or reference_candidate()
            if isinstance(reference, Mapping):
                bound_id = reference.get("corpus_id")
                bound_version = reference.get("version") or reference.get(
                    "corpus_version"
                )
                selection["historical"] = bool(
                    (isinstance(bound_id, str) and resolved_id != bound_id)
                    or (
                        isinstance(bound_version, str)
                        and resolved_version != bound_version
                    )
                )
            selection["source"] = "explicit"
            if bound is not None:
                selection["binding"] = bound
                return resolved_id, resolved_version, bound, selection
            fallback_binding = reference if isinstance(reference, Mapping) else {}
            return resolved_id, resolved_version, fallback_binding, selection

        if binding.status != "recorded":
            selection["reason"] = "no golden corpus binding is recorded for this project"
            return None, None, {}, selection
        if len(candidates) != 1:
            selection["reason"] = (
                "multiple golden corpus candidates are recorded; specify corpus_id and version"
                if candidates
                else "golden binding is empty"
            )
            return None, None, {}, selection
        bound = candidates[0]
        resolved_id = bound.get("corpus_id")
        resolved_version = bound.get("version") or bound.get("corpus_version")
        if not isinstance(resolved_id, str) or not isinstance(resolved_version, str):
            selection["reason"] = "golden binding is missing corpus_id or version"
            return None, None, {}, selection
        selection["source"] = "binding"
        selection["historical"] = False
        selection["binding"] = bound
        return resolved_id, resolved_version, bound, selection

    def _load_golden_corpus(
        self, project_id: str, corpus_id: str, version: str
    ) -> tuple[Any | None, str | None]:
        stores = [GoldenCorpusStore(self._project_dir(project_id))]
        if self._artifact_root() != self._project_dir(project_id):
            stores.append(GoldenCorpusStore(self._artifact_root()))
        last_error: str | None = None
        for store in stores:
            try:
                corpus = store.get_version(corpus_id, version)
            except GoldenCorpusError as error:
                last_error = str(error)
                continue
            return corpus, None
        return None, last_error or f"golden corpus {corpus_id}@{version} is unavailable"

    def _resolve_golden_report(
        self,
        project_id: str,
        binding: Mapping[str, Any],
    ) -> tuple[dict[str, Any] | None, str | None, bool]:
        """Return (report, reason, is_fixture_scope)."""
        reference = (
            binding.get("report_ref")
            or binding.get("acceptance_report_ref")
            or binding.get("report")
        )
        resolver = self._resolver(project_id)
        if isinstance(reference, str) and reference.strip():
            result = resolver.resolve_artifact_ref(
                reference.strip(), allow_project_dir=True
            )
            if result.status == "unavailable":
                return None, result.reason or "golden report is unavailable", False
            if result.status != "recorded":
                return None, result.reason or "golden acceptance report is not recorded", False
            report = self._normalize_report(result.data)
            if isinstance(report, Mapping):
                scope = report.get("scope")
                if scope == "fixture_validation" or report.get("fixture_only") is True:
                    return None, "recorded report is fixture validation, not formal golden acceptance", True
                return dict(report), None, False
            return None, "golden acceptance report is invalid", False
        result = resolver.find_first_artifact(
            _GOLDEN_REPORT_NAMES,
            subdirs=("", "governance", "quality", "governance/golden", "governance/golden-corpus"),
        )
        if result.status == "unavailable":
            return None, result.reason or "golden report is unavailable", False
        if result.status != "recorded":
            reported_fixture = resolver.find_first_artifact(
                _FIXTURE_REPORT_NAMES,
                subdirs=("", "governance", "quality", "governance/golden"),
            )
            if reported_fixture.status == "recorded":
                return None, result.reason or "no formal golden acceptance report is recorded", False
            return None, result.reason or "no golden acceptance report is recorded", False
        report = self._normalize_report(result.data)
        if not isinstance(report, Mapping):
            return None, "golden acceptance report is invalid", False
        if (
            report.get("scope") == "fixture_validation"
            or report.get("fixture_only") is True
        ):
            return None, "recorded report is fixture validation, not formal golden acceptance", True
        return dict(report), None, False

    @staticmethod
    def _normalize_report(raw: Mapping[str, Any]) -> Mapping[str, Any]:
        nested = raw.get("report")
        if isinstance(nested, Mapping):
            return nested
        return raw

    def _fixture_validation(
        self, project_id: str, binding: Mapping[str, Any]
    ) -> dict[str, Any]:
        base: dict[str, Any] = {
            "scope": "fixture_validation",
            "production_accuracy_claim": False,
            "note": FIXTURE_NOTE,
            "formal_golden_metric": False,
        }
        inline = binding.get("fixture_validation")
        if isinstance(inline, Mapping):
            payload = self._normalize_report(inline)
            return {
                **base,
                **deepcopy(dict(payload)),
                "status": str(
                    payload.get("status")
                    or ("functional_only" if payload.get("conclusion") else "recorded")
                ),
                "scope": "fixture_validation",
                "production_accuracy_claim": False,
            }
        if isinstance(inline, str) and inline.strip():
            result = self._resolver(project_id).resolve_artifact_ref(
                inline.strip(), allow_project_dir=True
            )
            if result.status == "recorded":
                payload = self._normalize_report(result.data)
                return {
                    **base,
                    **deepcopy(dict(payload)),
                    "status": str(
                        payload.get("status")
                        or ("functional_only" if payload.get("conclusion") else "recorded")
                    ),
                    "scope": "fixture_validation",
                    "production_accuracy_claim": False,
                }
            if result.status == "unavailable":
                return {**base, "status": "unavailable", "reason": result.reason}
        reference = binding.get("fixture_report_ref") or binding.get(
            "fixture_validation_ref"
        )
        if isinstance(reference, str) and reference.strip():
            result = self._resolver(project_id).resolve_artifact_ref(
                reference.strip(), allow_project_dir=True
            )
            if result.status == "recorded":
                payload = self._normalize_report(result.data)
                return {
                    **base,
                    **deepcopy(dict(payload)),
                    "status": str(
                        payload.get("status")
                        or ("functional_only" if payload.get("conclusion") else "recorded")
                    ),
                    "scope": "fixture_validation",
                    "production_accuracy_claim": False,
                }
            if result.status == "unavailable":
                return {**base, "status": "unavailable", "reason": result.reason}
        result = self._resolver(project_id).find_first_artifact(
            _FIXTURE_REPORT_NAMES,
            subdirs=("", "governance", "quality", "governance/golden"),
        )
        if result.status == "recorded":
            payload = self._normalize_report(result.data)
            return {
                **base,
                **deepcopy(dict(payload)),
                "status": str(
                    payload.get("status")
                    or ("functional_only" if payload.get("conclusion") else "recorded")
                ),
                "scope": "fixture_validation",
                "production_accuracy_claim": False,
            }
        if result.status == "unavailable":
            return {**base, "status": "unavailable", "reason": result.reason}
        return {
            **base,
            "status": "not_recorded",
            "reason": "no constructed fixture validation result is recorded",
        }

    def _dictionary_version(
        self, binding: Mapping[str, Any], report: Mapping[str, Any] | None
    ) -> tuple[str | None, dict[str, Any] | None]:
        candidates: list[tuple[str, str | None]] = []
        for source, value in (
            ("binding", binding.get("dictionary_version")),
            ("report", report.get("dictionary_version") if report else None),
        ):
            if isinstance(value, str) and value.strip():
                candidates.append((source, value.strip()))
        for source, value in (
            ("binding", binding.get("field_dictionary")),
            ("report", report.get("field_dictionary") if report else None),
        ):
            if isinstance(value, Mapping):
                version = value.get("version") or value.get("dictionary_version")
                if isinstance(version, str) and version.strip():
                    candidates.append((source, version.strip()))
        if not candidates:
            return None, None
        versions = {value for _source, value in candidates}
        if len(versions) > 1:
            return None, {
                "status": "unavailable",
                "reason": "golden status declares conflicting field dictionary versions",
            }
        return candidates[0][1], None

    def golden_status(
        self,
        project_id: str,
        *,
        corpus_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        explicit_id = _optional_text(corpus_id, "corpus_id")
        explicit_version = _optional_text(version, "version")
        resolved_id, resolved_version, binding, selection = (
            self._select_golden_identifiers(project_id, explicit_id, explicit_version)
        )
        fixture_validation = self._fixture_validation(project_id, binding)
        fidelity = self._fidelity(project_id)
        if resolved_id is None or resolved_version is None:
            reason = selection.get("reason") or "golden corpus is unavailable"
            return {
                "status": "unavailable",
                "verification": "unverified",
                "scope": "golden_set",
                "reason": reason,
                "corpus_id": None,
                "version": None,
                "corpus_version": None,
                "frozen": False,
                "corpus": None,
                "golden_set": None,
                "sample_size": 0,
                "metrics": _unavailable_golden_metrics(
                    DEFAULT_ACCEPTANCE_TARGETS, reason
                ),
                "report": None,
                "report_status": "unavailable",
                "report_available": False,
                "report_reason": reason,
                "dictionary_version": None,
                "fidelity": fidelity,
                "fixture_validation": fixture_validation,
                "selection": selection,
                "specified_history": bool(selection.get("historical")),
                "candidates": selection.get("candidates", []),
            }
        corpus, corpus_error = self._load_golden_corpus(
            project_id, resolved_id, resolved_version
        )
        if corpus is None:
            reason = corpus_error or "golden corpus is unavailable"
            return {
                "status": "unavailable",
                "verification": "unverified",
                "scope": "golden_set",
                "reason": reason,
                "corpus_id": resolved_id,
                "version": resolved_version,
                "corpus_version": resolved_version,
                "frozen": False,
                "corpus": None,
                "golden_set": None,
                "sample_size": 0,
                "metrics": _unavailable_golden_metrics(
                    DEFAULT_ACCEPTANCE_TARGETS, reason
                ),
                "report": None,
                "report_status": "unavailable",
                "report_available": False,
                "report_reason": reason,
                "dictionary_version": None,
                "fidelity": fidelity,
                "fixture_validation": fixture_validation,
                "selection": selection,
                "specified_history": bool(selection.get("historical")),
                "candidates": selection.get("candidates", []),
            }
        corpus_meta = {
            "corpus_id": corpus.corpus_id,
            "version": corpus.version,
            "frozen": corpus.frozen,
            "status": "frozen" if corpus.frozen else "draft",
            "purpose": corpus.purpose,
            "sample_size": len(corpus.episodes),
            "minimum_sample_size": corpus.minimum_sample_size,
            "content_digest": corpus.content_digest,
            "acceptance_targets": deepcopy(corpus.acceptance_targets),
            "annotators": list(corpus.annotators),
            "annotated_at": corpus.annotated_at,
            "frozen_at": corpus.frozen_at,
            "source": corpus.source,
        }
        report_candidate, report_error, fixture_scope = self._resolve_golden_report(
            project_id, binding
        )
        if fixture_scope and fixture_validation.get("status") == "not_recorded":
            fixture_validation = {
                "scope": "fixture_validation",
                "status": "recorded",
                "production_accuracy_claim": False,
                "note": FIXTURE_NOTE,
                "formal_golden_metric": False,
                "reason": "the recorded report is fixture validation only",
            }
        dictionary_version, dictionary_error = self._dictionary_version(
            binding, report_candidate
        )
        base_payload: dict[str, Any] = {
            "scope": "golden_set",
            "corpus_id": corpus.corpus_id,
            "version": corpus.version,
            "corpus_version": corpus.version,
            "frozen": corpus.frozen,
            "corpus": corpus_meta,
            "golden_set": corpus_meta,
            "sample_size": len(corpus.episodes),
            "minimum_sample_size": corpus.minimum_sample_size,
            "acceptance_targets": deepcopy(corpus.acceptance_targets),
            "content_digest": corpus.content_digest,
            "dictionary_version": dictionary_version,
            "fidelity": fidelity,
            "fixture_validation": fixture_validation,
            "selection": selection,
            "specified_history": bool(selection.get("historical")),
            "candidates": selection.get("candidates", []),
        }
        if dictionary_error is not None:
            base_payload["dictionary_basis"] = dictionary_error
        if not corpus.frozen:
            reason = (
                f"golden corpus {corpus.corpus_id}@{corpus.version} is not frozen; "
                "formal acceptance metrics are rejected"
            )
            return {
                **base_payload,
                "status": "unavailable",
                "verification": "unverified",
                "reason": reason,
                "metrics": _unavailable_golden_metrics(
                    corpus.acceptance_targets,
                    reason,
                    sample_size=len(corpus.episodes),
                ),
                "report": None,
                "report_status": "unavailable",
                "report_available": False,
                "report_reason": reason,
            }
        if report_candidate is None:
            reason = report_error or "no recorded acceptance report is available"
            return {
                **base_payload,
                "status": "unverified",
                "verification": "unverified",
                "reason": reason,
                "metrics": _unavailable_golden_metrics(
                    corpus.acceptance_targets,
                    reason,
                    sample_size=len(corpus.episodes),
                ),
                "report": None,
                "report_status": "unverified",
                "report_available": False,
                "report_reason": reason,
            }
        report = report_candidate
        report_corpus_id = report.get("corpus_id")
        report_version = report.get("corpus_version")
        if report_corpus_id is not None and report_corpus_id != corpus.corpus_id:
            reason = "recorded acceptance report belongs to a different golden corpus"
            return {
                **base_payload,
                "status": "unverified",
                "verification": "unverified",
                "reason": reason,
                "metrics": _unavailable_golden_metrics(
                    corpus.acceptance_targets,
                    reason,
                    sample_size=len(corpus.episodes),
                ),
                "report": None,
                "report_status": "unverified",
                "report_available": False,
                "report_reason": reason,
            }
        if report_version is not None and report_version != corpus.version:
            reason = "recorded acceptance report belongs to a different golden corpus version"
            return {
                **base_payload,
                "status": "unverified",
                "verification": "unverified",
                "reason": reason,
                "metrics": _unavailable_golden_metrics(
                    corpus.acceptance_targets,
                    reason,
                    sample_size=len(corpus.episodes),
                ),
                "report": None,
                "report_status": "unverified",
                "report_available": False,
                "report_reason": reason,
            }
        metrics = report.get("metrics")
        verification = report.get("verification", "verified")
        if not isinstance(metrics, list) or not all(
            isinstance(item, Mapping) for item in metrics
        ):
            reason = "recorded acceptance report has invalid metrics"
            return {
                **base_payload,
                "status": "unverified",
                "verification": "unverified",
                "reason": reason,
                "metrics": _unavailable_golden_metrics(
                    corpus.acceptance_targets,
                    reason,
                    sample_size=len(corpus.episodes),
                ),
                "report": None,
                "report_status": "unverified",
                "report_available": False,
                "report_reason": reason,
            }
        if verification != "verified":
            reason = "recorded acceptance report is not verified"
            return {
                **base_payload,
                "status": "unverified",
                "verification": "unverified",
                "reason": reason,
                "metrics": [
                    {
                        **deepcopy(dict(item)),
                        "verification": "unverified",
                        "status": "unavailable"
                        if item.get("status") != "fail"
                        else item.get("status"),
                    }
                    for item in metrics
                ],
                "report": report,
                "report_status": "unverified",
                "report_available": True,
                "report_reason": reason,
            }
        return {
            **base_payload,
            "status": "recorded",
            "verification": "verified",
            "metrics": [deepcopy(dict(item)) for item in metrics],
            "report": report,
            "report_status": "recorded",
            "report_available": True,
            "conclusion": report.get("conclusion"),
            "report_scope": report.get("scope", "golden_set"),
            "limitations": list(report.get("limitations") or []),
            "production_accuracy_claim": bool(
                report.get("production_accuracy_claim", False)
            ),
        }

    def _fidelity(self, project_id: str) -> dict[str, Any]:
        try:
            result = DeliveryGovernanceService(self.projects)._resolve_fidelity(
                project_id
            )
        except Exception as error:  # noqa: BLE001 - fidelity is optional context
            return {"status": "unavailable", "reason": str(error)}
        if result.get("status") == "unavailable":
            return {
                "fidelity_status": "unavailable",
                "fidelity_value": None,
                "fidelity_reason": result.get("reason"),
                "status": "unavailable",
                "reason": result.get("reason"),
            }
        return {
            **result,
            "status": "recorded" if result.get("fidelity_status") == "recorded" else result.get("fidelity_status"),
        }

    # ── multimodal evidence status ─────────────────────────────────────
    def _validate_episode(self, project_id: str, episode_index: int) -> None:
        try:
            self.projects.reader(project_id).episode(episode_index)
        except Exception as error:
            raise GovernanceValidationError(
                f"episode_index {episode_index} does not exist",
                field="episode_index",
            ) from error

    def _select_adapter(
        self,
        project_id: str,
        adapter_id: str | None,
        version: str | None,
    ) -> tuple[str | None, str | None, Mapping[str, Any], dict[str, Any]]:
        selection: dict[str, Any] = {
            "requested": {"adapter_id": adapter_id, "version": version},
            "source": "none",
            "candidates": [],
        }
        binding = self._resolver(project_id).resolve("multimodal")
        binding_data: Mapping[str, Any] = {}
        bound: Mapping[str, Any] | None = None
        if binding.status == "unavailable":
            selection["reason"] = binding.reason or "multimodal adapter binding is unavailable"
            return None, None, {}, selection
        if binding.status == "recorded":
            binding_data = binding.data
            candidates = self._binding_candidates(binding_data)
            selection["candidates"] = candidates
            if adapter_id is not None or version is not None:
                matching = [
                    entry
                    for entry in candidates
                    if (
                        adapter_id is None
                        or entry.get("adapter_id") == adapter_id
                        or entry.get("adapter") == adapter_id
                    )
                    and (
                        version is None
                        or entry.get("version") == version
                        or entry.get("adapter_version") == version
                    )
                ]
                if adapter_id is None and len(matching) > 1:
                    selection["reason"] = (
                        "multiple multimodal adapter bindings match; specify adapter_id and version"
                    )
                    return None, None, {}, selection
                bound = matching[0] if len(matching) == 1 else None
            elif len(candidates) == 1:
                bound = candidates[0]
            elif len(candidates) > 1:
                selection["reason"] = (
                    "multiple multimodal adapter candidates are recorded; specify adapter_id and version"
                )
                return None, None, {}, selection
        elif adapter_id is None or version is None:
            selection["reason"] = "no multimodal adapter binding is recorded for this project"
            return None, None, {}, selection
        resolved_id = adapter_id
        resolved_version = version
        if bound is not None:
            resolved_id = adapter_id or bound.get("adapter_id") or bound.get("adapter")
            resolved_version = (
                version or bound.get("version") or bound.get("adapter_version")
            )
            if not isinstance(resolved_id, str) or not isinstance(resolved_version, str):
                selection["reason"] = "multimodal adapter binding is missing adapter_id or version"
                return None, None, {}, selection
            selection["source"] = (
                "explicit" if adapter_id is not None and version is not None else "binding"
            )
        elif resolved_id is not None and resolved_version is not None:
            selection["source"] = "explicit"
        if not isinstance(resolved_id, str) or not isinstance(resolved_version, str):
            selection["reason"] = (
                "multimodal adapter requires both adapter_id and version"
            )
            return None, None, {}, selection
        return resolved_id, resolved_version, binding_data, selection

    def _load_adapter(
        self, project_id: str, adapter_id: str, version: str
    ) -> tuple[Any | None, str | None]:
        roots = [self._artifact_root()]
        if self._project_dir(project_id) not in roots:
            roots.append(self._project_dir(project_id))
        last_error: str | None = None
        for root in roots:
            store = SensorTruthAdapterStore(root)
            try:
                return store.resolve(adapter_id, version=version), None
            except MultimodalEvidenceError as error:
                last_error = str(error)
        return None, last_error or f"adapter {adapter_id}@{version} is unavailable"

    def _load_thresholds(
        self, project_id: str
    ) -> tuple[Any | None, str | None]:
        roots = [self._artifact_root()]
        if self._project_dir(project_id) not in roots:
            roots.append(self._project_dir(project_id))
        last_error: str | None = None
        for root in roots:
            store = AlignmentThresholdStore(root)
            try:
                return store.current(project_id), None
            except MultimodalEvidenceError as error:
                last_error = str(error)
        return None, last_error or "no alignment thresholds are recorded for this project"

    def _episode_result(
        self, project_id: str, episode_index: int
    ) -> tuple[dict[str, Any] | None, str | None]:
        project_dir = self._project_dir(project_id)
        found: list[tuple[Path, ArtifactRead]] = []
        for pattern in _MULTIMODAL_RESULT_PATHS:
            relative = pattern.format(episode=episode_index)
            path = project_dir / relative
            if path.exists():
                result = read_json_artifact(path, schema_version=1)
                if result.status == "unavailable":
                    return None, f"episode multimodal result is unavailable: {result.reason}"
                if result.status == "recorded":
                    found.append((path, result))
        if len(found) > 1:
            return (
                None,
                "multiple episode multimodal result artifacts are recorded; selection is ambiguous",
            )
        if not found:
            return None, None
        document = found[0][1].data
        return dict(document), None

    def multimodal_status(
        self,
        project_id: str,
        episode_index: int,
        *,
        adapter_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        self._validate_episode(project_id, episode_index)
        explicit_id = _optional_text(adapter_id, "adapter_id")
        explicit_version = _optional_text(version, "version")
        resolved_id, resolved_version, _binding, selection = self._select_adapter(
            project_id, explicit_id, explicit_version
        )
        episode_id = f"{project_id}/ep-{episode_index}"
        if resolved_id is None or resolved_version is None:
            reason = selection.get("reason") or "multimodal adapter is unavailable"
            decisions = self._indeterminate_decisions(
                reason,
                adapter_version=resolved_version,
                threshold_version=None,
                offset_seconds=None,
                alignment_status="unavailable",
            )
            return {
                "status": "unavailable",
                "episode_index": episode_index,
                "episode_id": episode_id,
                "reason": reason,
                "adapter": {
                    "status": "unavailable",
                    "adapter_id": resolved_id,
                    "version": resolved_version,
                    "reason": reason,
                },
                "thresholds": {
                    "status": "unavailable",
                    "reason": "adapter selection is unavailable",
                },
                "alignment": {
                    "status": "unavailable",
                    "reason": reason,
                    "evidence_refs": [],
                },
                "decisions": decisions,
                "contact": decisions["contact"],
                "slip": decisions["slip"],
                "selection": selection,
            }
        adapter, adapter_error = self._load_adapter(
            project_id, resolved_id, resolved_version
        )
        if adapter is None:
            adapter_payload = {
                "status": "unavailable",
                "adapter_id": resolved_id,
                "version": resolved_version,
                "reason": adapter_error or "adapter contract is unavailable",
            }
        else:
            adapter_payload = {
                "status": "available",
                "adapter_id": resolved_id,
                "version": adapter.version,
                "truth_schema": adapter.truth_schema,
                "required_fields": list(adapter.required_fields),
                "modality_bindings": dict(adapter.modality_bindings),
                "reason": None,
            }
        thresholds, threshold_error = self._load_thresholds(project_id)
        if thresholds is None:
            threshold_payload = {
                "status": "unavailable",
                "reason": threshold_error or "alignment thresholds are unavailable",
                "version": None,
            }
        else:
            threshold_payload = {
                "status": "recorded",
                "version": thresholds.version,
                "min_match_quality": thresholds.min_match_quality,
                "time_tolerance_seconds": thresholds.time_tolerance_seconds,
                "reason": None,
            }
        record, result_error = self._episode_result(project_id, episode_index)
        if result_error is not None:
            decisions = self._indeterminate_decisions(
                result_error,
                adapter_version=adapter_payload.get("version"),
                threshold_version=threshold_payload.get("version"),
                offset_seconds=None,
                alignment_status="unavailable",
            )
            return {
                "status": "unavailable",
                "episode_index": episode_index,
                "episode_id": episode_id,
                "reason": result_error,
                "adapter": adapter_payload,
                "thresholds": threshold_payload,
                "alignment": {
                    "status": "unavailable",
                    "reason": result_error,
                    "evidence_refs": [],
                },
                "decisions": decisions,
                "contact": decisions["contact"],
                "slip": decisions["slip"],
                "selection": selection,
            }
        alignment_raw: Mapping[str, Any] | None = None
        evidence_refs: list[str] = []
        decisions_raw: dict[str, Mapping[str, Any]] = {}
        if record is not None:
            raw_alignment = (
                record.get("alignment")
                if isinstance(record.get("alignment"), Mapping)
                else record.get("alignment_result")
                if isinstance(record.get("alignment_result"), Mapping)
                else record
                if "status" in record and ("offset_seconds" in record or "match_quality" in record)
                else None
            )
            if raw_alignment is not None:
                alignment_raw = dict(raw_alignment)
            raw_refs = record.get("evidence_refs", [])
            if isinstance(raw_refs, list):
                evidence_refs = [str(item) for item in raw_refs if isinstance(item, str)]
            raw_decisions = record.get("decisions")
            if isinstance(raw_decisions, Mapping):
                for key, value in raw_decisions.items():
                    if isinstance(key, str) and isinstance(value, Mapping):
                        decisions_raw[key] = value
            elif isinstance(raw_decisions, list):
                for item in raw_decisions:
                    if not isinstance(item, Mapping):
                        continue
                    kind = item.get("kind") or item.get("type") or item.get("decision_kind")
                    if isinstance(kind, str):
                        decisions_raw[kind] = item
            for kind in ("contact", "slip"):
                value = record.get(kind)
                if isinstance(value, Mapping) and kind not in decisions_raw:
                    decisions_raw[kind] = value
        if adapter is None or thresholds is None:
            reason = (
                adapter_error
                if adapter is None
                else threshold_error
            ) or "multimodal evidence dependencies are unavailable"
            alignment_status = "unavailable" if adapter is None else "indeterminate"
            alignment_payload = {
                "status": alignment_status,
                "reason": reason,
                "evidence_refs": evidence_refs,
                "recorded_status": alignment_raw.get("status")
                if alignment_raw
                else None,
                "adapter_version": None,
                "threshold_version": threshold_payload.get("version"),
                "offset_seconds": alignment_raw.get("offset_seconds")
                if alignment_raw
                else None,
                "match_quality": alignment_raw.get("match_quality")
                if alignment_raw
                else None,
                "unaligned_intervals": list(
                    alignment_raw.get("unaligned_intervals", [])
                )
                if alignment_raw and isinstance(alignment_raw.get("unaligned_intervals"), list)
                else [],
            }
            decisions = self._indeterminate_decisions(
                reason,
                adapter_version=adapter_payload.get("version"),
                threshold_version=threshold_payload.get("version"),
                offset_seconds=alignment_payload.get("offset_seconds"),
                alignment_status=alignment_status,
            )
            return {
                "status": "unavailable" if adapter is None else "indeterminate",
                "episode_index": episode_index,
                "episode_id": episode_id,
                "reason": reason,
                "adapter": adapter_payload,
                "thresholds": threshold_payload,
                "alignment": alignment_payload,
                "decisions": decisions,
                "contact": decisions["contact"],
                "slip": decisions["slip"],
                "evidence_refs": evidence_refs,
                "selection": selection,
            }
        if alignment_raw is None:
            reason = "no multimodal alignment result is recorded for this episode"
            decisions = self._indeterminate_decisions(
                reason,
                adapter_version=adapter.version,
                threshold_version=thresholds.version,
                offset_seconds=None,
                alignment_status="not_recorded",
            )
            return {
                "status": "not_recorded",
                "episode_index": episode_index,
                "episode_id": episode_id,
                "reason": reason,
                "adapter": adapter_payload,
                "thresholds": threshold_payload,
                "alignment": {
                    "status": "not_recorded",
                    "reason": reason,
                    "evidence_refs": evidence_refs,
                    "adapter_version": adapter.version,
                    "threshold_version": thresholds.version,
                    "offset_seconds": None,
                    "match_quality": None,
                    "unaligned_intervals": [],
                },
                "decisions": decisions,
                "contact": decisions["contact"],
                "slip": decisions["slip"],
                "evidence_refs": evidence_refs,
                "selection": selection,
            }
        recorded_status = alignment_raw.get("status")
        alignment_evidence = alignment_raw.get("evidence_refs")
        if isinstance(alignment_evidence, list):
            for item in alignment_evidence:
                if isinstance(item, str) and item not in evidence_refs:
                    evidence_refs.append(item)
        offset = alignment_raw.get("offset_seconds")
        match_quality = alignment_raw.get("match_quality")
        unaligned = alignment_raw.get("unaligned_intervals", [])
        if not isinstance(unaligned, list):
            unaligned = []
        alignment_problems: list[str] = []
        if recorded_status not in ALIGNMENT_STATUSES:
            alignment_problems.append(
                f"recorded alignment status {recorded_status!r} is invalid"
            )
        if offset is not None and (
            isinstance(offset, bool) or not isinstance(offset, (int, float))
        ):
            alignment_problems.append("recorded alignment offset_seconds is not numeric")
        if match_quality is not None and (
            isinstance(match_quality, bool)
            or not isinstance(match_quality, (int, float))
            or not 0 <= float(match_quality) <= 1
        ):
            alignment_problems.append("recorded alignment match_quality is invalid")
        effective_status = recorded_status
        reason: str | None = None
        if alignment_problems:
            effective_status = "unavailable"
            reason = "; ".join(alignment_problems)
        elif recorded_status != "success":
            reason = f"tactile stream alignment is {recorded_status}"
        else:
            if threshold_payload["status"] != "recorded":
                effective_status = "indeterminate"
                reason = "alignment thresholds are unavailable; success cannot be confirmed"
            elif match_quality is not None and float(match_quality) < float(
                thresholds.min_match_quality
            ):
                effective_status = "indeterminate"
                reason = "match quality is below the recorded alignment threshold"
        alignment_payload = {
            "status": effective_status,
            "recorded_status": recorded_status,
            "reason": reason,
            "offset_seconds": offset if isinstance(offset, (int, float)) and not isinstance(offset, bool) else None,
            "match_quality": match_quality if isinstance(match_quality, (int, float)) and not isinstance(match_quality, bool) else None,
            "unaligned_intervals": deepcopy(list(unaligned)),
            "evidence_refs": evidence_refs,
            "adapter_id": adapter.adapter_id if hasattr(adapter, "adapter_id") else resolved_id,
            "adapter_version": adapter.version,
            "threshold_version": thresholds.version,
            "min_match_quality": thresholds.min_match_quality,
            "time_tolerance_seconds": thresholds.time_tolerance_seconds,
        }
        if effective_status == "success":
            decisions = self._recorded_decisions(
                decisions_raw,
                evidence_refs=evidence_refs,
                adapter_version=adapter.version,
                threshold_version=thresholds.version,
                offset_seconds=alignment_payload["offset_seconds"],
            )
            status = "recorded"
        elif effective_status == "unavailable":
            decisions = self._indeterminate_decisions(
                reason or "alignment result is unavailable",
                adapter_version=adapter.version,
                threshold_version=thresholds.version,
                offset_seconds=alignment_payload["offset_seconds"],
                alignment_status=effective_status,
            )
            status = "unavailable"
        else:
            decisions = self._indeterminate_decisions(
                reason or f"tactile stream alignment is {effective_status}",
                adapter_version=adapter.version,
                threshold_version=thresholds.version,
                offset_seconds=alignment_payload["offset_seconds"],
                alignment_status=effective_status,
            )
            status = "indeterminate"
        return {
            "status": status,
            "episode_index": episode_index,
            "episode_id": episode_id,
            "reason": reason,
            "adapter": adapter_payload,
            "thresholds": threshold_payload,
            "alignment": alignment_payload,
            "decisions": decisions,
            "contact": decisions["contact"],
            "slip": decisions["slip"],
            "evidence_refs": evidence_refs,
            "selection": selection,
        }

    def _indeterminate_decisions(
        self,
        reason: str,
        *,
        adapter_version: str | None,
        threshold_version: str | None,
        offset_seconds: float | None,
        alignment_status: str,
    ) -> dict[str, dict[str, Any]]:
        return {
            kind: {
                "kind": kind,
                "status": "indeterminate",
                "decision": None,
                "evidence_refs": [],
                "confidence": None,
                "limitations": [reason],
                "limitation": reason,
                "reason": reason,
                "alignment_status": alignment_status,
                "adapter_version": adapter_version,
                "threshold_version": threshold_version,
                "offset_seconds": offset_seconds,
            }
            for kind in ("contact", "slip")
        }

    def _recorded_decisions(
        self,
        raw: Mapping[str, Mapping[str, Any]],
        *,
        evidence_refs: list[str],
        adapter_version: str,
        threshold_version: str,
        offset_seconds: float | None,
    ) -> dict[str, dict[str, Any]]:
        decisions: dict[str, dict[str, Any]] = {}
        for kind in ("contact", "slip"):
            entry = raw.get(kind)
            if entry is None:
                decisions[kind] = {
                    "kind": kind,
                    "status": "unavailable",
                    "decision": None,
                    "evidence_refs": list(evidence_refs),
                    "confidence": None,
                    "limitations": ["no recorded decision is available for this evidence"],
                    "limitation": "no recorded decision is available for this evidence",
                    "reason": "no recorded decision is available for this evidence",
                    "alignment_status": "success",
                    "adapter_version": adapter_version,
                    "threshold_version": threshold_version,
                    "offset_seconds": offset_seconds,
                }
                continue
            status = entry.get("status")
            decision = entry.get("decision")
            refs_raw = entry.get("evidence_refs")
            refs = (
                [str(item) for item in refs_raw if isinstance(item, str)]
                if isinstance(refs_raw, list)
                else list(evidence_refs)
            )
            confidence = entry.get("confidence")
            if confidence is not None and (
                isinstance(confidence, bool)
                or not isinstance(confidence, (int, float))
                or not 0 <= float(confidence) <= 1
            ):
                confidence = None
            limitations_raw = entry.get("limitations")
            limitations: list[str] = []
            if isinstance(limitations_raw, list):
                limitations = [str(item) for item in limitations_raw]
            limitation = entry.get("limitation")
            if isinstance(limitation, str) and limitation:
                limitations.append(limitation)
            reason = entry.get("reason")
            if status == "recorded" and decision in DECISIONS:
                decisions[kind] = {
                    "kind": kind,
                    "status": "recorded",
                    "decision": decision,
                    "evidence_refs": refs,
                    "confidence": confidence,
                    "limitations": limitations,
                    "limitation": limitation if isinstance(limitation, str) else "",
                    "reason": reason if isinstance(reason, str) else None,
                    "alignment_status": "success",
                    "adapter_version": adapter_version,
                    "threshold_version": threshold_version,
                    "offset_seconds": offset_seconds,
                }
            else:
                failure = (
                    reason
                    if isinstance(reason, str) and reason
                    else (
                        "no contact or slip conclusion is supported by the recorded decision"
                    )
                )
                decisions[kind] = {
                    "kind": kind,
                    "status": "indeterminate",
                    "decision": None,
                    "evidence_refs": refs,
                    "confidence": confidence,
                    "limitations": limitations or [failure],
                    "limitation": failure,
                    "reason": failure,
                    "alignment_status": "success",
                    "adapter_version": adapter_version,
                    "threshold_version": threshold_version,
                    "offset_seconds": offset_seconds,
                }
        return decisions


__all__ = ["EvidenceGovernanceService"]
