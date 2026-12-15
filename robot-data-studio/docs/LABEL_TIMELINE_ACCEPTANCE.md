# LabelTimeline v1 acceptance report

Generated from `tests/acceptance/fixtures/label_timeline/` by `scripts/generate_label_timeline_acceptance_report.py`.

- Generator: `rds-label-timeline-fixtures` version `1`
- Seed: `20240101`
- Constructed fixtures: 17
- Matching Python validator outcomes: 17/17

> These are constructed-fixture results. This report makes no production-accuracy claim and no claim of eight-dimension standard conformity.

## Scenario coverage

| scenario |
| --- |
| `cross_reference_validation` |
| `deterministic_stages` |
| `event_linkage` |
| `evidence_references` |
| `instruction_verdicts` |
| `legacy_read` |
| `mistake_types_recovery` |
| `outcome_progress` |
| `subgoal_statuses` |
| `unavailable_semantics` |
| `v1_validation` |

## Golden-set targets

| metric | recorded target | value | status | reason |
| --- | --- | --- | --- | --- |
| `stage_boundary_error` | at most 0.5s or 3 frames on 50 golden episodes | unavailable | unverified | golden set is missing; constructed fixtures validate contract and pipeline only |
| `subgoal_agreement` | at least 85% agreement on the golden set | unavailable | unverified | golden set is missing; constructed fixtures validate contract and pipeline only |
| `instruction_agreement` | at least 85% agreement on the golden set | unavailable | unverified | golden set is missing; constructed fixtures validate contract and pipeline only |
| `instruction_mismatch_recall` | at least 90% recall on the golden set | unavailable | unverified | golden set is missing; constructed fixtures validate contract and pipeline only |
| `mistake_recall` | at least 90% recall on the golden set | unavailable | unverified | golden set is missing; constructed fixtures validate contract and pipeline only |

## Unavailable and not claimed

- constructed fixtures validate the contract and pipeline only.
- no production accuracy is measured or claimed.
- no eight-dimension standard conformity is measured or claimed.
