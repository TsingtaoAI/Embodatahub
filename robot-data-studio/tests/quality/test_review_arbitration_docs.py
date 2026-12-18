from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "REVIEW_ARBITRATION.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_arbitration_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 4
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"REVIEW_ARBITRATION.md block {index + 1}", "exec"),
            namespace,
        )
    assert namespace["recorded"].status == "recorded"
    assert namespace["failed"].status == "failed"
    assert namespace["report"].agreement == 0.5
    assert namespace["small"].agreement is None


def test_arbitration_docs_cover_all_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "arbitrating",
        "unrecorded",
        "recorded",
        "both reviews",
        "basis-event snapshots",
        "network down",
        "keeps the local arbitration",
        "pending",
        "in_review",
        "completed",
        "unavailable",
        "insufficient",
        "auto-approve",
        "do not rewrite audit events",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/REVIEW_ARBITRATION.md" in readme.read_text(encoding="utf-8")
