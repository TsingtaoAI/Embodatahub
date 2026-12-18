"""Shared adapter contract test suite.

Every adapter that implements the versioned contract must pass this suite.
The helper checks the declaration, input validation, normalized metadata,
episode/frame access and fail-closed sidecar behavior using only the public
contract, registry and adapter interfaces.
"""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from robot_data_studio.formats import (
    ConflictingAdapterRegistration,
    ContractNotFoundError,
    CorruptDatasetError,
    DatasetAdapterContract,
    FormatRegistry,
    MissingSidecarError,
    UnsupportedDatasetFormat,
    read_adapter_contract,
    validate_required_sidecars,
)
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary


@dataclass(frozen=True)
class AdapterContractSuiteResult:
    contract: DatasetAdapterContract
    metadata: DatasetMetadata
    episodes: tuple[EpisodeSummary, ...]
    frames: dict[int, tuple[EpisodeFrame, ...]]


def _registry_with_adapter(
    adapter_cls: type,
    contract: DatasetAdapterContract,
) -> FormatRegistry:
    registry = FormatRegistry()
    try:
        existing = registry.adapter_contract(
            contract.identity.format_id,
            contract.identity.format_version,
        )
    except ContractNotFoundError:
        registry.register_adapter(adapter_cls)
    else:
        if existing != contract:
            conflicts = "existing built-in contract differs from adapter declaration"
            raise ConflictingAdapterRegistration(
                contract.identity.format_id,
                contract.identity.format_version,
                [conflicts],
            )
    return registry


def _check_finite_numbers(values: list[float], *, context: str) -> None:
    for index, value in enumerate(values):
        assert not isinstance(value, bool) and isinstance(value, (int, float)), (
            f"{context}[{index}] is not numeric: {value!r}"
        )
        assert math.isfinite(float(value)), (
            f"{context}[{index}] is not finite: {value!r}"
        )


def run_adapter_contract_suite(
    adapter_cls: type,
    fixture_root: str | Path,
    *,
    tmp_path: Path,
    expected_episode_count: int | None = None,
) -> AdapterContractSuiteResult:
    contract = read_adapter_contract(adapter_cls)
    identity = contract.identity
    declared_format_id = getattr(adapter_cls, "format_id", identity.format_id)
    if declared_format_id != identity.format_id:
        raise AssertionError(
            f"adapter format_id {declared_format_id!r} does not match contract "
            f"{identity.format_id!r}"
        )
    root = Path(fixture_root).expanduser().resolve()
    if not root.is_dir():
        raise AssertionError(f"fixture root does not exist as a directory: {root}")
    validate_required_sidecars(contract, root)
    for requirement in contract.sidecar_requirements:
        if requirement.required and not (root / requirement.path).is_file():
            raise AssertionError(
                f"declared required sidecar is missing from fixture: {requirement.path}"
            )

    adapter_cls.validate_input(root)
    if not adapter_cls.probe(root):
        raise AssertionError("adapter probe did not recognise its own fixture")
    registry = _registry_with_adapter(adapter_cls, contract)
    probed = registry.probe_dataset(root)
    if probed != identity.format_id:
        raise AssertionError(
            f"registry probe returned {probed!r}, expected {identity.format_id!r}"
        )
    adapter = registry.open_dataset(root)
    hinted = registry.open_dataset(root, format_hint=identity.format_id)
    metadata = adapter.metadata()
    hinted_metadata = hinted.metadata()
    if metadata != hinted_metadata:
        raise AssertionError("auto-detected and hinted opens returned different metadata")

    if metadata.path != str(root):
        raise AssertionError(f"metadata.path {metadata.path!r} does not equal {str(root)!r}")
    if metadata.format != identity.format_id:
        raise AssertionError(
            f"metadata.format {metadata.format!r} != {identity.format_id!r}"
        )
    if metadata.version != identity.format_version:
        raise AssertionError(
            f"metadata.version {metadata.version!r} != {identity.format_version!r}"
        )
    if not isinstance(metadata.robot_type, str) or not metadata.robot_type.strip():
        raise AssertionError("metadata.robot_type must be non-empty text")
    if not math.isfinite(metadata.fps) or metadata.fps <= 0:
        raise AssertionError(f"metadata.fps must be positive and finite: {metadata.fps!r}")
    if not isinstance(metadata.features, dict) or not metadata.features:
        raise AssertionError("metadata.features must be a non-empty mapping")

    episodes = tuple(adapter.list_episodes())
    if not episodes:
        raise AssertionError("adapter returned no episodes for its fixture")
    if expected_episode_count is not None and len(episodes) != expected_episode_count:
        raise AssertionError(
            f"expected {expected_episode_count} episodes, got {len(episodes)}"
        )
    if len(adapter.list_episodes(limit=1)) != 1:
        raise AssertionError("list_episodes(limit=1) did not return one episode")
    indices = [episode.episode_index for episode in episodes]
    if len(set(indices)) != len(indices):
        raise AssertionError(f"duplicate episode indices: {indices}")
    if metadata.total_episodes != len(episodes):
        raise AssertionError(
            f"metadata.total_episodes {metadata.total_episodes} != {len(episodes)}"
        )
    total_frames = sum(episode.length for episode in episodes)
    if metadata.total_frames != total_frames:
        raise AssertionError(
            f"metadata.total_frames {metadata.total_frames} != {total_frames}"
        )
    if not contract.capabilities.supports_video and metadata.video_keys:
        raise AssertionError("supports_video is false but metadata.video_keys is non-empty")
    if not contract.capabilities.supports_subtasks:
        for episode in episodes:
            if episode.subtasks:
                raise AssertionError(
                    "supports_subtasks is false but an episode declares subtasks"
                )

    frames_by_episode: dict[int, tuple[EpisodeFrame, ...]] = {}
    for episode in episodes:
        if episode.length <= 0:
            raise AssertionError(f"episode {episode.episode_index} has non-positive length")
        if not math.isfinite(episode.duration_seconds) or episode.duration_seconds <= 0:
            raise AssertionError(
                f"episode {episode.episode_index} has invalid duration_seconds"
            )
        if not episode.tasks:
            raise AssertionError(f"episode {episode.episode_index} has no tasks")
        if not contract.capabilities.supports_video and episode.video_files:
            raise AssertionError(
                "supports_video is false but an episode declares video_files"
            )
        single = adapter.episode(episode.episode_index)
        if single != episode:
            raise AssertionError(
                f"episode({episode.episode_index}) differs from list_episodes()"
            )
        try:
            adapter.episode(max(indices) + 1000)
        except KeyError:
            pass
        else:
            raise AssertionError("adapter.episode did not raise KeyError for unknown index")
        if not contract.capabilities.supports_frames:
            continue
        frames = tuple(adapter.read_episode_frames(episode.episode_index))
        if len(frames) != episode.length:
            raise AssertionError(
                f"episode {episode.episode_index} frame count {len(frames)} != {episode.length}"
            )
        previous_timestamp: float | None = None
        for position, frame in enumerate(frames):
            if frame.frame_index != position:
                raise AssertionError(
                    f"episode {episode.episode_index} frame_index {frame.frame_index} != {position}"
                )
            _check_finite_numbers([frame.timestamp], context="timestamp")
            if frame.timestamp < 0:
                raise AssertionError("frame timestamp must be non-negative")
            if previous_timestamp is not None and frame.timestamp < previous_timestamp:
                raise AssertionError("frame timestamps must be non-decreasing")
            previous_timestamp = frame.timestamp
            _check_finite_numbers(frame.observation_state, context="observation_state")
            _check_finite_numbers(frame.action, context="action")
        frames_by_episode[episode.episode_index] = frames

    required_sidecars: list[Any] = [
        requirement for requirement in contract.sidecar_requirements if requirement.required
    ]
    if required_sidecars:
        missing_root = tmp_path / f"{identity.format_id}-missing-sidecar"
        shutil.copytree(root, missing_root)
        primary = required_sidecars[0]
        (missing_root / primary.path).unlink()
        try:
            registry.open_dataset(missing_root, format_hint=identity.format_id)
        except MissingSidecarError as error:
            if primary.path not in str(error):
                raise AssertionError(
                    f"missing sidecar error does not name {primary.path}: {error}"
                ) from error
        else:
            raise AssertionError("missing required sidecar did not raise MissingSidecarError")

        corrupt_root = tmp_path / f"{identity.format_id}-corrupt-sidecar"
        shutil.copytree(root, corrupt_root)
        (corrupt_root / primary.path).write_text("{not valid json", encoding="utf-8")
        try:
            registry.open_dataset(corrupt_root, format_hint=identity.format_id)
        except CorruptDatasetError as error:
            if primary.path not in str(error):
                raise AssertionError(
                    f"corrupt sidecar error does not name {primary.path}: {error}"
                ) from error
        else:
            raise AssertionError("corrupt sidecar did not raise CorruptDatasetError")
        try:
            registry.open_dataset(corrupt_root)
        except CorruptDatasetError:
            pass
        except UnsupportedDatasetFormat as error:
            raise AssertionError(
                "corrupt declared sidecar must fail closed instead of being reported "
                f"as an unknown format: {error}"
            ) from error
        else:
            raise AssertionError(
                "corrupt declared sidecar was not rejected during auto-detection"
            )

    return AdapterContractSuiteResult(
        contract=contract,
        metadata=metadata,
        episodes=episodes,
        frames=frames_by_episode,
    )
