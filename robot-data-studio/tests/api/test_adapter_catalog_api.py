from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def test_adapter_catalog_requires_login(tmp_path: Path, as_anonymous) -> None:
    client = _client(tmp_path)
    response = client.get("/api/adapters")
    assert response.status_code == 401, response.text


def test_adapter_catalog_lists_contracts_and_fixture_status(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    response = client.get("/api/adapters")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["count"] == len(body["adapters"])
    assert body["registered_formats"] == [
        entry["format_id"] for entry in body["adapters"]
    ]
    adapters = {entry["format_id"]: entry for entry in body["adapters"]}
    for format_id in ("robodojo_demo", "droid_demo", "robodojo_hdf5"):
        assert format_id in adapters
    demo = adapters["robodojo_demo"]
    assert demo["format_version"] == "1.0"
    assert demo["contract_version"] == "1.0"
    assert demo["capabilities"] == {
        "can_import": True,
        "can_export": False,
        "supports_frames": True,
        "supports_video": False,
        "supports_subtasks": True,
    }
    assert demo["can_import"] is True
    assert demo["can_export"] is False
    rule_ids = [rule["rule_id"] for rule in demo["validation_rules"]]
    assert "manifest_readable" in rule_ids
    assert demo["normalized_metadata"]["field_sources"]["fps"] == "manifest.fps"
    assert demo["metadata_output"]["total_episodes"]
    sidecar = demo["sidecar_requirements"][0]
    assert sidecar["name"] == "robodojo_manifest"
    assert sidecar["path"] == "robodojo.manifest.json"
    assert sidecar["required"] is True
    fixture = demo["fixture"]
    assert fixture["fixture_id"] == "robodojo_demo"
    assert fixture["status"] == "available"
    assert fixture["available"] is True
    assert fixture["production_claim"] is False
    assert fixture["path"].endswith("robodojo_demo")

    builtin = adapters["lerobot_v3"]
    assert builtin["can_import"] is True
    assert builtin["fixture"]["status"] == "unavailable"
    assert builtin["fixture"]["available"] is False


def test_single_adapter_and_unknown_format(tmp_path: Path) -> None:
    client = _client(tmp_path)

    single = client.get("/api/adapters", params={"format_id": "droid_demo"})
    assert single.status_code == 200, single.text
    body = single.json()
    assert body["status"] == "recorded"
    assert body["format_id"] == "droid_demo"
    assert body["adapter"]["format_id"] == "droid_demo"
    assert body["adapter"]["fixture"]["available"] is True
    assert "robodojo_demo" in body["registered_formats"]

    unknown = client.get("/api/adapters", params={"format_id": "unknown_fmt"})
    assert unknown.status_code == 404, unknown.text
    unknown_body = unknown.json()
    assert unknown_body["format_id"] == "unknown_fmt"
    assert "robodojo_demo" in unknown_body["registered_formats"]
    assert "unknown_fmt" not in unknown_body["registered_formats"]
    assert unknown_body["missing"] == ["unknown_fmt"]


def test_unavailable_and_corrupt_fixture_are_explicit(
    tmp_path: Path, monkeypatch
) -> None:
    fixtures = tmp_path / "fixtures"
    (fixtures / "robodojo_demo").mkdir(parents=True)
    (fixtures / "robodojo_demo" / "robodojo.manifest.json").write_text(
        "{broken", encoding="utf-8"
    )
    monkeypatch.setenv("RDS_ADAPTER_FIXTURES_DIR", str(fixtures))
    client = _client(tmp_path)

    corrupt = client.get(
        "/api/adapters", params={"format_id": "robodojo_demo"}
    )
    assert corrupt.status_code == 200, corrupt.text
    corrupt_fixture = corrupt.json()["fixture"]
    assert corrupt_fixture["status"] == "unavailable"
    assert corrupt_fixture["available"] is False
    assert "unavailable or invalid" in corrupt_fixture["reason"]
    assert corrupt_fixture["production_claim"] is False

    missing = client.get("/api/adapters", params={"format_id": "droid_demo"})
    assert missing.status_code == 200, missing.text
    missing_fixture = missing.json()["fixture"]
    assert missing_fixture["status"] == "unavailable"
    assert missing_fixture["available"] is False
    assert "not found" in missing_fixture["reason"]

    catalog = client.get("/api/adapters")
    assert catalog.status_code == 200
    entries = {
        entry["format_id"]: entry for entry in catalog.json()["adapters"]
    }
    assert entries["robodojo_demo"]["fixture"]["status"] == "unavailable"
    assert entries["droid_demo"]["fixture"]["status"] == "unavailable"
