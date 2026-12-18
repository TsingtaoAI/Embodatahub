from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "MULTIMODAL_EVIDENCE.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_multimodal_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 3
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"MULTIMODAL_EVIDENCE.md block {index + 1}", "exec"),
            namespace,
        )
    assert namespace["unit_rejected"] is True
    assert namespace["aligned"].status == "success"
    assert namespace["adapter_missing"] is True
    assert namespace["config_missing"] is True
    assert namespace["decision"].decision == "contact"
    assert namespace["export_blocked"] is True


def test_multimodal_docs_cover_all_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "calibration reference",
        "Missing unit",
        "no mapping is guessed",
        "unavailable",
        "indeterminate",
        "Match-quality",
        "time tolerance",
        "success",
        "indeterminate",
        "not_recorded",
        "unresolved",
        "blocks export",
        "legacy v1 documents remain valid",
        "no production claim",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/MULTIMODAL_EVIDENCE.md" in readme.read_text(encoding="utf-8")
