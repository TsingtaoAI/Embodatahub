from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "FIDELITY_GOVERNANCE.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_fidelity_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 3
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"FIDELITY_GOVERNANCE.md block {index + 1}", "exec"),
            namespace,
        )
    assert namespace["fidelity"].status == "recorded"
    assert namespace["estimated"][0].reference_only is True
    assert namespace["run"].holdout_episode_ids == ("ep-3",)
    assert namespace["without_calibration"].status == "unavailable"


def test_fidelity_docs_cover_all_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "recorded",
        "unavailable",
        "reference_only",
        "holdout error",
        "OOD evidence",
        "seed",
        "teacher data",
        "calibration",
        "dependency versions",
        "frozen paired corpus",
        "holdout",
        "position_error",
        "contact_f1",
        "task_buckets",
        "ood_summary",
        "versioned",
        "blocked",
        "hardcoded default threshold",
        "no production fidelity or accuracy claim",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/FIDELITY_GOVERNANCE.md" in readme.read_text(encoding="utf-8")
