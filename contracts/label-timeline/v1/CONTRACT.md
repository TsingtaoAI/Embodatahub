# LabelTimeline contract v1

## Normative ownership

- `openspec/specs/label-timeline/spec.md` owns `LabelTimeline v1`, the legacy `subtasks` read view, annotation producer declarations, replay semantics, evidence references, unavailable semantics, golden-set reporting and annotation package export.
- The JSON Schema, fixtures and this directory are derived language-neutral artifacts. They must not add requirements that are absent from the spec delta.
- Python domain logic lives in `robot_data_studio/labeling/`; boundary adapters that resolve dataset event IDs and artifact paths live in `robot_data_studio/projects/` and the API layer.

## Export profile

Annotation export is an additive profile over a validated `LabelTimeline v1` package; the
timeline schema and validator rules do not change. The JSON envelope, JSONL records and
optional LeRobot CSV sidecar are documented in `robot-data-studio/docs/LABEL_TIMELINE.md`.
Pure serializers live in `robot_data_studio.labeling.export` and import only the standard
library; the service boundary validates the selected timeline and referenced evidence
artifacts before calling them, and exports fail closed when evidence cannot be resolved.

## Dependency direction

`spec delta` → `schemas + fixtures` → `stdlib-only Python labeling domain` → `boundary adapters (service, API, artifact store)`.

- `labeling.validator` and `labeling.declarations` import only the standard library. They never read datasets, artifact stores, configuration or network.
- Cross-field rules that JSON Schema cannot express (stage ordering/non-overlap, ordered interval bounds, non-negative frames, producer version completeness, replay/score presence, legacy missing-field list) are checked by the Python domain validator and mirrored by the TypeScript validator against the same manifest.
- The service boundary supplies `known_event_ids`, artifact existence and frame count when those external facts are required. A pure validator without that context does not guess them.

## Frozen cross-boundary values

| concept | contract value | notes |
| --- | --- | --- |
| document view | `v1` / `legacy` | legacy data is never published as v1 |
| subgoal status | `achieved` / `partial` / `failed` / `indeterminate` | `indeterminate` requires a limitation |
| mistake type | `drop`, `slip`, `missed_grasp`, `ineffective_attempt`, `repeated_attempt`, `collision`, `indeterminate` | recovery is a separate interval or `null` |
| instruction verdict | `match` / `partial_match` / `mismatch` / `indeterminate` | semantic verdicts are evidence only |
| producer kind | `deterministic` / `model` / `human` | model producers require model, model version and prompt version |
| label version | 64 character sha256 | derived from producer identity/versions, taxonomy version and canonical bytes |
| evidence artifact | content-addressed path | unresolved references make the item indeterminate |

The DOCX example uses `phases`, `outcome`, `scores`, `events` and `instruction_match`. v1 renames these to `stages`, `outcome`, `execution_score`, `linked_event_ids` and `instruction_verifications` and adds mistakes, recovery, evidence, confidence, limitation and producer declarations; no example field is silently treated as normative.
