"""Immutable, project-scoped prompt template versions."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9._-]*$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


class PromptTemplateError(ValueError):
    """A prompt template registration or lifecycle operation is invalid."""


class PromptVersionConflict(PromptTemplateError):
    """An immutable prompt identity and version was registered with other content."""


class PromptTemplateNotFound(KeyError):
    """A prompt version is unknown or not active for execution."""


class PromptTemplateRegistry:
    """Persist immutable prompt revisions beneath one project artifact directory."""

    def __init__(self, project_artifact_dir: str | Path) -> None:
        self.path = Path(project_artifact_dir) / "prompt-templates" / "registry.json"

    def list(self) -> dict[str, Any]:
        document = self._read()
        return {
            "templates": [
                {
                    "template_id": template_id,
                    "versions": {
                        version: dict(revision)
                        for version, revision in sorted(entry["versions"].items())
                    },
                }
                for template_id, entry in sorted(document["templates"].items())
            ],
            "audits": document["audits"],
        }

    def register(
        self,
        *,
        template_id: str,
        version: str,
        content: str,
        created_by: str,
        created_at: str,
    ) -> dict[str, Any]:
        template_id = self._validate_identifier(template_id)
        version = self._validate_version(version)
        if not isinstance(content, str) or not content.strip():
            raise PromptTemplateError("content must be a non-empty string")
        if not isinstance(created_by, str) or not created_by.strip():
            raise PromptTemplateError("created_by must be a non-empty string")
        if not isinstance(created_at, str) or not created_at.strip():
            raise PromptTemplateError("created_at must be a non-empty string")
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        document = self._read()
        versions = document["templates"].setdefault(template_id, {"versions": {}})["versions"]
        existing = versions.get(version)
        if existing is not None:
            if existing["content_hash"] != content_hash or existing["content"] != content:
                raise PromptVersionConflict(
                    f"prompt template {template_id}@{version} is immutable"
                )
            return {"template_id": template_id, "version": version, **existing}
        revision = {
            "content": content,
            "content_hash": content_hash,
            "status": "registered",
            "created_by": created_by.strip(),
            "created_at": created_at.strip(),
        }
        versions[version] = revision
        document["audits"].append(
            {
                "action": "register_prompt_template",
                "template_id": template_id,
                "version": version,
                "content_hash": content_hash,
                "actor": created_by.strip(),
                "at": created_at.strip(),
            }
        )
        self._write(document)
        return {"template_id": template_id, "version": version, **revision}

    def get(self, template_id: str, version: str) -> dict[str, Any]:
        document = self._read()
        try:
            revision = document["templates"][template_id]["versions"][version]
        except KeyError as error:
            raise PromptTemplateNotFound(
                f"prompt template {template_id}@{version} was not found"
            ) from error
        return {"template_id": template_id, "version": version, **revision}

    def set_active(
        self,
        template_id: str,
        version: str,
        *,
        active: bool,
        actor: str,
        at: str,
    ) -> dict[str, Any]:
        document = self._read()
        try:
            versions = document["templates"][template_id]["versions"]
            revision = versions[version]
        except KeyError as error:
            raise PromptTemplateNotFound(
                f"prompt template {template_id}@{version} was not found"
            ) from error
        if active:
            for current in versions.values():
                if current["status"] == "active":
                    current["status"] = "inactive"
            revision["status"] = "active"
        elif revision["status"] == "active":
            revision["status"] = "inactive"
        document["audits"].append(
            {
                "action": "activate_prompt_template" if active else "deactivate_prompt_template",
                "template_id": template_id,
                "version": version,
                "content_hash": revision["content_hash"],
                "actor": actor,
                "at": at,
            }
        )
        self._write(document)
        return {"template_id": template_id, "version": version, **revision}

    def resolve_active(self, template_id: str) -> dict[str, Any]:
        document = self._read()
        versions = document["templates"].get(template_id, {}).get("versions", {})
        for version, revision in versions.items():
            if revision["status"] == "active":
                return {"template_id": template_id, "version": version, **revision}
        raise PromptTemplateNotFound(f"prompt template {template_id} has no active version")

    @staticmethod
    def _validate_identifier(value: str) -> str:
        if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
            raise PromptTemplateError("template_id must be a lowercase identifier")
        return value

    @staticmethod
    def _validate_version(value: str) -> str:
        if not isinstance(value, str) or not _SEMVER.fullmatch(value):
            raise PromptTemplateError("version must be a semantic version")
        return value

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"templates": {}, "audits": []}
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise PromptTemplateError(f"prompt registry could not be read: {error}") from error
        if not isinstance(document, dict) or not isinstance(document.get("templates"), dict):
            raise PromptTemplateError("prompt registry document is invalid")
        audits = document.get("audits", [])
        if not isinstance(audits, list):
            raise PromptTemplateError("prompt registry audit list is invalid")
        document["audits"] = audits
        return document

    def _write(self, document: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
