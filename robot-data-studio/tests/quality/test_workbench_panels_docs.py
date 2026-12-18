from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "WORKBENCH_PANELS.md"
COMPONENT = (
    ROOT
    / "apps"
    / "web-vue"
    / "src"
    / "components"
    / "quality"
    / "GovernancePanels.vue"
)
COMPOSABLE = (
    ROOT
    / "apps"
    / "web-vue"
    / "src"
    / "composables"
    / "useGovernancePanels.ts"
)


def test_workbench_docs_match_visible_labels_and_states() -> None:
    text = DOCS.read_text(encoding="utf-8")
    component = COMPONENT.read_text(encoding="utf-8")
    composable = COMPOSABLE.read_text(encoding="utf-8")
    for label in (
        "Golden & fidelity",
        "Model lifecycle",
        "Batch & GPU",
        "Review & sampling",
        "Delivery",
        "Multimodal evidence",
    ):
        assert label in text
        assert label in component
    for state in (
        "not_recorded",
        "unavailable",
        "blocked",
        "pending",
        "indeterminate",
    ):
        assert state in text
        assert state in composable
    for action in (
        "resume",
        "cancel",
        "publish",
        "rollback",
        "authorization_change",
        "package_assembly",
    ):
        assert action in text
        assert action in composable
    for antd_component in ("Card", "Table", "Tag", "Alert", "Empty", "Popconfirm", "Segmented"):
        assert antd_component in text
        assert antd_component in component
    for readme in (ROOT / "README.md", ROOT / "README.zh-CN.md"):
        assert "docs/WORKBENCH_PANELS.md" in readme.read_text(encoding="utf-8")
