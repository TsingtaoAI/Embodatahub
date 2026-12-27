# LabelTimeline v1

`LabelTimeline v1` is the dense annotation contract for one episode. It is owned by
`openspec/specs/label-timeline/spec.md`; the language-neutral schema and fixtures live
in `contracts/label-timeline/v1/`.

## Module boundaries

- `robot_data_studio/labeling/` contains stdlib-only domain logic: models, validation,
  producer declarations, evidence resolution, deterministic generation and package
  storage. It never imports FastAPI, dataset readers, provenance gates or network clients.
- The service boundary supplies dataset event IDs, artifact existence and frame counts;
  validators never read external state themselves.
- API handlers only delegate produce/read/replay requests to the service.
- Legacy `subtasks` are exposed through a read-only view. They are never rewritten into
  a v1 timeline, and mistake types or recovery segments are never inferred from
  `is_mistake` alone.

## Package identity and artifact references

A canonical package is stored as
`artifacts/label-timeline/label-<sha256>.json`. The version is the SHA-256 of the
canonical bytes of the timeline, producer identity, producer versions and canonical
inputs. A deterministic-only package records `model`, `model_version` and
`prompt_version` as `null` and derives its version from the deterministic producer
kind and taxonomy version.

```python
import tempfile
from pathlib import Path

from robot_data_studio.labeling.evidence import collect_evidence_paths
from robot_data_studio.labeling.store import TimelinePackageError, TimelinePackageStore

root = Path(tempfile.mkdtemp())
timeline = {
    "view": "v1",
    "episode_id": "proj/ep-0",
    "label_version": "0" * 64,
    "artifact_ref": "artifacts/label-timeline/placeholder.json",
    "producer_identity": "deterministic-stage",
    "canonical_inputs": ["dataset://proj/ep-0/frames"],
    "stages": [
        {
            "name": "approach",
            "confidence": 0.9,
            "limitation": "constructed documentation fixture",
            "producer": {
                "name": "deterministic-stage",
                "kind": "deterministic",
                "inputs": ["observation.state"],
                "output": "stage",
                "confidence_semantics": "gripper and displacement anchors",
                "provenance": {
                    "source": "docs",
                    "model": None,
                    "model_version": None,
                    "prompt_version": None,
                    "taxonomy_version": "label-timeline-v1",
                },
            },
            "evidence": {
                "frame": 1,
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
                "artifact_ref": "artifacts/label-timeline/thumb.json",
                "resolved": True,
                "unresolved_references": [],
            },
            "start_frame": 0,
            "end_frame": 2,
            "start_seconds": 0.0,
            "end_seconds": 0.2,
        }
    ],
    "subgoals": [],
    "mistakes": [],
    "outcome": {
        "status": "indeterminate",
        "progress": 0.0,
        "confidence": None,
        "limitation": "no outcome evidence",
        "producer": {
            "name": "deterministic-stage",
            "kind": "deterministic",
            "inputs": ["subgoals"],
            "output": "outcome",
            "confidence_semantics": "derived from subgoal statuses",
            "provenance": {
                "source": "docs",
                "model": None,
                "model_version": None,
                "prompt_version": None,
                "taxonomy_version": "label-timeline-v1",
            },
        },
        "evidence": {
            "frame": None,
            "start_frame": None,
            "end_frame": None,
            "start_seconds": None,
            "end_seconds": None,
            "artifact_ref": None,
            "resolved": True,
            "unresolved_references": [],
        },
    },
    "execution_score": {"value": None, "producer_name": None, "limitation": "not produced"},
    "linked_event_ids": [],
    "instruction_verifications": [],
}

store = TimelinePackageStore(root)
result = store.publish(
    timeline,
    producer_identity="deterministic-stage",
    producer_versions={"kind": "deterministic", "taxonomy_version": "label-timeline-v1"},
    canonical_inputs=("dataset://proj/ep-0/frames",),
)
assert result.reference.startswith("artifacts/label-timeline/label-")
assert store.resolve(result.reference)["label_version"] == result.label_version
assert store.current_ref("proj/ep-0") == result.reference
```

## Annotation package export

Exports are read-only and validate the selected timeline before producing bytes. The
accepted `format` values are lowercase `json`, `jsonl` and `lerobot`; `format` defaults
to `json` and any other value is rejected as unsupported. Download filenames are
ASCII-safe:
`label-timeline-ep-{episode_index}-{label_version[:12]}.{json|jsonl|csv}` with
`Content-Disposition: attachment`. Media types are `application/json` for JSON,
`application/x-ndjson` for JSONL and `text/csv; charset=utf-8` for the LeRobot table.

A JSON export package is an object with `manifest`, `timeline` and `sidecar_notes`
members. The manifest carries `export_schema_version: "label-timeline-export/v1"`,
`timeline_schema_version: "label-timeline/v1"`, `format`, `episode_id`, `label_version`,
`reference`, `producer_identity`, `producer_versions`, `canonical_inputs`,
`linked_event_ids`, `execution_score`, `evidence_paths`, `annotation_count` and
`field_dictionary`. `field_dictionary` is `null` when the producer had no dictionary
context; otherwise it records `dictionary_id`, `dictionary_version`, `dictionary_digest`,
`status` (`resolved`, `missing_declaration` or `unavailable`), `limitation` and the
declarations consumed by the producer. Missing or unresolvable declarations make the
dependent stage/subgoal relations `indeterminate` rather than inventing hard-coded
values. The LeRobot CSV sidecar carries the same object in its `field_dictionary_json`
manifest column.
`annotation_count` counts annotation records excluding the manifest record: stages,
subgoals, mistakes, recoveries, instruction verifications and the outcome record.
Serializers omit wall-clock timestamps, so repeated exports of the same package are
byte-identical.

`sidecar_notes` is always present with `schema_version: "dataset-sidecar-notes/v1"`,
`notes` and `issues` arrays. It mirrors the dataset-scope and current-episode notes
shown by the read-only sidecar-notes endpoints and workbench panel without changing the
serialized `timeline`, manifest fields or package reference. Both arrays are empty when
no recognized sidecars exist.

JSONL starts with a manifest line (`record_type: "manifest"`) carrying the same
metadata, followed by one `record_type: "annotation"` line per event. Event order is
stages, subgoals, each mistake followed immediately by its recovery when present,
instruction verifications, then the outcome. Event IDs follow
`"{label_version}:{kind}:{source_index_path}"`; for example
`<sha>:stage:stages:0`, `<sha>:mistake:mistakes:0`,
`<sha>:recovery:mistakes:0:recovery` and `<sha>:outcome:outcome`. Recovery records carry
`parent_event_id` pointing at their mistake and do not synthesize confidence, limitation
or producer fields that the source recovery node does not have. All other event records
carry `evidence`, and copy the source-specific fields present for their kind.

After annotation lines, JSONL may append `record_type: "sidecar_note"` and
`record_type: "sidecar_issue"` records carrying the same companion schema and fields.
No companion records are added when no sidecars exist. Existing manifest and annotation
lines remain byte-identical; consumers that filter unknown `record_type` values ignore
the companions. Sidecar notes are not annotation events and never become v1 timeline
content. The read-only endpoints are `GET /api/projects/{project_id}/sidecar-notes` and
`GET /api/projects/{project_id}/episodes/{episode_index}/sidecar-notes`.

The optional LeRobot annotation table is a deterministic UTF-8 CSV sidecar, not a full
LeRobot dataset and not a replacement for LeRobot metadata files. Its columns are:

- manifest columns: `format` (`lerobot`), `export_schema_version`,
  `timeline_schema_version`, `episode_id`, `label_version`, `timeline_reference`,
  `producer_identity`, `producer_versions_json`, `canonical_inputs_json`,
  `linked_event_ids_json`, `execution_score_json`, `evidence_paths_json`,
  `annotation_count`;
- event columns: `event_id`, `event_kind`, `parent_event_id`,
  `interval_start_frame`, `interval_end_frame`, `interval_start_seconds`,
  `interval_end_seconds`, `evidence_frame`, `evidence_start_frame`,
  `evidence_end_frame`, `evidence_start_seconds`, `evidence_end_seconds`,
  `evidence_artifact_ref`, `evidence_resolved`,
  `evidence_unresolved_references_json`, `confidence`, `limitation`,
  `producer_name`, `producer_kind`, `producer_inputs_json`, `producer_output`,
  `producer_confidence_semantics`, `producer_source`, `producer_model`,
  `producer_model_version`, `producer_prompt_version`,
  `producer_taxonomy_version`, `annotation_fields_json` and `field_limitations`.

Interval columns use the event's top-level interval when present; for instruction
verification and outcome they fall back to the source `evidence` interval fields. A
missing, null, indeterminate or not-applicable structured value is written as
`unavailable`, and `field_limitations` records why (for example
`confidence=not-present-in-source` or `producer_model=null`). Source text is preserved
verbatim rather than rewritten; spreadsheet consumers should use safe import settings
because annotation text may resemble a formula. LeRobot CSV columns and bytes are
unchanged by sidecar notes; use the read-only sidecar-notes endpoints or workbench panel
to inspect them.

Export defaults to the current reference for the episode. An explicit `reference` must
already be recorded in that episode's package history and its timeline `episode_id` must
match the requested episode; replay packages remain exportable by explicit reference
without changing the current reference. Missing timelines, unknown or unrecorded
references and foreign references are reported as not found; unverifiable packages,
invalid timelines, missing or unresolved evidence artifacts and unsupported formats are
rejected with the specific reason. The selected timeline is validated against the
current dataset context (known audit event IDs, frame bounds and artifact existence), so
an export fails closed rather than returning a partial package or silently substituting
values. Export is read-only: stored package bytes, package history, current reference,
legacy `subtasks` and audit events are unchanged.

```python
from robot_data_studio.labeling.export import export_timeline

resolved = store.resolve(result.reference)
artifact = export_timeline(
    resolved["timeline"],
    reference=result.reference,
    producer_identity=resolved["producer_identity"],
    producer_versions=resolved["producer_versions"],
    format="json",
    episode_index=0,
)
assert artifact.media_type == "application/json"
assert artifact.manifest["annotation_count"] == 2
assert artifact.filename.startswith("label-timeline-ep-0-")
```

Resolution fails closed if the stored bytes are altered:

```python
target = root / result.reference
target.write_text("{}", encoding="utf-8")
try:
    store.resolve(result.reference)
except TimelinePackageError:
    pass
else:
    raise AssertionError("a doctored package resolved")
```

## Evidence references and export

Evidence locates an annotation by frame and/or time interval. Thumbnails and clips use
content-addressed artifact paths. If a reference does not resolve in the artifact store,
`resolve_evidence` returns an `indeterminate` resolution and `apply` marks the semantic
field `indeterminate` with the unresolved reference in the limitation. Exported packages
include every referenced path:

```python
assert collect_evidence_paths(timeline) == ("artifacts/label-timeline/thumb.json",)
```

## Deterministic generation inputs

Stage boundaries are derived from the configured pose and gripper signal rules after
their paths resolve through the field dictionary; a VLM may only name or confirm an already-derived interval. A
proposal without a matching deterministic anchor is discarded and recorded in the
stage limitation. Subgoal status and overall result are derived from supported stages;
an unsupported outcome is `indeterminate`. An execution score is `null` unless a
producer actually emitted it.

```python
from robot_data_studio.labeling.generator import (
    TrajectoryFrame,
    StageSignalConfig,
    build_execution_score,
    derive_outcome,
    derive_stage_anchors,
    derive_subgoals,
    stages_from_anchors,
)
from robot_data_studio.labeling.models import ProducerDeclaration

producer = ProducerDeclaration(
    name="deterministic-stage",
    kind="deterministic",
    inputs=("observation.state",),
    output="stage",
    confidence_semantics="gripper and displacement anchors",
    source="docs",
)
frames = [
    TrajectoryFrame(0, 0.0, (), signals={"robot.pose": (0.0, 0.0, 0.0), "robot.gripper": (1.0,)}),
    TrajectoryFrame(1, 0.1, (), signals={"robot.pose": (0.0, 0.0, 0.0), "robot.gripper": (1.0,)}),
    TrajectoryFrame(2, 0.2, (), signals={"robot.pose": (0.1, 0.0, 0.0), "robot.gripper": (0.0,)}),
    TrajectoryFrame(3, 0.3, (), signals={"robot.pose": (0.2, 0.0, 0.0), "robot.gripper": (0.0,)}),
    TrajectoryFrame(4, 0.4, (), signals={"robot.pose": (0.3, 0.0, 0.0), "robot.gripper": (0.0,)}),
    TrajectoryFrame(5, 0.5, (), signals={"robot.pose": (0.3, 0.0, 0.0), "robot.gripper": (1.0,)}),
    TrajectoryFrame(6, 0.6, (), signals={"robot.pose": (0.3, 0.0, 0.0), "robot.gripper": (1.0,)}),
]
signal_config = StageSignalConfig("robot.pose", (0, 1, 2), 0.02, "robot.gripper", 0, 0.5)
anchors = derive_stage_anchors(frames, signal_config=signal_config)
assert [(a.name, a.start_frame, a.end_frame) for a in anchors] == [
    ("approach", 0, 2),
    ("grasp", 2, 3),
    ("transport", 3, 5),
    ("release", 5, 6),
    ("retreat", 6, 6),
]
stages = stages_from_anchors(anchors, producer)
subgoals = derive_subgoals(anchors, frames, producer, signal_config=signal_config)
outcome = derive_outcome(subgoals, producer)
assert outcome.status == "success"
missing_score = build_execution_score(None, None)
assert missing_score.value is None
assert "no execution score producer" in missing_score.limitation
```

## Production semantic provider

`LabelingBoundaryService` builds `LabelTimelineVlmAdapter` from the project's VLM settings.
A model producer is admitted only when `enabled` is true, a non-Local provider is selected,
`model_version` is declared and credentials are available. The adapter sends deterministic
stage anchors and instruction declarations to the model; it can only name/confirm an
exact anchor interval, and it never records stub verdicts or scores. When a provider is
unconfigured, unavailable or returns unusable output, semantic fields stay
`indeterminate`/`unavailable` with a limitation naming the cause.

VLM settings therefore include `model_version`; `prompt_version` is the short content hash
of the configured prompt. No `unconfigured-*` placeholder is ever registered as a model
producer.

## Service and API

The API layer only delegates; dataset event IDs, artifact existence and frame counts are
resolved by `LabelingBoundaryService`.

| Method | Path | Response |
| --- | --- | --- |
| POST | `/api/projects/{project_id}/episodes/{episode_index}/label-timeline` | `201 { "timeline": {...}, "reference": "artifacts/label-timeline/label-<sha>.json", "label_version": "<sha>", "artifact": {...}, "evidence_paths": [...], "writeback": {...} }` |
| GET | `/api/projects/{project_id}/episodes/{episode_index}/label-timeline` | `200` with the current v1 timeline document |
| GET | `/api/projects/{project_id}/episodes/{episode_index}/label-timeline/export` | `200` with the `json`/`jsonl`/`lerobot` attachment; accepts `format` (default `json`) and optional `reference`; `404` when timeline or reference is unavailable, `400` for invalid format or fail-closed validation errors |
| POST | `/api/projects/{project_id}/episodes/{episode_index}/label-timeline/replay` | `200 { "reference": "<new-package-or-selected>", "current_ref": "...", "replay": {...}, "semantic": {...} }` |
| GET | `/api/projects/{project_id}/episodes/{episode_index}/subtasks/legacy` | `200 { "view": "legacy", "subtasks": [...], "missing_v1_fields": [...] }` |
| GET | `/api/projects/{project_id}/episodes/{episode_index}/evidence/artifact` | `200` raster image bytes for a recorded evidence `reference`; `404` when the reference is missing/unrecorded/foreign, `400` for invalid, traversal or non-image references |

A produced timeline immediately writes a discriminator-tagged `label-timeline-summary`
entry through the existing `subtasks` JSONB channel and reports the writeback status in
the response. The legacy view filters that entry out and leaves the dataset-provided
subtasks unchanged. Reads without a produced timeline return `404`.

## Episode evidence artifact preview

`GET /api/projects/{project_id}/episodes/{episode_index}/evidence/artifact?reference=...`
serves a raster evidence image only when the reference is listed among the current
timeline's collected evidence paths (`collect_evidence_paths`) or the episode's normalized
audit-event `frame`/`artifact` evidence references. Supported suffixes are `.jpg`,
`.jpeg`, `.png` and `.webp`, each returned with its matching media type.

Resolution is project/episode-scoped and fail-closed: references are resolved under the
configured artifact root with `.resolve()` and any path escaping that root is rejected.
Unrecorded, foreign, cross-episode and missing references return `404`; traversal, invalid
and non-image references return `400`. The route only reads existing files and never
modifies packages, audit events or artifacts.

## Producer declarations and replay

A producer can emit v1 annotations only after declaring its inputs, output structure,
confidence semantics and provenance. Model producers must also declare model, model
version and prompt version. Each package records the producer identity, versions and
canonical inputs. Replay re-runs the recorded producer and publishes the result as a new
content-addressed package; it never replaces the current reference. The replay request
may override `model`, `model_version`, `prompt_version` or `taxonomy_version`, and an
unregistered version is reported as unavailable instead of being silently substituted.

## Linked playback in the quality workbench

The quality workbench renders v1 annotation items and normalized audit events on a
single episode-relative seconds clock together with raw camera video and the available
state curve. Clicking a stage, subgoal, mistake, recovery, instruction verification or
audit event moves the shared cursor, seeks the video when a camera is determinable,
highlights the item interval on the available curve and selects the same evidence in the
evidence panel. Dragging the ruler updates all views through animation-frame throttling
without refetching timeline, event or episode data.

v1 items have no stable id, camera or filter stage of their own. Track identity is
`${kind}:${index}` for annotation items and `event_id` for audit events; regeneration
rebuilds selection rather than preserving a false cross-version identity. A frame-only
item uses its explicit camera or the single declared camera key. With multiple cameras
and no camera in the evidence, the workbench reports `camera-unavailable` instead of
guessing. An item carrying a filter stage highlights the filter-detail curve; an unstaged
item uses the episode report curve when present. When neither curve exists the reason is
shown explicitly. The raw video file may be shared by multiple episodes through time
offsets, so playback does not claim byte-level episode isolation.

All timeline interactions are read-only. They do not modify cleaning results, review
decisions, the stored timeline, archive state or audit events. Constructed 20-minute
fixtures verify responsiveness and event-click behavior only; they are functional
verification and make no accuracy claim. Golden-set metrics remain `unavailable` /
`unverified` until a human-labeled golden set exists.

## Acceptance corpus and unavailable metrics

The constructed corpus lives in `tests/acceptance/fixtures/label_timeline/` and is
generated from `scripts/label_timeline_fixture_corpus.py`. It covers v1 validation,
deterministic stages, all subgoal statuses, overall result and progress, all mistake
types with recovery segments, all instruction verdicts, evidence resolution, event
links, cross-field rejections, unavailable semantics and read-only legacy views.
Every fixture is checked by both the Python domain validator and the TypeScript
validator with the same context.

`docs/LABEL_TIMELINE_ACCEPTANCE.md` records the golden-set targets (at most 0.5s or
3 frames on 50 episodes, at least 85% agreement, at least 90% recall). Until a golden
set exists, all five metrics are `unavailable` / `unverified` with the missing golden
set named as the reason. Constructed fixtures validate the contract and pipeline only;
they do not establish production accuracy or eight-dimension conformance.

Regenerate the corpus and report from the repository root with:

```bash
python scripts/generate_label_timeline_acceptance_report.py
```
