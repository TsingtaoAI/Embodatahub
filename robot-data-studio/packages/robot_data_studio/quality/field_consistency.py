"""Dataset-level field consistency reporting against a versioned dictionary.

Each episode reports the declarations it actually observed; the report compares
field names, sampling rates, camera order and units across the dataset and with
the resolved field dictionary. Missing observations and missing dictionary
declarations are explicit limitations or findings and never produce a pass.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from robot_data_studio.quality.field_dictionary import FieldDictionary

FieldConsistencyDimension = Literal["naming", "frequency", "camera_order", "unit"]
FieldConsistencyCode = Literal[
    "unknown_field",
    "missing_field",
    "missing_declaration",
    "unit_mismatch",
    "sampling_rate_mismatch",
    "camera_order_mismatch",
]
FieldConsistencyStatus = Literal[
    "consistent",
    "inconsistent",
    "indeterminate",
    "unavailable",
]


class EpisodeFieldObservation(BaseModel):
    """Declarations one episode reports for dataset-level consistency checks.

    Omitted fields (``None``) are not observed and never default to an empty or
    canonical value. Quantitative declarations must be finite and positive.
    """

    model_config = ConfigDict(extra="forbid")

    episode_index: int = Field(ge=0)
    field_names: list[str] | None = None
    sampling_rates_hz: dict[str, float] | None = None
    camera_order: list[str] | None = None
    units: dict[str, str] | None = None

    @field_validator("field_names")
    @classmethod
    def _field_names(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [name.strip() for name in value]
        if any(not name for name in cleaned):
            raise ValueError("field names must not be empty")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("field names must not contain duplicates")
        return cleaned

    @field_validator("camera_order")
    @classmethod
    def _camera_order(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [name.strip() for name in value]
        if any(not name for name in cleaned):
            raise ValueError("camera order entries must not be empty")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("camera order must not contain duplicates")
        return cleaned

    @field_validator("sampling_rates_hz")
    @classmethod
    def _sampling_rates(
        cls, value: dict[str, float] | None
    ) -> dict[str, float] | None:
        if value is None:
            return None
        for path, rate in value.items():
            if not path.strip():
                raise ValueError("sampling rate field paths must not be empty")
            if not math.isfinite(rate) or rate <= 0:
                raise ValueError(
                    f"sampling rate for {path!r} must be finite and positive"
                )
        return value

    @field_validator("units")
    @classmethod
    def _units(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        for path, unit in value.items():
            if not path.strip() or not unit.strip():
                raise ValueError("unit paths and values must not be empty")
        return value


class FieldConsistencyMismatch(BaseModel):
    """One enumerated inconsistency and the episodes it involves."""

    model_config = ConfigDict(extra="forbid")

    dimension: FieldConsistencyDimension
    code: FieldConsistencyCode
    episode_indexes: list[int]
    field_path: str | None = None
    expected: Any = None
    observed: Any = None
    message: str


class FieldConsistencyReport(BaseModel):
    """Dataset-level consistency result bound to one field dictionary version."""

    model_config = ConfigDict(extra="forbid")

    dictionary_id: str
    dictionary_version: str
    dictionary_digest: str
    status: FieldConsistencyStatus
    evaluated_episodes: int
    mismatches: list[FieldConsistencyMismatch] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


def _same_rate(first: float, second: float) -> bool:
    return math.isclose(first, second, rel_tol=1e-9, abs_tol=1e-9)


def _ordered_episode_values(
    values_by_episode: dict[int, Any],
) -> dict[str, Any]:
    return {
        str(episode_index): values_by_episode[episode_index]
        for episode_index in sorted(values_by_episode)
    }


def _naming_mismatches(
    dictionary: FieldDictionary,
    observations: list[EpisodeFieldObservation],
) -> tuple[list[FieldConsistencyMismatch], list[str]]:
    mismatches: list[FieldConsistencyMismatch] = []
    limitations: list[str] = []
    declared = {declaration.path for declaration in dictionary.fields}
    for observation in observations:
        if observation.field_names is None:
            limitations.append(
                f"episode {observation.episode_index} did not record field names"
            )
            continue
        observed = set(observation.field_names)
        for path in sorted(observed - declared):
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="naming",
                    code="unknown_field",
                    episode_indexes=[observation.episode_index],
                    field_path=path,
                    expected=sorted(declared),
                    observed=path,
                    message=(
                        f"Episode {observation.episode_index} declares field {path!r} "
                        f"which is not in field dictionary {dictionary.dictionary_id}@"
                        f"{dictionary.version}."
                    ),
                )
            )
        for path in sorted(declared - observed):
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="naming",
                    code="missing_field",
                    episode_indexes=[observation.episode_index],
                    field_path=path,
                    expected=path,
                    observed=None,
                    message=(
                        f"Episode {observation.episode_index} omits dictionary field "
                        f"{path!r} from {dictionary.dictionary_id}@{dictionary.version}."
                    ),
                )
            )
    return mismatches, limitations


def _frequency_mismatches(
    dictionary: FieldDictionary,
    observations: list[EpisodeFieldObservation],
) -> tuple[list[FieldConsistencyMismatch], list[str]]:
    mismatches: list[FieldConsistencyMismatch] = []
    limitations: list[str] = []
    rates_by_path: dict[str, dict[int, float]] = {}
    for observation in observations:
        if observation.sampling_rates_hz is None:
            limitations.append(
                f"episode {observation.episode_index} did not record sampling rates"
            )
            continue
        for path, rate in observation.sampling_rates_hz.items():
            rates_by_path.setdefault(path, {})[observation.episode_index] = rate
    for path in sorted(rates_by_path):
        by_episode = rates_by_path[path]
        episode_indexes = sorted(by_episode)
        observed = _ordered_episode_values(by_episode)
        declaration = dictionary.declaration_for(path)
        if declaration is None:
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="frequency",
                    code="missing_declaration",
                    episode_indexes=episode_indexes,
                    field_path=path,
                    observed=observed,
                    message=(
                        f"Field {path!r} sampling rates have no declaration in field "
                        f"dictionary {dictionary.dictionary_id}@{dictionary.version}."
                    ),
                )
            )
            continue
        rates = list(by_episode.values())
        differs_across_episodes = any(
            not _same_rate(rate, rates[0]) for rate in rates[1:]
        )
        differs_from_declaration = any(
            not _same_rate(rate, declaration.sampling_rate_hz) for rate in rates
        )
        if differs_across_episodes or differs_from_declaration:
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="frequency",
                    code="sampling_rate_mismatch",
                    episode_indexes=episode_indexes,
                    field_path=path,
                    expected=declaration.sampling_rate_hz,
                    observed=observed,
                    message=(
                        f"Field {path!r} sampling rates {observed} differ from expected "
                        f"{declaration.sampling_rate_hz:g} Hz declared by field dictionary "
                        f"{dictionary.dictionary_id}@{dictionary.version}."
                    ),
                )
            )
    return mismatches, limitations


def _unit_mismatches(
    dictionary: FieldDictionary,
    observations: list[EpisodeFieldObservation],
) -> tuple[list[FieldConsistencyMismatch], list[str]]:
    mismatches: list[FieldConsistencyMismatch] = []
    limitations: list[str] = []
    units_by_path: dict[str, dict[int, str]] = {}
    for observation in observations:
        if observation.units is None:
            limitations.append(
                f"episode {observation.episode_index} did not record field units"
            )
            continue
        for path, unit in observation.units.items():
            units_by_path.setdefault(path, {})[observation.episode_index] = unit
    for path in sorted(units_by_path):
        by_episode = units_by_path[path]
        episode_indexes = sorted(by_episode)
        observed = _ordered_episode_values(by_episode)
        declaration = dictionary.declaration_for(path)
        if declaration is None:
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="unit",
                    code="missing_declaration",
                    episode_indexes=episode_indexes,
                    field_path=path,
                    observed=observed,
                    message=(
                        f"Field {path!r} units have no declaration in field dictionary "
                        f"{dictionary.dictionary_id}@{dictionary.version}."
                    ),
                )
            )
            continue
        distinct_units = set(by_episode.values())
        differs_from_declaration = any(
            unit != declaration.unit for unit in by_episode.values()
        )
        if len(distinct_units) > 1 or differs_from_declaration:
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="unit",
                    code="unit_mismatch",
                    episode_indexes=episode_indexes,
                    field_path=path,
                    expected=declaration.unit,
                    observed=observed,
                    message=(
                        f"Field {path!r} units {observed} conflict with unit "
                        f"{declaration.unit!r} declared by field dictionary "
                        f"{dictionary.dictionary_id}@{dictionary.version}."
                    ),
                )
            )
    return mismatches, limitations


def _camera_order_mismatches(
    dictionary: FieldDictionary,
    observations: list[EpisodeFieldObservation],
) -> tuple[list[FieldConsistencyMismatch], list[str]]:
    mismatches: list[FieldConsistencyMismatch] = []
    limitations: list[str] = []
    declared = [declaration.path for declaration in dictionary.fields]
    declared_set = set(declared)
    for observation in observations:
        if observation.camera_order is None:
            limitations.append(
                f"episode {observation.episode_index} did not record camera order"
            )
            continue
        observed = list(observation.camera_order)
        undeclared = [camera for camera in observed if camera not in declared_set]
        for camera in undeclared:
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="camera_order",
                    code="missing_declaration",
                    episode_indexes=[observation.episode_index],
                    field_path=camera,
                    expected=None,
                    observed=observed,
                    message=(
                        f"Episode {observation.episode_index} camera {camera!r} has no "
                        f"declaration in field dictionary {dictionary.dictionary_id}@"
                        f"{dictionary.version}."
                    ),
                )
            )
        if undeclared:
            continue
        observed_set = set(observed)
        expected = [path for path in declared if path in observed_set]
        if observed != expected:
            mismatches.append(
                FieldConsistencyMismatch(
                    dimension="camera_order",
                    code="camera_order_mismatch",
                    episode_indexes=[observation.episode_index],
                    expected=expected,
                    observed=observed,
                    message=(
                        f"Episode {observation.episode_index} camera order {observed} "
                        f"differs from declared order {expected} in field dictionary "
                        f"{dictionary.dictionary_id}@{dictionary.version}."
                    ),
                )
            )
    return mismatches, limitations


def build_field_consistency_report(
    dictionary: FieldDictionary,
    observations: Iterable[EpisodeFieldObservation],
) -> FieldConsistencyReport:
    """Report every naming, frequency, camera-order and unit inconsistency."""
    items = list(observations)
    seen: set[int] = set()
    for observation in items:
        if observation.episode_index in seen:
            raise ValueError(
                f"episode {observation.episode_index} was observed more than once"
            )
        seen.add(observation.episode_index)
    metadata = {
        "dictionary_id": dictionary.dictionary_id,
        "dictionary_version": dictionary.version,
        "dictionary_digest": dictionary.content_digest(),
    }
    if not items:
        return FieldConsistencyReport(
            **metadata,
            status="unavailable",
            evaluated_episodes=0,
            limitations=[
                "no episode field observations were supplied; consistency cannot be "
                + "established"
            ],
        )
    mismatches: list[FieldConsistencyMismatch] = []
    limitations: list[str] = []
    for collect in (
        _naming_mismatches,
        _frequency_mismatches,
        _unit_mismatches,
        _camera_order_mismatches,
    ):
        found, notes = collect(dictionary, items)
        mismatches.extend(found)
        limitations.extend(notes)
    if mismatches:
        status: FieldConsistencyStatus = "inconsistent"
    elif limitations:
        status = "indeterminate"
    else:
        status = "consistent"
    return FieldConsistencyReport(
        **metadata,
        status=status,
        evaluated_episodes=len(items),
        mismatches=mismatches,
        limitations=limitations,
    )
