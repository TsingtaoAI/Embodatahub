from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "GOLDEN_CORPUS_AND_DENSE_ANNOTATION.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_golden_and_dense_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 3
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"GOLDEN_CORPUS_AND_DENSE_ANNOTATION.md block {index + 1}", "exec"),
            namespace,
        )

    frozen_summary = namespace["frozen_summary"]
    assert frozen_summary == {
        "corpus_id": "quality-golden",
        "version": "v1",
        "frozen": True,
        "digest_length": 64,
        "edit_rejected": True,
    }
    assert namespace["legacy_fields"] == {
        "object_states": {"status": "not_recorded", "items": []},
        "target_frames": {"status": "not_recorded", "items": []},
        "multimodal_evidence": {"status": "not_recorded", "items": []},
    }
    assert str(namespace["legacy_identity"]).startswith(
        "artifacts/label-timeline/label-"
    )
    assert namespace["result"].valid is True


def test_corpus_and_dense_documentation_covers_compatibility_and_evidence() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "quality_labels",
        "paired_training",
        "train",
        "holdout",
        "signal_derivations",
        "video_exists",
        "recorded",
        "estimated",
        "distilled",
        "unresolved",
        "minimum_sample_size",
        "unavailable",
        "unverified",
        "fixture_validation",
        "functional_only",
        "production_accuracy_claim",
        "50-episode golden corpus is not yet available",
        "not_recorded",
        "object_states",
        "target_frames",
        "multimodal_evidence",
        "grasp_target",
        "placement_location",
        "operated_object",
        "first_target",
        "final_result",
        "signal_segment",
        "WindowProcessingLedger",
        "aggregate_subgoal_quality",
        "evaluated=false",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/GOLDEN_CORPUS_AND_DENSE_ANNOTATION.md" in readme.read_text(
            encoding="utf-8"
        )
