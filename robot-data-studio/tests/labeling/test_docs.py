from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "LABEL_TIMELINE.md"


def test_documented_label_timeline_examples_execute() -> None:
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    assert len(blocks) == 5
    namespace: dict[str, object] = {"__name__": "__doc_example__"}
    for index, block in enumerate(blocks):
        exec(compile(block, f"LABEL_TIMELINE.md block {index + 1}", "exec"), namespace)  # noqa: S102
    assert str(namespace["result"].reference).startswith("artifacts/label-timeline/label-")


def test_documented_endpoints_match_the_tested_contract() -> None:
    text = DOCS.read_text(encoding="utf-8")
    for path in (
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline",
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline/export",
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline/replay",
        "/api/projects/{project_id}/episodes/{episode_index}/subtasks/legacy",
        "/api/projects/{project_id}/episodes/{episode_index}/evidence/artifact",
    ):
        assert path in text
    assert '"view": "legacy"' in text
    assert '"label_version": "<sha>"' in text
