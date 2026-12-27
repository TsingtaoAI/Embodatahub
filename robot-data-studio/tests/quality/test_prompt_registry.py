from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from robot_data_studio.labeling.prompt_registry import (
    PromptTemplateNotFound,
    PromptTemplateRegistry,
    PromptTemplateError,
    PromptVersionConflict,
)


def test_prompt_template_registry_hashes_immutable_versions_and_tracks_lifecycle(
    tmp_path: Path,
) -> None:
    registry = PromptTemplateRegistry(tmp_path)
    content = "Describe the robot action as a sequence of stages."
    registered = registry.register(
        template_id="label-timeline-vlm",
        version="1.0.0",
        content=content,
        created_by="alice",
        created_at="2026-01-01T00:00:00Z",
    )

    assert registered["content_hash"] == hashlib.sha256(content.encode()).hexdigest()
    assert registered["status"] == "registered"
    with pytest.raises(PromptTemplateNotFound, match="no active version"):
        registry.resolve_active("label-timeline-vlm")
    with pytest.raises(PromptVersionConflict, match="immutable"):
        registry.register(
            template_id="label-timeline-vlm",
            version="1.0.0",
            content="Changed content",
            created_by="alice",
            created_at="2026-01-01T00:00:01Z",
        )

    active = registry.set_active(
        "label-timeline-vlm",
        "1.0.0",
        active=True,
        actor="alice",
        at="2026-01-01T00:00:02Z",
    )
    assert active["status"] == "active"
    assert registry.resolve_active("label-timeline-vlm")["content"] == content
    assert registry.list()["audits"][-1]["action"] == "activate_prompt_template"

    inactive = registry.set_active(
        "label-timeline-vlm",
        "1.0.0",
        active=False,
        actor="alice",
        at="2026-01-01T00:00:03Z",
    )
    assert inactive["status"] == "inactive"
    with pytest.raises(PromptTemplateNotFound, match="no active version"):
        registry.resolve_active("label-timeline-vlm")


def test_prompt_template_registry_rejects_invalid_identity_and_version(tmp_path: Path) -> None:
    registry = PromptTemplateRegistry(tmp_path)
    with pytest.raises(PromptTemplateError, match="template_id"):
        registry.register(
            template_id="Label Timeline",
            version="1.0.0",
            content="content",
            created_by="alice",
            created_at="2026-01-01T00:00:00Z",
        )
    with pytest.raises(PromptTemplateError, match="semantic version"):
        registry.register(
            template_id="label-timeline-vlm",
            version="latest",
            content="content",
            created_by="alice",
            created_at="2026-01-01T00:00:00Z",
        )
