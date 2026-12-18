from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "BATCH_ORCHESTRATION.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_batch_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 3
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"BATCH_ORCHESTRATION.md block {index + 1}", "exec"),
            namespace,
        )
    assert namespace["queued"].status == "queued"
    assert namespace["resume_estimate"].status == "ready"
    assert namespace["again"].state.cost_total() == 3.5
    assert namespace["disallowed_rejected"] is True


def test_batch_docs_cover_all_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "queued",
        "running",
        "paused",
        "waiting_gpu",
        "cancelled",
        "completed",
        "concurrency limit",
        "before** any model call",
        "unfinished episodes",
        "actor, time and accepted estimate",
        "immutable processing record",
        "retry",
        "in-flight call",
        "allowed set",
        "rejected set",
        "memory",
        "training launcher",
        "no production acceptance result",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/BATCH_ORCHESTRATION.md" in readme.read_text(encoding="utf-8")
