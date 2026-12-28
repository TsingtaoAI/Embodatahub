"""Project field dictionary lookup and cross-episode consistency reporting."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from robot_data_studio.quality.field_consistency import (
    EpisodeFieldObservation,
    build_field_consistency_report,
)
from robot_data_studio.quality.field_dictionary import (
    FieldDictionary,
    FieldDictionaryError,
    FieldDictionaryStore,
)

from .storage import GovernanceJsonStore, ProjectBindingResolver, read_json_artifact

OBSERVATIONS_PATH = "governance/field-consistency/observations.json"
OBSERVATIONS_DIR = "governance/field-consistency/observations"


class FieldGovernanceService:
    def __init__(self, projects: Any) -> None:
        self.projects = projects

    def _project_dir(self, project_id: str) -> Path:
        return self.projects.project_artifact_dir(project_id)

    def _artifact_root(self) -> Path:
        return Path(getattr(self.projects, "artifact_root", self._project_dir("__none__")))

    def _dictionary_store(self, project_id: str) -> FieldDictionaryStore:
        factory = getattr(self.projects, "_field_dictionary_store", None)
        if callable(factory):
            return factory(project_id)
        return FieldDictionaryStore(self._project_dir(project_id) / "field-dictionaries")

    def _store_root(self, project_id: str) -> Path:
        return self._project_dir(project_id) / "field-dictionaries"

    def register_dictionary(self, project_id: str, document: object) -> FieldDictionary:
        """Register an immutable dictionary version and bind it as current."""
        self.projects.project(project_id)
        project_dir = self._project_dir(project_id)
        current = ProjectBindingResolver(project_dir, self._artifact_root()).resolve(
            "field_dictionary"
        )
        if current.status == "unavailable":
            raise ValueError(
                "field dictionary binding is unavailable and will not be overwritten: "
                f"{current.reason}"
            )
        dictionary = self._dictionary_store(project_id).register(document)
        binding = {
            "dictionary_id": dictionary.dictionary_id,
            "version": dictionary.version,
            "dictionary_digest": dictionary.content_digest(),
        }
        if current.status == "recorded" and current.path:
            source_path = Path(current.path).resolve()
            try:
                relative_path = source_path.relative_to(project_dir.resolve()).as_posix()
            except ValueError as error:
                raise ValueError("field dictionary binding is outside the project") from error
            if relative_path == "governance/bindings.json":
                store = GovernanceJsonStore(project_dir, relative_path)

                def update(existing: dict[str, Any] | None):
                    value = existing or {}
                    value["field_dictionary"] = binding
                    return value, None

                store.mutate(update)
            elif relative_path in {
                "governance/field_dictionary_binding.json",
                "governance/field-dictionary-binding.json",
            }:
                GovernanceJsonStore(project_dir, relative_path).write(binding)
            else:
                raise ValueError("field dictionary binding uses an unsupported location")
        else:
            GovernanceJsonStore(
                project_dir, "governance/field_dictionary_binding.json"
            ).write(binding)
        return dictionary

    # ── candidates and binding ─────────────────────────────────────────
    def _registered_candidates(self, project_id: str) -> list[dict[str, str]]:
        root = self._store_root(project_id)
        if not root.is_dir():
            return []
        candidates: list[dict[str, str]] = []
        try:
            directories = sorted(path for path in root.iterdir() if path.is_dir())
        except OSError:
            return []
        for directory in directories:
            try:
                files = sorted(directory.glob("*.json"))
            except OSError:
                continue
            for path in files:
                candidates.append(
                    {
                        "dictionary_id": directory.name,
                        "version": path.stem,
                        "path": str(path.relative_to(self._project_dir(project_id))),
                    }
                )
        return candidates

    def _binding_candidates(
        self, project_id: str
    ) -> tuple[list[dict[str, Any]], str | None]:
        candidates: list[dict[str, Any]] = []
        binder = ProjectBindingResolver(self._project_dir(project_id), self._artifact_root())
        binding = binder.resolve("field_dictionary")
        if binding.status == "unavailable":
            return [], binding.reason or "field dictionary binding is unavailable"
        if binding.status == "recorded":
            data = binding.data
            dictionary_id = data.get("dictionary_id") or data.get("id")
            version = (
                data.get("version")
                or data.get("dictionary_version")
                or data.get("dictionaryVersion")
            )
            digest = data.get("dictionary_digest") or data.get("digest")
            if not isinstance(dictionary_id, str) or not dictionary_id.strip() or not isinstance(
                version, str
            ) or not version.strip():
                return [], "field dictionary binding is missing dictionary_id or version"
            entry: dict[str, Any] = {
                "dictionary_id": dictionary_id.strip(),
                "version": version.strip(),
                "source": "governance-binding",
            }
            if isinstance(digest, str) and digest.strip():
                entry["dictionary_digest"] = digest.strip()
            candidates.append(entry)
        try:
            config = self.projects.filter_config(project_id)
            profile = getattr(config, "field_rules", None)
        except Exception:  # noqa: BLE001 - filter config is optional context
            profile = None
        if profile is not None:
            dictionary_id = getattr(profile, "dictionary_id", None)
            version = getattr(profile, "dictionary_version", None)
            digest = getattr(profile, "dictionary_digest", None)
            if dictionary_id is not None or version is not None or digest is not None:
                if not isinstance(dictionary_id, str) or not dictionary_id.strip() or not isinstance(
                    version, str
                ) or not version.strip():
                    return [], "filter configuration has an incomplete dictionary reference"
                entry = {
                    "dictionary_id": dictionary_id.strip(),
                    "version": version.strip(),
                    "source": "filter-config",
                }
                if isinstance(digest, str) and digest.strip():
                    entry["dictionary_digest"] = digest.strip()
                candidates.append(entry)
        deduplicated: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for entry in candidates:
            key = (entry["dictionary_id"], entry["version"])
            if key in seen:
                # Two sources naming the same version are one candidate; retain a
                # digest only when both agree or only one declares it.
                existing = next(
                    item
                    for item in deduplicated
                    if (item["dictionary_id"], item["version"]) == key
                )
                existing_digest = existing.get("dictionary_digest")
                candidate_digest = entry.get("dictionary_digest")
                if existing_digest and candidate_digest and existing_digest != candidate_digest:
                    return [], (
                        f"conflicting digests are recorded for field dictionary {key[0]}@{key[1]}"
                    )
                continue
            seen.add(key)
            deduplicated.append(entry)
        return deduplicated, None

    def resolve_dictionary_selection(
        self,
        project_id: str,
        dictionary_id: str | None,
        version: str | None,
    ) -> tuple[FieldDictionary | None, dict[str, Any]]:
        selection: dict[str, Any] = {
            "requested": {
                "dictionary_id": dictionary_id,
                "version": version,
            },
            "source": "none",
            "is_current": False,
            "historical": False,
            "candidates": [],
        }
        candidates, binding_error = self._binding_candidates(project_id)
        selection["candidates"] = candidates
        if binding_error is not None:
            selection["reason"] = binding_error
            return None, selection
        store = self._dictionary_store(project_id)
        explicit_id = dictionary_id.strip() if isinstance(dictionary_id, str) else dictionary_id
        explicit_version = version.strip() if isinstance(version, str) else version
        if dictionary_id is not None and not explicit_id:
            selection["reason"] = "dictionary_id must not be empty"
            return None, selection
        if version is not None and not explicit_version:
            selection["reason"] = "version must not be empty"
            return None, selection
        if len(candidates) > 1 and (explicit_id is None or explicit_version is None):
            selection["reason"] = (
                "multiple field dictionary candidates exist; supply dictionary_id and version"
            )
            return None, selection
        target_id = explicit_id
        target_version = explicit_version
        digest: str | None = None
        if target_id is None or target_version is None:
            if len(candidates) != 1:
                selection["reason"] = (
                    "no field dictionary binding is recorded for this project"
                    if not candidates
                    else "multiple field dictionary candidates exist; supply dictionary_id and version"
                )
                return None, selection
            bound = candidates[0]
            if target_id is None:
                target_id = bound["dictionary_id"]
            elif target_id != bound["dictionary_id"]:
                selection["reason"] = (
                    f"requested dictionary_id {target_id!r} does not match the recorded binding"
                )
                return None, selection
            if target_version is None:
                target_version = bound["version"]
            digest = bound.get("dictionary_digest")
            selection["source"] = "binding"
            if bound["source"]:
                selection["binding_source"] = bound["source"]
        elif explicit_id is not None and explicit_version is not None:
            selection["source"] = "explicit"
            for bound in candidates:
                if (
                    bound["dictionary_id"] == explicit_id
                    and bound["version"] == explicit_version
                ):
                    digest = bound.get("dictionary_digest")
                    selection["binding_source"] = bound["source"]
                    selection["is_current"] = True
                    break
        assert target_id is not None and target_version is not None
        try:
            dictionary = store.resolve(
                target_id, target_version, expected_digest=digest
            )
        except FieldDictionaryError as error:
            selection["reason"] = (
                f"field dictionary {target_id}@{target_version} is unavailable: {error}"
            )
            return None, selection
        selection["dictionary_id"] = dictionary.dictionary_id
        selection["version"] = dictionary.version
        if selection["source"] == "binding":
            selection["is_current"] = True
        selection["historical"] = not bool(selection["is_current"]) and explicit_id is not None
        return dictionary, selection

    @staticmethod
    def _declaration_payload(
        dictionary: FieldDictionary, declaration: Any
    ) -> dict[str, Any]:
        payload = declaration.as_dict()
        version_ref = f"{dictionary.dictionary_id}@{dictionary.version}"
        payload["declaration_ref"] = f"{version_ref}#{declaration.path}"
        payload["version_ref"] = version_ref
        return payload

    def get_dictionary(
        self,
        project_id: str,
        *,
        dictionary_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        dictionary, selection = self.resolve_dictionary_selection(
            project_id, dictionary_id, version
        )
        if dictionary is None:
            return {
                "status": "unavailable",
                "reason": selection.get("reason")
                or "field dictionary is unavailable",
                "dictionary_id": selection.get("dictionary_id"),
                "version": selection.get("version"),
                "dictionary_version": selection.get("version"),
                "is_current": False,
                "historical": bool(selection.get("historical")),
                "fields": [],
                "field_count": 0,
                "candidates": selection.get("candidates", []),
                "selection": selection,
            }
        fields = [
            self._declaration_payload(dictionary, declaration)
            for declaration in dictionary.fields
        ]
        return {
            "status": "recorded",
            "dictionary_id": dictionary.dictionary_id,
            "version": dictionary.version,
            "dictionary_version": dictionary.version,
            "schema_version": dictionary.schema_version,
            "dictionary_digest": dictionary.content_digest(),
            "is_current": bool(selection.get("is_current")),
            "historical": bool(selection.get("historical")),
            "fields": fields,
            "field_count": len(fields),
            "declared_paths": [declaration.path for declaration in dictionary.fields],
            "selection": selection,
            "candidates": selection.get("candidates", []),
        }

    # ── field consistency observations ─────────────────────────────────
    def _parse_observations(
        self, raw: Any, label: str
    ) -> tuple[list[EpisodeFieldObservation] | None, str | None]:
        entries: Any = raw
        if isinstance(raw, Mapping):
            entries = raw.get("observations", raw.get("episodes"))
        if not isinstance(entries, list):
            return None, f"{label} must be a list of episode observations"
        observations: list[EpisodeFieldObservation] = []
        for index, entry in enumerate(entries):
            try:
                observations.append(EpisodeFieldObservation.model_validate(entry))
            except (ValidationError, TypeError, ValueError) as error:
                return None, f"{label}[{index}] is invalid: {error}"
        return observations, None

    def _recorded_observations(
        self, project_id: str
    ) -> tuple[list[EpisodeFieldObservation] | None, str | None, str | None]:
        project_dir = self._project_dir(project_id)
        single = read_json_artifact(project_dir / OBSERVATIONS_PATH, schema_version=1)
        if single.status == "unavailable":
            return None, None, f"field consistency observations are unavailable: {single.reason}"
        directory = project_dir / OBSERVATIONS_DIR
        files: list[Path] = []
        if directory.is_dir():
            files = sorted(directory.glob("*.json"))
        if single.status == "recorded" and files:
            return (
                None,
                None,
                "both a combined and per-episode observation file are recorded; selection is ambiguous",
            )
        if single.status == "recorded":
            observations, error = self._parse_observations(
                single.data, "observations.json"
            )
            if error is not None:
                return None, None, error
            return observations, "recorded", None
        if files:
            observations = []
            for path in files:
                result = read_json_artifact(path, schema_version=1)
                if result.status != "recorded":
                    return (
                        None,
                        None,
                        f"recorded observations {path.name} are unavailable: {result.reason}",
                    )
                parsed, error = self._parse_observations(result.data, path.name)
                if error is not None:
                    return None, None, error
                assert parsed is not None
                observations.extend(parsed)
            return observations, "recorded", None
        return None, None, None

    def _derived_observations(
        self, project_id: str
    ) -> tuple[list[EpisodeFieldObservation] | None, str | None]:
        try:
            reader = self.projects.reader(project_id)
            metadata = reader.metadata()
            episodes = reader.list_episodes()
        except Exception as error:  # noqa: BLE001 - reader failures are unavailable
            return None, f"episode metadata could not be read: {error}"
        fps = metadata.fps
        if isinstance(fps, bool) or not isinstance(fps, (int, float)) or fps <= 0:
            return None, "dataset frame rate is not available for frequency checks"
        names: list[str] = []
        for value in (
            *getattr(metadata, "scalar_keys", []),
            *getattr(metadata, "video_keys", []),
            *getattr(metadata, "features", {}).keys(),
        ):
            if isinstance(value, str) and value and value not in names:
                names.append(value)
        if not names:
            return None, "dataset metadata does not declare any field names"
        features = getattr(metadata, "features", {}) or {}
        units: dict[str, str] = {}
        for name in names:
            descriptor = features.get(name)
            if isinstance(descriptor, Mapping):
                unit = descriptor.get("unit") or descriptor.get("units")
                if isinstance(unit, str) and unit.strip():
                    units[name] = unit.strip()
        units_value: dict[str, str] | None = (
            units if len(units) == len(names) else (units or None)
        )
        camera_order = [
            key for key in getattr(metadata, "video_keys", []) if isinstance(key, str) and key
        ]
        observations: list[EpisodeFieldObservation] = []
        for summary in episodes:
            observations.append(
                EpisodeFieldObservation(
                    episode_index=summary.episode_index,
                    field_names=list(names),
                    sampling_rates_hz={name: float(fps) for name in names},
                    camera_order=list(camera_order) if camera_order else None,
                    units=dict(units_value) if units_value else None,
                )
            )
        return observations, None

    def get_consistency(
        self,
        project_id: str,
        *,
        dictionary_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        dictionary, selection = self.resolve_dictionary_selection(
            project_id, dictionary_id, version
        )
        if dictionary is None:
            reason = selection.get("reason") or "field dictionary is unavailable"
            return {
                "status": "unavailable",
                "reason": reason,
                "dictionary_id": selection.get("dictionary_id"),
                "dictionary_version": selection.get("version"),
                "dictionary_digest": None,
                "evaluated_episodes": 0,
                "mismatches": [],
                "limitations": [reason],
                "candidates": selection.get("candidates", []),
                "selection": selection,
            }
        observations, source, recorded_error = self._recorded_observations(project_id)
        if recorded_error is not None:
            return {
                "status": "unavailable",
                "reason": recorded_error,
                "dictionary_id": dictionary.dictionary_id,
                "dictionary_version": dictionary.version,
                "dictionary_digest": dictionary.content_digest(),
                "evaluated_episodes": 0,
                "mismatches": [],
                "limitations": [recorded_error],
                "selection": selection,
            }
        if observations is None:
            observations, derived_error = self._derived_observations(project_id)
            if derived_error is not None or observations is None:
                reason = derived_error or "episode field observations are unavailable"
                return {
                    "status": "unavailable",
                    "reason": reason,
                    "dictionary_id": dictionary.dictionary_id,
                    "dictionary_version": dictionary.version,
                    "dictionary_digest": dictionary.content_digest(),
                    "evaluated_episodes": 0,
                    "mismatches": [],
                    "limitations": [reason],
                    "selection": selection,
                }
            source = "derived"
        try:
            report = build_field_consistency_report(dictionary, observations)
        except ValueError as error:
            reason = f"field consistency report could not be computed: {error}"
            return {
                "status": "unavailable",
                "reason": reason,
                "dictionary_id": dictionary.dictionary_id,
                "dictionary_version": dictionary.version,
                "dictionary_digest": dictionary.content_digest(),
                "evaluated_episodes": 0,
                "mismatches": [],
                "limitations": [reason],
                "selection": selection,
            }
        payload = report.model_dump()
        version_ref = f"{dictionary.dictionary_id}@{dictionary.version}"
        for mismatch in payload.get("mismatches", []):
            mismatch["dictionary_version"] = dictionary.version
            mismatch["version_ref"] = version_ref
        return {
            **payload,
            "status": report.status,
            "source": source or "derived",
            "selection": selection,
            "candidates": selection.get("candidates", []),
        }


__all__ = ["FieldGovernanceService"]
