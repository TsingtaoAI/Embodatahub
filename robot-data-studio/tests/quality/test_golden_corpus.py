from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.quality.golden_corpus import (
    GoldenCorpusError,
    GoldenCorpusImmutableError,
    GoldenCorpusNotFoundError,
    GoldenCorpusStore,
    PairedCorpusError,
    load_corpus_version,
    validate_paired_episode,
)


def _quality_episode(episode_id: str = "ep-1") -> dict[str, Any]:
    return {
        "episode_id": episode_id,
        "instruction_verdict": "match",
        "outcome": "success",
        "human_rank": 1.0,
    }


def _paired_episode(
    episode_id: str,
    *,
    derivation: str = "recorded",
    video_path: str = "/data/videos/ep-1.mp4",
) -> dict[str, Any]:
    return {
        "episode_id": episode_id,
        "signal_derivations": {"action": derivation},
        "video_refs": [{"camera": "front", "path": video_path}],
        "truth_signal_source": "torque_sensor",
        "calibration_basis": "factory_calibration",
        "sync_basis": "hardware_trigger",
    }


def _paired_split(*episode_ids: str) -> dict[str, list[str]]:
    return {"train": list(episode_ids[:1]), "holdout": list(episode_ids[1:])}


def _create_quality_corpus(
    store: GoldenCorpusStore,
    *,
    corpus_id: str = "golden",
    version: str = "v1",
) -> Any:
    return store.create_version(
        corpus_id,
        version,
        purpose="quality_labels",
        episodes=[_quality_episode()],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="human_annotation",
    )


def test_quality_corpus_records_annotator_time_and_digest_on_freeze(
    tmp_path: Path,
) -> None:
    store = GoldenCorpusStore(tmp_path)
    draft = _create_quality_corpus(store)

    assert draft.frozen is False
    assert draft.annotators == ("annotator-a",)
    assert draft.annotated_at == "2026-12-18T10:00:00Z"
    assert draft.content_digest is None
    assert draft.split is None
    assert draft.training_episode_ids == ()
    assert draft.holdout_episode_ids == ()

    updated = store.update_draft(
        "golden", "v1", annotators=["annotator-a", "annotator-b"]
    )
    assert updated.annotators == ("annotator-a", "annotator-b")

    frozen = store.freeze(
        "golden", "v1", frozen_at="2026-12-18T12:00:00Z"
    )
    assert frozen.frozen is True
    assert frozen.frozen_at == "2026-12-18T12:00:00Z"
    assert frozen.content_digest is not None
    assert frozen.content_digest == frozen.compute_digest()
    assert frozen.content_digest != draft.compute_digest()


def test_frozen_version_cannot_be_edited_or_overwritten(tmp_path: Path) -> None:
    store = GoldenCorpusStore(tmp_path)
    _create_quality_corpus(store)
    frozen = store.freeze("golden", "v1", frozen_at="2026-12-18T12:00:00Z")

    with pytest.raises(GoldenCorpusImmutableError):
        store.update_draft("golden", "v1", source="changed")
    with pytest.raises(GoldenCorpusImmutableError):
        store.freeze("golden", "v1", frozen_at="2026-12-18T13:00:00Z")
    with pytest.raises(GoldenCorpusImmutableError):
        _create_quality_corpus(store)

    assert store.get_version("golden", "v1").content_digest == frozen.content_digest

    next_version = store.create_version(
        "golden",
        "v2",
        purpose="quality_labels",
        episodes=[_quality_episode("ep-2")],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T14:00:00Z",
        source="human_annotation",
    )
    assert next_version.content_digest is None
    assert store.get_version("golden", "v1").episode_keys == ("ep-1",)


def test_tampered_frozen_content_fails_digest_verification(tmp_path: Path) -> None:
    store = GoldenCorpusStore(tmp_path)
    _create_quality_corpus(store)
    store.freeze("golden", "v1", frozen_at="2026-12-18T12:00:00Z")
    path = tmp_path / "golden-corpora" / "golden" / "v1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["source"] = "tampered"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(GoldenCorpusError, match="content digest does not match"):
        store.get_version("golden", "v1")


def test_quality_corpus_rejects_training_split_and_missing_annotators(
    tmp_path: Path,
) -> None:
    store = GoldenCorpusStore(tmp_path)
    with pytest.raises(GoldenCorpusError, match="must not declare a training split"):
        store.create_version(
            "golden",
            "v1",
            purpose="quality_labels",
            episodes=[_quality_episode()],
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="human_annotation",
            split=_paired_split("ep-1"),
            split_version="split-v1",
        )
    with pytest.raises(GoldenCorpusError, match="at least one annotator"):
        store.create_version(
            "golden",
            "v1",
            purpose="quality_labels",
            episodes=[_quality_episode()],
            annotators=[],
            annotated_at="2026-12-18T10:00:00Z",
            source="human_annotation",
        )
    with pytest.raises(GoldenCorpusError, match="annotated_at"):
        store.create_version(
            "golden",
            "v1",
            purpose="quality_labels",
            episodes=[_quality_episode()],
            annotators=["annotator-a"],
            annotated_at="",
            source="human_annotation",
        )
    with pytest.raises(GoldenCorpusError, match="unknown fields"):
        load_corpus_version(
            {
                "corpus_id": "golden",
                "version": "v1",
                "purpose": "quality_labels",
                "status": "draft",
                "episodes": [_quality_episode()],
                "annotators": ["annotator-a"],
                "annotated_at": "2026-12-18T10:00:00Z",
                "source": "human_annotation",
                "unexpected": True,
            }
        )
    with pytest.raises(GoldenCorpusNotFoundError):
        store.get_version("golden", "missing")


def test_paired_corpus_requires_train_holdout_isolated_split(tmp_path: Path) -> None:
    store = GoldenCorpusStore(tmp_path)
    episodes = [
        _paired_episode("ep-train", video_path="/data/train.mp4"),
        _paired_episode("ep-holdout", video_path="/data/holdout.mp4"),
    ]
    def resolver(path: str) -> bool:
        return path in {"/data/train.mp4", "/data/holdout.mp4"}

    with pytest.raises(GoldenCorpusError, match="requires a split object"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=episodes,
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            video_exists=resolver,
        )
    with pytest.raises(GoldenCorpusError, match="overlap"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=episodes,
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            split={"train": ["ep-train"], "holdout": ["ep-train"]},
            split_version="split-v1",
            video_exists=resolver,
        )
    with pytest.raises(GoldenCorpusError, match="unknown episodes"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=episodes,
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            split={"train": ["ep-train"], "holdout": ["ep-ghost"]},
            split_version="split-v1",
            video_exists=resolver,
        )
    with pytest.raises(GoldenCorpusError, match="does not cover every episode"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=episodes,
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            split={"train": ["ep-train"], "holdout": []},
            split_version="split-v1",
            video_exists=resolver,
        )

    created = store.create_version(
        "paired",
        "v1",
        purpose="paired_training",
        episodes=episodes,
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="recorded_pairs",
        split={"train": ["ep-train"], "holdout": ["ep-holdout"]},
        split_version="split-v1",
        video_exists=resolver,
    )
    assert created.training_episode_ids == ("ep-train",)
    assert created.holdout_episode_ids == ("ep-holdout",)
    assert [item["episode_id"] for item in created.training_episodes()] == ["ep-train"]
    assert [item["episode_id"] for item in created.holdout_episodes()] == ["ep-holdout"]
    assert created.episodes[0]["action_source"] == "recorded"

    frozen = store.freeze(
        "paired", "v1", frozen_at="2026-12-18T12:00:00Z", video_exists=resolver
    )
    assert frozen.frozen is True
    with pytest.raises(GoldenCorpusError, match="video_exists resolver"):
        store.get_version("paired", "v1")
    reloaded = store.get_version("paired", "v1", video_exists=resolver)
    assert reloaded.content_digest == frozen.content_digest
    assert reloaded.split == {"train": ["ep-train"], "holdout": ["ep-holdout"]}


def test_paired_episode_requires_recorded_action_and_resolvable_video() -> None:
    existing = {"/data/ep.mp4"}

    def resolver(path: str) -> bool:
        return path in existing

    accepted = validate_paired_episode(
        _paired_episode("ep-1", video_path="/data/ep.mp4"), video_exists=resolver
    )
    assert accepted["action_source"] == "recorded"
    assert accepted["episode_id"] == "ep-1"

    for derivation in ("estimated", "distilled", "absent"):
        with pytest.raises(PairedCorpusError, match="lacks recorded action signal"):
            validate_paired_episode(
                _paired_episode("ep-1", derivation=derivation, video_path="/data/ep.mp4"),
                video_exists=resolver,
            )

    with pytest.raises(PairedCorpusError, match="signal_derivations"):
        validate_paired_episode(
            {
                **_paired_episode("ep-1", video_path="/data/ep.mp4"),
                "signal_derivations": {},
            },
            video_exists=resolver,
        )
    with pytest.raises(PairedCorpusError, match="missing video references"):
        validate_paired_episode(
            {**_paired_episode("ep-1", video_path="/data/ep.mp4"), "video_refs": []},
            video_exists=resolver,
        )
    with pytest.raises(PairedCorpusError, match="does not resolve"):
        validate_paired_episode(
            _paired_episode("ep-1", video_path="/data/missing.mp4"),
            video_exists=resolver,
        )
    with pytest.raises(PairedCorpusError, match="video_exists resolver"):
        validate_paired_episode(
            _paired_episode("ep-1", video_path="/data/ep.mp4"), video_exists=None
        )

    def failing_resolver(_path: str) -> bool:
        raise OSError("storage unavailable")

    with pytest.raises(PairedCorpusError, match="resolver failed"):
        validate_paired_episode(
            _paired_episode("ep-1", video_path="/data/ep.mp4"),
            video_exists=failing_resolver,
        )


def test_paired_corpus_rejects_episode_without_video_or_recorded_signal(
    tmp_path: Path,
) -> None:
    store = GoldenCorpusStore(tmp_path)
    def resolver(path: str) -> bool:
        return path == "/data/ep-1.mp4"
    with pytest.raises(PairedCorpusError, match="resolver"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=[_paired_episode("ep-1")],
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            split=_paired_split("ep-1"),
            split_version="split-v1",
            video_exists=None,
        )
    with pytest.raises(PairedCorpusError, match="lacks recorded action signal"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=[_paired_episode("ep-1", derivation="estimated")],
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            split=_paired_split("ep-1"),
            split_version="split-v1",
            video_exists=resolver,
        )
    with pytest.raises(PairedCorpusError, match="does not resolve"):
        store.create_version(
            "paired",
            "v1",
            purpose="paired_training",
            episodes=[_paired_episode("ep-1", video_path="/data/other.mp4")],
            annotators=["annotator-a"],
            annotated_at="2026-12-18T10:00:00Z",
            source="recorded_pairs",
            split=_paired_split("ep-1"),
            split_version="split-v1",
            video_exists=resolver,
        )
    assert store.list_versions() == []
