# LabelTimeline v1

`LabelTimeline v1` is the dense annotation contract for one episode. It is owned by
`openspec/changes/add-label-timeline-annotations/specs/label-timeline/spec.md`; the
language-neutral schema and fixtures live in `contracts/label-timeline/v1/`.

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

Stage boundaries are derived from gripper open/close transitions and displacement in
`observation.state`; a VLM may only name or confirm an already-derived interval. A
proposal without a matching deterministic anchor is discarded and recorded in the
stage limitation. Subgoal status and overall result are derived from supported stages;
an unsupported outcome is `indeterminate`. An execution score is `null` unless a
producer actually emitted it.

```python
from robot_data_studio.labeling.generator import (
    TrajectoryFrame,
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
    TrajectoryFrame(0, 0.0, (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)),
    TrajectoryFrame(1, 0.1, (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)),
    TrajectoryFrame(2, 0.2, (0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
    TrajectoryFrame(3, 0.3, (0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
    TrajectoryFrame(4, 0.4, (0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
    TrajectoryFrame(5, 0.5, (0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)),
    TrajectoryFrame(6, 0.6, (0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)),
]
anchors = derive_stage_anchors(frames)
assert [(a.name, a.start_frame, a.end_frame) for a in anchors] == [
    ("approach", 0, 2),
    ("grasp", 2, 3),
    ("transport", 3, 5),
    ("release", 5, 6),
    ("retreat", 6, 6),
]
stages = stages_from_anchors(anchors, producer)
subgoals = derive_subgoals(anchors, frames, producer)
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
| POST | `/api/projects/{project_id}/episodes/{episode_index}/label-timeline/replay` | `200 { "reference": "<new-package-or-selected>", "current_ref": "...", "replay": {...}, "semantic": {...} }` |
| GET | `/api/projects/{project_id}/episodes/{episode_index}/subtasks/legacy` | `200 { "view": "legacy", "subtasks": [...], "missing_v1_fields": [...] }` |

A produced timeline immediately writes a discriminator-tagged `label-timeline-summary`
entry through the existing `subtasks` JSONB channel and reports the writeback status in
the response. The legacy view filters that entry out and leaves the dataset-provided
subtasks unchanged. Reads without a produced timeline return `404`.

## Producer declarations and replay

A producer can emit v1 annotations only after declaring its inputs, output structure,
confidence semantics and provenance. Model producers must also declare model, model
version and prompt version. Each package records the producer identity, versions and
canonical inputs. Replay re-runs the recorded producer and publishes the result as a new
content-addressed package; it never replaces the current reference. The replay request
may override `model`, `model_version`, `prompt_version` or `taxonomy_version`, and an
unregistered version is reported as unavailable instead of being silently substituted.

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
