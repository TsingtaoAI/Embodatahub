from __future__ import annotations

import re
from pathlib import Path

DOCS = (
    Path(__file__).resolve().parents[2] / "docs" / "MODEL_GOVERNANCE.md"
)
ROOT = Path(__file__).resolve().parents[2]


def test_documented_model_governance_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 4
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(
                block,
                f"MODEL_GOVERNANCE.md block {index + 1}",
                "exec",
            ),
            namespace,
        )
    assert "vlm-a@retired" in namespace["unavailable_version"]
    assert namespace["cross_batch_rejected"] is True
    assert namespace["missing_config_rejected"] is True


def test_model_governance_docs_cover_all_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "not_applicable",
        "unavailable",
        "blocked",
        "same batch",
        "different episode sets",
        "package-v2",
        "before_binding",
        "after_binding",
        "deprecate",
        "audit",
        "thresholds",
        "rollback",
        "50-episode golden corpus is not yet available",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/MODEL_GOVERNANCE.md" in readme.read_text(encoding="utf-8")
