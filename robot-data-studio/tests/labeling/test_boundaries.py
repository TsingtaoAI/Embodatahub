from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAIN = ROOT / "apps" / "api" / "main.py"
LABELING = ROOT / "packages" / "robot_data_studio" / "labeling"
BOUNDARY_SERVICE = (
    ROOT / "packages" / "robot_data_studio" / "projects" / "labeling_service.py"
)


def _function_body(source: str, name: str) -> str:
    match = re.search(
        rf"    def {name}\(.*?\n(?=    def |    @|\Z)",
        source,
        flags=re.DOTALL,
    )
    assert match, f"endpoint function {name} not found"
    return match.group(0)


def test_api_endpoint_handlers_only_delegate() -> None:
    source = MAIN.read_text(encoding="utf-8")
    for name, call in (
        ("produce_label_timeline", "labeling.produce("),
        ("read_label_timeline", "labeling.read("),
        ("replay_label_timeline", "labeling.replay("),
        ("legacy_subtasks", "labeling.legacy_view("),
    ):
        body = _function_body(source, name)
        assert call in body, f"{name} does not delegate to the boundary service"
        for forbidden in (
            "derive_stage_anchors(",
            "validate_document(",
            "TimelinePackageStore(",
            "ProducerRegistry(",
        ):
            assert forbidden not in body, f"{name} contains inline labeling logic"


def test_labeling_domain_is_stdlib_only() -> None:
    forbidden = re.compile(
        r"^(?:from (?:fastapi|pydantic|pyarrow|requests|httpx|robot_data_studio\.projects|"
        r"robot_data_studio\.audit)|import (?:fastapi|pydantic|pyarrow|requests|httpx))",
        flags=re.MULTILINE,
    )
    files = sorted(LABELING.glob("*.py"))
    assert len(files) >= 7
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert not forbidden.search(source), f"{path.name} imports outside the stdlib domain"


def test_boundary_service_supplies_external_context() -> None:
    source = BOUNDARY_SERVICE.read_text(encoding="utf-8")
    assert "known_event_ids=self._known_event_ids(project_id)" in source
    assert "artifact_exists=self._artifact_exists" in source
    assert "frame_count=len(frames)" in source
    assert "from robot_data_studio.audit import events" in source


def test_labeling_does_not_change_audit_taxonomy_or_provenance_contracts() -> None:
    repo_root = ROOT.parent
    inside = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0:
        pytest.skip("git worktree is unavailable")

    protected = (
        "robot-data-studio/packages/robot_data_studio/audit/",
        "contracts/audit-provenance/v1/",
    )
    diff = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "HEAD", "--", *protected],
        capture_output=True,
        text=True,
        check=True,
    )
    removed = [
        line
        for line in diff.stdout.splitlines()
        if line.startswith("-")
        and not line.startswith("---")
        and not line.startswith("-from ")
        and not line.startswith("-import ")
    ]
    assert removed == [], (
        "audit taxonomy and v1 provenance contract are additive-only: "
        f"existing definitions must not be removed or rewritten: {removed[:5]}"
    )


def test_timeline_summary_is_appended_without_rewriting_legacy_subtasks() -> None:
    source = (
        ROOT / "packages" / "robot_data_studio" / "projects" / "nestjs_client.py"
    ).read_text(encoding="utf-8")
    assert "subtask.model_dump(mode=\"json\") for subtask in (ep.subtasks or [])" in source
    assert "[timeline_summaries[ep.episode_index]]" in source
    assert "ep.subtasks =" not in source
