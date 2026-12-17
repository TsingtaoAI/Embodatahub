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

## F6.1 linked timeline functional verification

This is functional verification with constructed fixtures, not a golden-set accuracy
measurement. `tests/linked-timeline.test.ts` builds a 1200-second (20-minute) episode with
500 annotation items and verifies that continuous ruler dragging is throttled to animation
frames, does not refetch timeline/event/episode data, and renders only items intersecting
the visible time window rather than one DOM node per frame. Event-click verification uses
a normalized audit event with a filter stage: it seeks the shared clock to the item start,
highlights the interval, selects the same evidence item, and opens the matching filter
detail. No cleaning, review, annotation, archive or audit write request is issued.

The camera rule is exercised with both a single-camera and a multi-camera episode: a
frame-only v1 item uses the single declared camera key deterministically, while an
ambiguous camera yields `camera-unavailable` instead of guessing. Curve-source checks
cover filter-detail curves for staged items, episode report curves for unstaged items,
and an explicit unavailable reason when neither exists.

These checks validate synchronized-playback behavior only. They make no production
accuracy claim, report no golden-set accuracy threshold as achieved, and do not change
any golden-set metric from `unavailable` / `unverified`.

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
