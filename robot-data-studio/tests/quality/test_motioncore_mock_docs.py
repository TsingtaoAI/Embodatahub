from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "MOTIONCORE_MOCK_INTEGRATION.md"
ROOT = Path(__file__).resolve().parents[2]


def test_documented_motioncore_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 6
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(  # noqa: S102
            compile(block, f"MOTIONCORE_MOCK_INTEGRATION.md block {index + 1}", "exec"),
            namespace,
        )
    assert namespace["unbound_rejected"] is True
    assert namespace["late"].as_dict()["disposition"] == "discarded_after_cancel"
    assert namespace["restored"].status == "accepted"
    assert namespace["disallowed_gpu_rejected"] is True
    assert namespace["runtime"].reason == "protocol_unconfirmed"
    assert namespace["not_configured"].reason == "not_configured"
    assert namespace["protocol_pending"].mode == "production"


def test_motioncore_docs_cover_boundaries() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for required in (
        "mock_non_production",
        "never counted as production",
        "episode list",
        "operator version",
        "model version",
        "unavailable stage",
        "discarded_after_cancel",
        "mc.action",
        "provenance_hash",
        "ood_summary",
        "teacher data",
        "calibration",
        "allowed_cards",
        "rejected_cards",
        "end-to-end MotionCore claim",
        "Idempotency-Key",
        "artifact_hash_mismatch",
        "protocol_unconfirmed",
    ):
        assert required in text, required
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/MOTIONCORE_MOCK_INTEGRATION.md" in readme.read_text(encoding="utf-8")
