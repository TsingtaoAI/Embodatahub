"""Verify documented field dictionary, v2 rejection and action-source examples."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.audit import provenance  # noqa: E402
from robot_data_studio.projects.models import ProvenanceView  # noqa: E402
from robot_data_studio.quality.field_dictionary import validate_field_dictionary  # noqa: E402

DOCS = REPO_ROOT / "robot-data-studio" / "docs"
FIXTURE = (
    REPO_ROOT
    / "contracts"
    / "field-dictionary"
    / "v1"
    / "fixtures"
    / "field_dictionary_valid_complete.json"
)


def _json_blocks(path: Path) -> list[dict[str, object]]:
    text = path.read_text(encoding="utf-8")
    return [
        json.loads(block)
        for block in re.findall(r"```json\n(.*?)```", text, flags=re.DOTALL)
    ]


def test_documented_field_dictionary_matches_shared_fixture() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    blocks = [
        block
        for block in _json_blocks(DOCS / "USER_GUIDE.md")
        if isinstance(block, dict) and "dictionary_id" in block and "fields" in block
    ]
    assert len(blocks) == 1
    assert blocks[0] == fixture
    dictionary = validate_field_dictionary(blocks[0])
    assert dictionary.dictionary_id == fixture["dictionary_id"]
    assert dictionary.version == fixture["version"]


def test_documented_v2_rejection_record_is_valid_and_states_contract_gap() -> None:
    blocks = [
        block
        for block in _json_blocks(DOCS / "USER_GUIDE.md")
        if isinstance(block, dict)
        and block.get("record_type") == provenance.PROFILE_REJECTION_RECORD_TYPE
    ]
    assert len(blocks) == 1
    typed = provenance.validate_provenance_profile_rejection(blocks[0])
    assert typed.profile == "v2"
    assert typed.declaration == {
        "schema_version": "2.0",
        "profile": "v2-appendix-c",
    }
    assert "v2 provenance profile is not registered" in typed.reason
    assert "rds-repo-owned-v2" in typed.reason


def test_documented_action_source_view_matches_public_contract() -> None:
    text = (DOCS / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "/api/projects/{project_id}/provenance" in text
    blocks = [
        block
        for block in _json_blocks(DOCS / "USER_GUIDE.md")
        if isinstance(block, dict) and "project_id" in block and "episodes" in block
    ]
    assert len(blocks) == 1
    view = ProvenanceView.model_validate(blocks[0])
    assert view.episodes
    for episode in view.episodes:
        assert episode.action_source == provenance.summarize_action_source(
            episode.signal_derivations,
            action_signals=episode.action_signals,
        )
