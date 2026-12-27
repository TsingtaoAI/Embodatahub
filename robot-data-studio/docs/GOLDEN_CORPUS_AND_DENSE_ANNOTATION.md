# Golden corpus composition and dense annotation evidence

This guide documents the versioned golden/paired corpus contract, `LabelTimeline v1`
compatibility rules for additive dense-annotation fields, long-episode window
stitching and subgoal-level quality aggregation.

## Deterministic signal configuration

Dense stage and subgoal derivation reads signal paths and indices from the
project's signal rules, and resolves those paths through the project's field
dictionary. Pose `step_threshold` controls movement detection; gripper
`closed_threshold` controls close/open transitions. The dictionary's
`action_target` flag selects the stored action or state vector for each path.
Quality checks use the same dictionary routing, so custom paths work without
aliases for `observation.state` or `action`.

Hard-coded cleanup for this path:

- removed the default gripper index `6`;
- removed the close/open boundary `0.5` as an implicit runtime default;
- removed the movement threshold `0.02` as an implicit runtime default;
- removed fixed signal-path aliases from deterministic quality checks;
- removed the fixed 7-dimensional gripper stride `range(6, len, 7)` from VLM keyframe
  selection; gripper keyframe anchors now come from the profile's gripper rule
  (`path`, `indices`, `closed_threshold`), and a missing or incomplete rule omits
  gripper anchors instead of guessing indices or thresholds.

If the required pose/gripper rules, indices, thresholds or dictionary
declarations are absent, annotation signals are indeterminate and signal
integrity reports `unconfigured`. No signal path, index or threshold is
substituted. Other domain constants, such as outcome progress weights, are not
part of this signal configuration.

## Golden corpus composition

Two corpus purposes are kept separate:

- **`quality_labels`** carries human annotations for F3/F4 metric acceptance. It
  records episode identifiers, annotators, `annotated_at`, source, frozen time and
  a SHA-256 digest over the canonical content. It must not declare a training
  split.
- **`paired_training`** is a training corpus. It must declare a split version with
  disjoint `train` and `holdout` lists covering every episode. Only the training
  list is exposed as training input, so holdout episodes stay isolated.

Every `paired_training` episode must provide:

- `signal_derivations` whose required action signals (default `action`, or the
  explicit `action_signals` list) are all `recorded`; `estimated`, `distilled`,
  `absent`, missing or unclassified derivations are rejected;
- at least one `video_refs` entry whose camera/path pair resolves through the
  caller-supplied `video_exists` resolver; a missing resolver, resolver failure or
  unresolved path fails closed;
- explicit `truth_signal_source`, `calibration_basis` and `sync_basis` text.

Draft versions may be updated before freezing (with a video resolver for paired
corpora). Freezing stamps `frozen_at` and the content digest; frozen versions are
immutable and any content change must create a new version. Reading a frozen or
paired version re-verifies the digest and composition, so a tampered file or a
deleted video reference is rejected. Lists of versions require a video resolver
when a paired corpus is present.

Golden acceptance evaluation is bound to a specific corpus version:

- formal acceptance of a draft version is rejected;
- a missing golden set reports every metric as `unavailable` / `unverified`;
- a frozen corpus below `minimum_sample_size` (default 50) also reports
  `unavailable` / `unverified` with the sample-count reason;
- each metric reports sample size, value, target, verification and conclusion, and
  the report carries the corpus id, version, frozen flag and content digest;
- constructed fixtures evaluated with `fixture_only=True` are labelled
  `fixture_validation` / `functional_only` with `production_accuracy_claim=false`
  and never satisfy golden targets.

> Current status: the manual 50-episode golden corpus is not yet available.
> F3/F4 metric values and production accuracy claims must remain `unavailable`
> until that corpus is annotated, frozen and evaluated.

### 50-episode golden-set execution status (2026-12-27)

Status: `unavailable` / `unverified`. No 50-episode human annotation manifest,
annotator roster, annotation timestamps, or frozen quality-label corpus is
present in the workspace. The candidate inventory in
[`CANDIDATE_SAMPLE_INVENTORY.md`](CANDIDATE_SAMPLE_INVENTORY.md) leaves source,
license, and acceptance applicability unconfirmed; those files cannot be used
as a confirmed golden set from their names or metadata alone.

No confirmed paired-training corpus with teacher truth, recorded signal/video
references, a disjoint train/holdout split, and a frozen version was found. No
teacher-versus-distilled prediction outputs or corresponding human truth labels
were supplied, so there is no comparison result or conclusion to report. The
50-episode golden set and the paired training corpus remain separate required
inputs; one cannot stand in for the other.

The existing `GoldenCorpusStore` and `evaluate_golden_acceptance` workflow is
unchanged. Its constructed fixtures validate digest binding, frozen-version
immutability, and formal-acceptance rejection for drafts; they do not provide
human labels, satisfy the 50-episode requirement, or support an accuracy claim.

## LabelTimeline v1 compatibility rules

`LabelTimeline v1` stays additive. Three optional top-level fields were added:

- `object_states`
- `target_frames`
- `multimodal_evidence`

Older v1 documents that omit these fields remain valid. Reading them with
`read_dense_fields` returns an explicit `not_recorded` empty state per field
(`{"status": "not_recorded", "items": []}`); no empty annotation is fabricated.
When a field is present with entries, its status is `recorded`.

Package identity is content-addressed over the canonical timeline bytes. Reading
or validating a legacy timeline does not add fields and does not change its
`label_version` or `artifact_ref`; publishing the same legacy timeline twice
produces the same package. New fields only affect package identity when they are
actually recorded in the timeline. Legacy `subtasks` remain a read-only view and
are never rewritten into v1 or elevated into dense annotations.

## Dense-annotation evidence requirements

### Object state transitions

Each `object_states` record has a unique `object_id`, a `category` of
`grasp_target`, `placement_location` or `operated_object`, and at least one
transition. A transition carries:

- `from_state` / `to_state`, interval bounds, confidence, limitation, producer and
  evidence reference;
- `status="confirmed"` requires both states to be non-empty and different, a
  deterministic or human producer, and `evidence.resolved=true`;
- `status="indeterminate"` is required when deterministic evidence or human
  confirmation is missing; it requires a non-empty limitation explaining why and
  must not invent a default state (states may be `null`).

Evidence artifacts are checked at the service boundary. Unresolved artifacts,
unresolved evidence for confirmed transitions, invalid intervals and malformed
producers are rejected.

### First/final target frames

Each `target_frames` record identifies an object, a `kind` of `first_target` or
`final_result`, and a status:

- `recorded` requires a non-negative integer `frame` within the episode frame count
  and `evidence.resolved=true`;
- `unavailable` requires `frame=null` and a non-empty limitation explaining why
  the final result frame could not be resolved.

Per-object duplicate target-frame kinds and unresolved evidence on recorded target
frames are rejected.

### Multimodal evidence references

Each `multimodal_evidence` item records a unique `evidence_id`, a `modality`
(`depth`, `tactile` or `force_torque`), a `sensor_id`, a `reference_kind`
(`frame`, `time_interval` or `signal_segment`), an optional `signal_path` and an
evidence reference:

- evidence must be resolved and carry a non-empty `artifact_ref` (checked for
  resolvability by boundary adapters; unresolved paths block export);
- `frame` references require an evidence frame; `time_interval` references require
  a complete frame or seconds interval; partial frame/seconds pairs are rejected;
- `signal_path` is required for `signal_segment` and must be `null` otherwise.

### Long-episode windows

`split_episode_windows` divides an episode into contiguous, non-overlapping
bounded windows with deterministic window IDs. Window annotation results use
window-local frames and seconds and are stitched with
`stitch_window_annotations`:

- stage, subgoal and mistake fragments with the same identity (explicit
  `annotation_id` or natural `name`/`type` identity) merge into one record covering
  the full interval;
- every fragment's shifted evidence reference is preserved in `evidence_refs`,
  while the merged `evidence` spans the full interval;
- duplicate identities inside a window, duplicate window results, missing window
  results, out-of-window coordinates and conflicting non-interval fields are
  rejected.

`WindowProcessingLedger` keeps immutable per-window processing records. A completed
window has exactly one immutable cost entry; retrying a failed window creates a new
attempt without duplicating costs for already-completed windows, and resuming a
completed window does not add a second cost.

### Subgoal-level aggregation

`aggregate_subgoal_quality` validates the input `LabelTimeline v1` document and
reports each subgoal's completion status, evidence, confidence, limitation,
producer and linked audit-event IDs. Explicit per-subgoal results provide
execution quality and optional numeric completion. A subgoal without a result is
marked `evaluated=false` with `execution_quality_status="not_evaluated"` and a
reason; episode outcome or episode execution score is never used to fill it.
Aggregates only average evaluated subgoal values and report an explicit limitation
when no values are available.

## Examples

### Frozen quality-label corpus

```python
import tempfile
from pathlib import Path

from robot_data_studio.quality import GoldenCorpusImmutableError, GoldenCorpusStore

store = GoldenCorpusStore(Path(tempfile.mkdtemp()))
store.create_version(
    "quality-golden",
    "v1",
    purpose="quality_labels",
    episodes=[
        {"episode_id": "ep-0", "instruction_verdict": "match"},
        {"episode_id": "ep-1", "instruction_verdict": "mismatch"},
    ],
    annotators=["annotator-a"],
    annotated_at="2026-12-18T10:00:00Z",
    source="human_annotation",
    minimum_sample_size=2,
)
frozen = store.freeze(
    "quality-golden", "v1", frozen_at="2026-12-18T12:00:00Z"
)
try:
    store.update_draft("quality-golden", "v1", source="changed")
except GoldenCorpusImmutableError:
    frozen_edit_rejected = True
else:
    frozen_edit_rejected = False
frozen_summary = {
    "corpus_id": frozen.corpus_id,
    "version": frozen.version,
    "frozen": frozen.frozen,
    "digest_length": len(frozen.content_digest or ""),
    "edit_rejected": frozen_edit_rejected,
}
assert frozen_summary == {
    "corpus_id": "quality-golden",
    "version": "v1",
    "frozen": True,
    "digest_length": 64,
    "edit_rejected": True,
}
```

### Legacy v1 timeline compatibility and identity

```python
import tempfile
from pathlib import Path

from robot_data_studio.labeling import read_dense_fields, validate_document
from robot_data_studio.labeling.store import TimelinePackageStore

producer = {
    "name": "deterministic-stage",
    "kind": "deterministic",
    "inputs": ["observation.state"],
    "output": "stage",
    "confidence_semantics": "anchor strength",
    "provenance": {
        "source": "docs",
        "model": None,
        "model_version": None,
        "prompt_version": None,
        "taxonomy_version": "label-timeline-v1",
    },
}
evidence = {
    "frame": 1,
    "start_frame": 0,
    "end_frame": 2,
    "start_seconds": 0.0,
    "end_seconds": 0.2,
    "artifact_ref": "artifacts/label-timeline/thumb.png",
    "resolved": True,
    "unresolved_references": [],
}
legacy_timeline = {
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
            "producer": producer,
            "evidence": evidence,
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
        "producer": producer,
        "evidence": {**evidence, "frame": None, "artifact_ref": None},
    },
    "execution_score": {
        "value": None,
        "producer_name": None,
        "limitation": "not produced",
    },
    "linked_event_ids": [],
    "instruction_verifications": [],
}
assert validate_document(legacy_timeline).valid
legacy_fields = read_dense_fields(legacy_timeline)
assert all(
    field["status"] == "not_recorded" and field["items"] == []
    for field in legacy_fields.values()
)
package_store = TimelinePackageStore(Path(tempfile.mkdtemp()))
package = package_store.publish(
    legacy_timeline,
    producer_identity="deterministic-stage",
    producer_versions={"kind": "deterministic", "taxonomy_version": "label-timeline-v1"},
    canonical_inputs=("dataset://proj/ep-0/frames",),
)
assert "object_states" not in legacy_timeline
legacy_identity = package.reference
```

### Dense annotation fields

```python
from robot_data_studio.labeling import (
    build_multimodal_evidence,
    build_object_state_record,
    build_object_state_transition,
    build_target_frame,
    read_dense_fields,
    validate_document,
)

producer = {
    "name": "deterministic-stage",
    "kind": "deterministic",
    "inputs": ["observation.state"],
    "output": "annotation",
    "confidence_semantics": "anchor strength",
    "provenance": {
        "source": "docs",
        "model": None,
        "model_version": None,
        "prompt_version": None,
        "taxonomy_version": "label-timeline-v1",
    },
}
evidence = {
    "frame": 2,
    "start_frame": 2,
    "end_frame": 3,
    "start_seconds": 0.2,
    "end_seconds": 0.3,
    "artifact_ref": "artifacts/label-timeline/thumb.png",
    "resolved": True,
    "unresolved_references": [],
}
transition = build_object_state_transition(
    from_state="on_table",
    to_state="grasped",
    status="confirmed",
    start_frame=2,
    end_frame=3,
    start_seconds=0.2,
    end_seconds=0.3,
    producer=producer,
    evidence=evidence,
    confidence=0.9,
    limitation="gripper closure with frame evidence",
)
dense_timeline = {
    "view": "v1",
    "episode_id": "proj/ep-0",
    "label_version": "0" * 64,
    "artifact_ref": "artifacts/label-timeline/placeholder.json",
    "producer_identity": "deterministic-stage",
    "canonical_inputs": ["dataset://proj/ep-0/frames"],
    "stages": [],
    "subgoals": [],
    "mistakes": [],
    "outcome": {
        "status": "indeterminate",
        "progress": 0.0,
        "confidence": None,
        "limitation": "no outcome evidence",
        "producer": producer,
        "evidence": {**evidence, "frame": None, "artifact_ref": None},
    },
    "execution_score": {
        "value": None,
        "producer_name": None,
        "limitation": "not produced",
    },
    "linked_event_ids": [],
    "instruction_verifications": [],
    "object_states": [
        build_object_state_record("cup-1", "grasp_target", [transition])
    ],
    "target_frames": [
        build_target_frame(
            object_id="cup-1",
            kind="first_target",
            status="recorded",
            frame=2,
            producer=producer,
            evidence=evidence,
            limitation="first grasp target frame",
        )
    ],
    "multimodal_evidence": [
        build_multimodal_evidence(
            evidence_id="tactile-1",
            modality="tactile",
            sensor_id="tactile-left",
            reference_kind="time_interval",
            evidence=evidence,
        )
    ],
}
result = validate_document(
    dense_timeline,
    artifact_exists=lambda ref: ref == "artifacts/label-timeline/thumb.png",
)
assert result.valid, result.errors
assert set(read_dense_fields(dense_timeline)) == {
    "object_states",
    "target_frames",
    "multimodal_evidence",
}
```

## Annotation operator manifests

Every annotation operator is registered per project with an immutable semantic
version. Its v1 manifest declares `inputs`, `outputs`, confidence range and
meaning, provenance requirements, and supported capabilities (`windowed`,
`multi_frame`, `signal`, `visual`, and `gpu`). The JSON Schema is
`contracts/annotation-operator/v1/manifest.schema.json`. RDS supplies active
built-in manifests for `deterministic-stage` and `label-timeline-vlm`.

The project API exposes:

- `GET` and `POST /api/projects/{project_id}/annotation-operators` to list and
  register manifests.
- `GET /api/projects/{project_id}/annotation-operators/{operator_id}/versions/{version}`
  to read a revision.
- `POST` to the same version path with `/activate` or `/deactivate` to change
  the active state of a project registered revision. Built-in revisions cannot
  be changed.
- `POST` to the same version path with `/resolve` to check an active revision
  against `input_types` and requested execution capabilities.

Registration rejects incomplete or internally conflicting manifests with 400;
reusing an immutable identity/version with different content returns 409.
Unknown or inactive revisions return 404, while unsupported requested
capabilities return 400. Refusals are stored under the project's
`annotation-operators/refusals/` directory.

Timeline production checks the active operator manifest before invoking the
VLM adapter. Published `producer_versions` includes an `operator` reference
with `operator_id` and `manifest_version`, plus `input_scope` with the episode
ID and first/last frame indices. Model and prompt versions remain in the same
producer provenance record when the model producer supplies them. A refused
manifest stops production before model or GPU work begins.
