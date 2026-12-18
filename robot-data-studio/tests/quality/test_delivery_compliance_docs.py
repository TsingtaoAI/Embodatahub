from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "DELIVERY_COMPLIANCE.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_delivery_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 4
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"DELIVERY_COMPLIANCE.md block {index + 1}", "exec"),
            namespace,
        )
    assert namespace["legacy"]["source"] == "unclassified"
    assert namespace["dashboard"].total == 2
    assert namespace["card"]["tasks"] == "unrecorded"
    assert namespace["self_check"].conflicts == ("fidelity",)
    assert namespace["denied"].allowed is False
    assert namespace["missing_member_blocked"] is True
    assert namespace["empty"]["provenance_coverage"]["value"] is None


def test_delivery_docs_cover_all_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "unclassified",
        "unrecorded",
        "rolling back",
        "echoed",
        "MotionCore",
        "conflicts",
        "not a conformity statement",
        "synthetic_only",
        "outside grade",
        "pricing",
        "provenance_manifest",
        "unavailable",
        "never zero",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/DELIVERY_COMPLIANCE.md" in readme.read_text(encoding="utf-8")
