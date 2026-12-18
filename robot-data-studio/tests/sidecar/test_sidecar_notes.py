from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeSummary
from robot_data_studio.projects.models import Project
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.sidecar_notes import (
    MAX_SIDECAR_BYTES,
    MAX_SIDECAR_RECORDS,
    load_export_sidecar_notes,
    load_sidecar_notes,
)


def _write(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)
    return path


def _episode(index: int) -> EpisodeSummary:
    return EpisodeSummary(
        episode_index=index,
        length=10,
        duration_seconds=1.0,
        tasks=[],
        data_file="episode.parquet",
        video_files={},
        video_start_seconds={},
        video_end_seconds={},
    )


def test_discovers_multiple_suffixes_and_ignores_unrelated_files(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.json", '{"text": "dataset json"}')
    _write(root / "notes.md", "dataset markdown")
    _write(root / "README.md", "not a sidecar")
    _write(root / ".notes.json", '{"text": "hidden"}')
    _write(root / "notes" / "episode_000003.jsonl", '{"text": "episode note"}\n')
    _write(root / "notes" / "episode_3.pdf", "not a sidecar")
    _write(root / "notes" / ".episode_000000.json", '{"text": "hidden"}')

    dataset = load_sidecar_notes(root)
    episode = load_sidecar_notes(root, episode_index=3)

    assert [note.source_path for note in dataset.notes] == [
        "notes.json",
        "notes.md",
    ]
    assert [note.scope for note in dataset.notes] == ["dataset", "dataset"]
    assert [note.episode_index for note in dataset.notes] == [None, None]
    assert dataset.issues == ()
    assert [note.source_path for note in episode.notes] == [
        "notes/episode_000003.jsonl"
    ]
    assert episode.notes[0].scope == "episode"
    assert episode.notes[0].episode_index == 3
    assert episode.issues == ()


def test_rejects_symlinks_inside_and_outside_the_dataset(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    root.mkdir()
    outside = _write(tmp_path / "outside.json", '{"text": "outside"}')
    (root / "notes.md").symlink_to(outside)

    escaping = load_sidecar_notes(root)
    assert escaping.notes == ()
    assert len(escaping.issues) == 1
    assert escaping.issues[0].source_path == "notes.md"
    assert "symlink" in escaping.issues[0].reason

    target = _write(root / "other.csv", "text\ninside\n")
    (root / "notes").mkdir()
    (root / "notes" / "episode_000000.csv").symlink_to(target)

    inside = load_sidecar_notes(root, episode_index=0)
    assert inside.notes == ()
    assert len(inside.issues) == 1
    assert inside.issues[0].source_path == "notes/episode_000000.csv"
    assert "symlink" in inside.issues[0].reason


def test_rejects_traversal_candidate_before_opening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import robot_data_studio.sidecar_notes as module

    root = tmp_path / "dataset"
    root.mkdir()
    _write(tmp_path / "outside.json", '{"text": "outside"}')
    monkeypatch.setattr(
        module,
        "_candidates",
        lambda episode_index: (
            module._Candidate(Path("../outside.json"), "json", "dataset", None),
        ),
    )

    result = load_sidecar_notes(root)

    assert result.notes == ()
    assert len(result.issues) == 1
    assert result.issues[0].source_path == "../outside.json"
    assert "traversal" in result.issues[0].reason


def test_normalizes_all_supported_formats_and_sources(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    json_file = _write(
        root / "notes.json",
        '{"text": "json note", "frame": 10, "start_seconds": 1.5, '
        '"camera": "front", "operator": "alice"}',
    )
    jsonl_file = _write(
        root / "notes.jsonl",
        '{"text": "line one", "camera": "wrist"}\n'
        '\n'
        '{"frame": 4, "operator": "bob"}\n',
    )
    csv_file = _write(
        root / "notes.csv",
        "text,start_seconds,end_seconds,camera,operator\n"
        "csv note,2.0,3.0,front,carol\n",
    )
    tsv_file = _write(
        root / "notes.tsv",
        "start_seconds\toperator\n"
        "4.0\tdave\n",
    )
    md_file = _write(root / "notes.md", "# Reviewer note\n\nKeep prose as-is.\n")
    source_files = (json_file, jsonl_file, csv_file, tsv_file, md_file)
    original = {path: path.read_bytes() for path in source_files}

    result = load_sidecar_notes(root)

    assert result.issues == ()
    assert [note.format for note in result.notes] == [
        "json",
        "jsonl",
        "jsonl",
        "csv",
        "tsv",
        "md",
    ]
    assert [note.text for note in result.notes] == [
        "json note",
        "line one",
        "",
        "csv note",
        "",
        "# Reviewer note\n\nKeep prose as-is.\n",
    ]
    assert result.notes[0].frame == 10
    assert result.notes[0].start_seconds == 1.5
    assert result.notes[0].camera == "front"
    assert result.notes[0].extra_fields == {"operator": "alice"}
    assert result.notes[1].camera == "wrist"
    assert result.notes[1].source_path == "notes.jsonl"
    assert result.notes[1].source_sha256 == hashlib.sha256(
        jsonl_file.read_bytes()
    ).hexdigest()
    assert result.notes[2].frame == 4
    assert result.notes[2].extra_fields == {"operator": "bob"}
    assert result.notes[3].text == "csv note"
    assert result.notes[3].extra_fields == {
        "text": "csv note",
        "start_seconds": "2.0",
        "end_seconds": "3.0",
        "camera": "front",
        "operator": "carol",
    }
    assert result.notes[4].text == ""
    assert result.notes[4].start_seconds == "4.0"
    assert result.notes[4].extra_fields == {"start_seconds": "4.0", "operator": "dave"}
    assert result.notes[5].extra_fields == {}
    assert all(note.scope == "dataset" for note in result.notes)
    for path, content in original.items():
        assert path.read_bytes() == content


def test_json_array_and_compact_ordering_are_deterministic(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.json", '[{"text": "first"}, {"text": "second"}]')

    first = load_sidecar_notes(root)
    second = load_sidecar_notes(root)

    assert [note.text for note in first.notes] == ["first", "second"]
    assert first == second


def test_reports_malformed_jsonl_with_line_number_and_keeps_valid_sidecar(
    tmp_path: Path,
) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.jsonl", '{"text": "valid"}\nnot-json\n{"text": "after"}\n')
    _write(root / "notes.csv", "text\nfrom csv\n")

    result = load_sidecar_notes(root)

    assert [note.text for note in result.notes] == ["from csv"]
    assert len(result.issues) == 1
    assert result.issues[0].source_path == "notes.jsonl"
    assert result.issues[0].line == 2
    assert "invalid JSONL" in result.issues[0].reason


def test_reports_oversized_record_limited_and_invalid_utf8_sidecars(
    tmp_path: Path,
) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.json", b"a" * (MAX_SIDECAR_BYTES + 1))
    _write(
        root / "notes.jsonl",
        "\n".join("{}" for _ in range(MAX_SIDECAR_RECORDS + 1)),
    )
    _write(root / "notes.md", b"\xff\xfe")

    result = load_sidecar_notes(root)

    assert result.notes == ()
    reasons = {(issue.source_path, issue.reason) for issue in result.issues}
    assert any(
        path == "notes.json" and "byte limit" in reason for path, reason in reasons
    )
    assert any(
        path == "notes.jsonl" and "record limit" in reason
        for path, reason in reasons
    )
    assert any(
        path == "notes.md" and "UTF-8" in reason for path, reason in reasons
    )


def test_reports_non_finite_json_and_csv_row_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.json", '{"text": "x", "score": NaN}')
    _write(root / "notes.jsonl", '{"text": "x", "score": Infinity}\n')
    _write(root / "notes.csv", "text,camera\nok,front,extra\n")
    _write(root / "notes.tsv", "text\nvalid\n")

    result = load_sidecar_notes(root)

    assert [note.text for note in result.notes] == ["valid"]
    assert len(result.issues) == 3
    assert any("non-finite" in issue.reason for issue in result.issues)
    assert any("column count" in issue.reason for issue in result.issues)


def test_reports_malformed_csv_quotes_and_oversized_header_columns(
    tmp_path: Path,
) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.csv", 'text\n"unclosed\n')
    _write(root / "notes.tsv", f"{'a' * 200_000}\ttext\nvalue\tvalid\n")
    _write(root / "notes.md", "valid markdown\n")

    result = load_sidecar_notes(root)

    assert [note.text for note in result.notes] == ["valid markdown\n"]
    assert [issue.source_path for issue in result.issues] == [
        "notes.csv",
        "notes.tsv",
    ]
    assert all("invalid CSV" in issue.reason for issue in result.issues)
    assert result.issues[0].line == 2


def test_load_export_sidecar_notes_combines_dataset_then_episode(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    _write(root / "notes.md", "dataset")
    _write(root / "notes" / "episode_000002.csv", "text\nepisode\n")

    combined = load_export_sidecar_notes(root, episode_index=2)

    assert [note.text for note in combined.notes] == ["dataset", "episode"]
    assert [note.scope for note in combined.notes] == ["dataset", "episode"]


def _service_for_root(tmp_path: Path, dataset_root: Path) -> ProjectService:
    class Adapter:
        def __init__(self, root: Path) -> None:
            self.root = root

        def episode(self, episode_index: int) -> EpisodeSummary:
            if episode_index != 0:
                raise KeyError(episode_index)
            return _episode(episode_index)

    service = ProjectService(tmp_path / "artifacts")
    project = Project(
        id="p1",
        dataset=DatasetMetadata(
            path=str(dataset_root),
            format="test",
            version="1.0",
            robot_type="test",
            total_episodes=1,
            total_frames=10,
            fps=10.0,
            video_keys=[],
            scalar_keys=[],
            features={},
        ),
    )
    service._projects["p1"] = (project, Adapter(dataset_root))
    return service


def test_project_service_uses_reader_root_and_empty_state(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    dataset_root = tmp_path / "dataset"
    dataset_root.mkdir()
    _write(artifact_root / "projects" / "p1" / "notes.md", "artifact sidecar")
    service = _service_for_root(tmp_path, dataset_root)

    dataset_response = service.sidecar_notes("p1")
    assert dataset_response.notes == []
    assert dataset_response.issues == []

    episode_response = service.sidecar_notes("p1", episode_index=0)
    assert episode_response.notes == []
    assert episode_response.issues == []
    with pytest.raises(KeyError):
        service.sidecar_notes("p1", episode_index=1)


def test_project_service_returns_notes_issues_and_does_not_write(tmp_path: Path) -> None:
    dataset_root = tmp_path / "dataset"
    dataset_root.mkdir()
    _write(dataset_root / "notes.json", "{broken")
    _write(dataset_root / "notes" / "episode_000000.csv", "text\nhello\n")
    service = _service_for_root(tmp_path, dataset_root)
    artifact_root = service.artifact_root
    before_artifacts = sorted(
        path.relative_to(artifact_root) for path in artifact_root.rglob("*")
    )
    before_sources = {
        path: path.read_bytes()
        for path in dataset_root.rglob("*")
        if path.is_file()
    }

    dataset_response = service.sidecar_notes("p1")
    episode_response = service.sidecar_notes("p1", episode_index=0)

    assert dataset_response.notes == []
    assert len(dataset_response.issues) == 1
    assert dataset_response.issues[0].source_path == "notes.json"
    assert dataset_response.issues[0].line == 1
    assert "invalid JSON" in dataset_response.issues[0].reason
    assert [note.text for note in episode_response.notes] == ["hello"]
    assert episode_response.notes[0].source_path == "notes/episode_000000.csv"
    assert episode_response.issues == []
    assert sorted(
        path.relative_to(artifact_root) for path in artifact_root.rglob("*")
    ) == before_artifacts
    assert {
        path: path.read_bytes()
        for path in dataset_root.rglob("*")
        if path.is_file()
    } == before_sources
