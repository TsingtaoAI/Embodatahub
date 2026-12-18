from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.formats import (
    ADAPTER_CONTRACT_VERSION,
    ConflictingAdapterRegistration,
    ContractNotFoundError,
    FormatRegistry,
    IncompleteAdapterContract,
    InvalidAdapterContract,
    parse_adapter_contract,
    read_adapter_contract,
)

from apps.api.main import create_app


def complete_contract_dict(format_id: str = "sample_demo") -> dict:
    return {
        "format_identity": {
            "format_id": format_id,
            "format_version": "1.0",
            "contract_version": ADAPTER_CONTRACT_VERSION,
        },
        "capabilities": {
            "can_import": True,
            "can_export": False,
            "supports_frames": True,
            "supports_video": False,
            "supports_subtasks": False,
        },
        "validation_rules": [
            {
                "rule_id": "manifest_readable",
                "description": "manifest sidecar exists and is readable JSON",
                "severity": "error",
            }
        ],
        "normalized_metadata": {
            "field_sources": {
                "path": "resolved dataset root",
                "format": "contract identity format_id",
                "version": "contract identity format_version",
                "robot_type": "manifest.robot_type",
                "total_episodes": "episode count",
                "total_frames": "sum of frame counts",
                "fps": "manifest.fps",
                "video_keys": "declared video features",
                "scalar_keys": "manifest.scalar_keys",
                "features": "manifest.features",
            }
        },
        "sidecar_requirements": [
            {
                "name": "manifest",
                "path": "sample.manifest.json",
                "required": True,
                "description": "sample manifest",
                "schema_version": "1",
            }
        ],
    }


def make_adapter_class(
    name: str,
    contract: dict | object,
    *,
    omit_methods: tuple[str, ...] = (),
):
    namespace = {
        "contract": contract,
        "format_id": "sample_demo",
        "probe": classmethod(lambda cls, root: False),
        "validate_input": classmethod(lambda cls, root: None),
        "metadata": lambda self: None,
        "list_episodes": lambda self, limit=None: [],
        "episode": lambda self, episode_index: None,
        "read_episode_frames": lambda self, episode_index: [],
    }
    for method in omit_methods:
        namespace.pop(method, None)
    return type(name, (), namespace)


def test_complete_declaration_is_accepted_and_capabilities_are_queryable() -> None:
    contract = parse_adapter_contract(complete_contract_dict())
    assert contract.identity.format_id == "sample_demo"
    assert contract.identity.format_version == "1.0"
    assert contract.identity.contract_version == ADAPTER_CONTRACT_VERSION
    assert contract.capabilities.supports_frames is True

    adapter_cls = make_adapter_class("SampleAdapter", complete_contract_dict())
    registry = FormatRegistry(adapters=[adapter_cls])
    registered = registry.adapter_contract("sample_demo")
    assert registered == contract
    assert registry.capabilities("sample_demo").can_export is False
    formats = {item.id: item for item in registry.list_formats()}
    info = formats["sample_demo"]
    assert info.format_version == "1.0"
    assert info.contract_version == ADAPTER_CONTRACT_VERSION
    assert info.capabilities == {
        "can_import": True,
        "can_export": False,
        "supports_frames": True,
        "supports_video": False,
        "supports_subtasks": False,
    }
    assert info.validation_rules == ["manifest_readable"]
    assert info.sidecar_requirements == ["manifest"]


def test_incomplete_top_level_declarations_are_rejected_with_missing_list() -> None:
    for missing_key in (
        "format_identity",
        "capabilities",
        "validation_rules",
        "normalized_metadata",
        "sidecar_requirements",
    ):
        raw = complete_contract_dict()
        raw.pop(missing_key)
        with pytest.raises(IncompleteAdapterContract) as exc_info:
            parse_adapter_contract(raw)
        assert missing_key in exc_info.value.missing
        assert missing_key in str(exc_info.value)

    adapter_cls = make_adapter_class(
        "IncompleteAdapter",
        complete_contract_dict(),
        omit_methods=("read_episode_frames",),
    )
    with pytest.raises(IncompleteAdapterContract) as exc_info:
        read_adapter_contract(adapter_cls)
    assert "adapter.read_episode_frames" in exc_info.value.missing


def test_missing_adapter_contract_declaration_is_rejected() -> None:
    class NoContractAdapter:
        format_id = "no_contract"

        @classmethod
        def probe(cls, root):
            return False

    with pytest.raises(IncompleteAdapterContract) as exc_info:
        read_adapter_contract(NoContractAdapter)
    assert "format_identity" in exc_info.value.missing
    assert "validation_rules" in exc_info.value.missing
    assert "normalized_metadata" in exc_info.value.missing


def test_incomplete_nested_declarations_list_every_missing_item() -> None:
    raw = complete_contract_dict()
    raw["format_identity"].pop("format_version")
    raw["capabilities"].pop("supports_frames")
    raw["normalized_metadata"]["field_sources"].pop("fps")
    raw["sidecar_requirements"][0].pop("path")
    with pytest.raises(IncompleteAdapterContract) as exc_info:
        parse_adapter_contract(raw)
    missing = set(exc_info.value.missing)
    assert "format_identity.format_version" in missing
    assert "capabilities.supports_frames" in missing
    assert "normalized_metadata.field_sources.fps" in missing
    assert "sidecar_requirements[0].path" in missing

    empty_rules = complete_contract_dict()
    empty_rules["validation_rules"] = []
    with pytest.raises(IncompleteAdapterContract) as exc_info:
        parse_adapter_contract(empty_rules)
    assert "validation_rules" in exc_info.value.missing

    missing_metadata = complete_contract_dict()
    missing_metadata.pop("normalized_metadata")
    with pytest.raises(IncompleteAdapterContract) as exc_info:
        parse_adapter_contract(missing_metadata)
    assert "normalized_metadata" in exc_info.value.missing


def test_registering_incomplete_adapter_is_rejected() -> None:
    raw = complete_contract_dict()
    raw.pop("validation_rules")
    adapter_cls = make_adapter_class("MissingRulesAdapter", raw)
    registry = FormatRegistry()
    with pytest.raises(IncompleteAdapterContract) as exc_info:
        registry.register_adapter(adapter_cls)
    assert "validation_rules" in exc_info.value.missing
    with pytest.raises(ContractNotFoundError):
        registry.adapter_contract("sample_demo")


def test_invalid_declaration_values_are_rejected() -> None:
    bad_version = complete_contract_dict()
    bad_version["format_identity"]["contract_version"] = "9.9"
    with pytest.raises(InvalidAdapterContract, match="contract_version"):
        parse_adapter_contract(bad_version)

    bad_format_id = complete_contract_dict("Bad-Format")
    with pytest.raises(InvalidAdapterContract, match="format_id"):
        parse_adapter_contract(bad_format_id)

    duplicate_rules = complete_contract_dict()
    duplicate_rules["validation_rules"].append(
        deepcopy(duplicate_rules["validation_rules"][0])
    )
    with pytest.raises(InvalidAdapterContract, match="duplicate validation rule_id"):
        parse_adapter_contract(duplicate_rules)

    escaped_sidecar = complete_contract_dict()
    escaped_sidecar["sidecar_requirements"][0]["path"] = "../outside.json"
    with pytest.raises(InvalidAdapterContract, match="sidecar path"):
        parse_adapter_contract(escaped_sidecar)


def test_conflicting_registration_is_rejected_and_reports_conflicting_items() -> None:
    first_contract = complete_contract_dict()
    conflicting_contract = complete_contract_dict()
    conflicting_contract["capabilities"]["can_export"] = True
    conflicting_contract["validation_rules"][0]["description"] = "different rule"

    first_cls = make_adapter_class("FirstAdapter", first_contract)
    second_cls = make_adapter_class("SecondAdapter", conflicting_contract)
    registry = FormatRegistry()
    registry.register_adapter(first_cls)

    with pytest.raises(ConflictingAdapterRegistration) as exc_info:
        registry.register_adapter(second_cls)
    conflicts = set(exc_info.value.conflicts)
    assert "capabilities.can_export" in conflicts
    assert "validation_rules" in conflicts
    assert "capabilities.can_export" in str(exc_info.value)
    assert registry.capabilities("sample_demo").can_export is False


def test_conflict_with_builtin_format_id_is_rejected() -> None:
    contract = complete_contract_dict("act_hdf5")
    adapter_cls = make_adapter_class("ShadowAdapter", contract)
    registry = FormatRegistry()
    with pytest.raises(ConflictingAdapterRegistration, match="built-in"):
        registry.register_adapter(adapter_cls)


def test_demo_adapters_expose_contracts_and_api_lists_capabilities(tmp_path: Path) -> None:
    registry = FormatRegistry.default()
    formats = {item.id: item for item in registry.list_formats()}
    for format_id in ("robodojo_demo", "droid_demo"):
        contract = registry.adapter_contract(format_id)
        capabilities = registry.capabilities(format_id)
        assert capabilities == contract.capabilities
        assert contract.validation_rules
        assert contract.normalized_metadata.field_sources
        assert contract.sidecar_requirements
        assert formats[format_id].format_version == contract.identity.format_version
        assert formats[format_id].capabilities == contract.capabilities.as_dict()

    client = TestClient(create_app(artifact_root=tmp_path))
    response = client.get("/api/formats")
    assert response.status_code == 200
    listed = {item["id"]: item for item in response.json()}
    robodojo = listed["robodojo_demo"]
    assert robodojo["format_version"] == "1.0"
    assert robodojo["contract_version"] == ADAPTER_CONTRACT_VERSION
    assert robodojo["capabilities"]["supports_frames"] is True
    assert robodojo["validation_rules"]
    assert robodojo["sidecar_requirements"] == ["robodojo_manifest"]


def test_demo_fixtures_open_as_existing_projects(tmp_path: Path) -> None:
    from robot_data_studio.projects.service import ProjectService

    fixtures = Path(__file__).resolve().parent / "fixtures"
    service = ProjectService(tmp_path / "artifacts")
    for format_id, fixture_name in (
        ("robodojo_demo", "robodojo_demo"),
        ("droid_demo", "droid_demo"),
    ):
        project = service.create(str(fixtures / fixture_name))
        assert project.dataset.format == format_id
        assert project.dataset.version == "1.0"
        assert project.dataset.total_episodes == 2
        assert project.dataset.total_frames == 7
