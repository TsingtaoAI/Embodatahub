# Formal quality run archive status

## Current conclusion

**No candidate has a confirmed source, license, and applicability record, so no
formal candidate run is eligible for acceptance.** The available racecar
artifacts are retained as an unresolved record and do not count as a pass.

| Field | Recorded value |
| --- | --- |
| Candidate | `rosbag2-samples/racecar` (local evidence only) |
| Candidate selection | `unconfirmed`; source/license/applicability are not verified |
| Rule configuration | No field-rule profile; checks report `unconfigured` |
| Enabled cleaning stages | `visual_quality`, `state_action_alignment`, `metadata_completeness` |
| Episode scope | 1 episode, index 0 |
| Episode result | `visual_quality=skipped`, reason `video_missing`; metadata completeness is `review` |
| Check runs | `2b295d458a52` and `f148b254c991`; all five checks are `unconfigured` |
| Conclusion | `unavailable`, not passed; requires confirmed candidate, configured rules, and a consistent rerun |

The stored `filter_summary.json` reports aggregate `visual_quality=passed`,
which conflicts with episode 0's `skipped/video_missing`. This inconsistency is
not corrected in place and cannot be treated as a pass. The run artifacts do
not contain configured results from which a valid acceptance conclusion can be
made.

## Source artifact references

The referenced artifacts are in the ignored local directory
`local/rosbag2-samples/acceptance-artifacts/projects/c443e51e3d08/`; they are
not copied into this repository. SHA-256 values identify the inspected files.

| Artifact | SHA-256 | Use |
| --- | --- | --- |
| `filter_config.json` | `05392ee5ac4fd142e0e17d4777fe49d392198d947b814195c0260fe4de1e7978` | Rule configuration; no field-rule profile configured |
| `filter_summary.json` | `17290b04b04e82a962c5b0717dd5df33805752b5839a6d14af55e39d03b59f24` | Aggregate/episode status contradiction |
| `cleaning_state.json` | `1a5a31b17df13842eaf3347ebf9a18e7c4906a4309d36e5182f16671f5f91a67` | Enabled stages and episode context |
| `filters/runs/2b295d458a52/checks.json` | `379e326b41432d2611c707634cb512a44a0f646f323098f4644d0c2a7f342ebd` | First unconfigured check run |
| `filters/runs/f148b254c991/checks.json` | `a82b82d8ae738acc6d4bb36ec549ac75791dfb81039775bebf3d31f6ada99198` | Second unconfigured check run |

No operator, reviewer, or acceptance date is recorded because no formal run
qualified for review.

## Constructed instruction-consistency fixtures

The fixture report is separate from candidate-run evidence. It verifies the
deterministic checks against constructed inputs only; it makes no production
accuracy claim.

| Defect class | Full `instruction_consistency` | `suite=instruction-consistency` subset |
| --- | ---: | ---: |
| `instruction_language` | 30/30 detected | 20/20 detected |
| `instruction_task_type` | 30/30 detected | 20/20 detected |
| `instruction_conflict` | 30/30 detected | 20/20 detected |
| **Total** | **90/90 detected** | **60/60 detected** |

These counts satisfy the fixture minimums (at least 10 per defect class in the
full set), but do not close the missing formal candidate run above. The
generated fixture details are in
[`DETERMINISTIC_CHECKS_ACCEPTANCE.md`](DETERMINISTIC_CHECKS_ACCEPTANCE.md).

## Acceptance record storage

Versioned records are stored under
`<artifact-dir>/governance/acceptance/<acceptance_id>/<record_type>/vN.json`.
Supported record types are `manifest`, `formal-run`, `runtime-report`,
`decision-register`, and `sign-off`. Creating a record appends the next version;
existing versions are not overwritten. The v1 envelope is validated against
[`record.schema.json`](../../contracts/acceptance/v1/record.schema.json), while
the type-specific evidence stays in the envelope's `payload` object.

```sh
python robot-data-studio/scripts/acceptance_records.py \
  --artifact-dir /path/to/rds-artifacts create acceptance-2026-12 manifest '{"state":"unconfirmed"}'
python robot-data-studio/scripts/acceptance_records.py \
  --artifact-dir /path/to/rds-artifacts list acceptance-2026-12
python robot-data-studio/scripts/acceptance_records.py \
  --artifact-dir /path/to/rds-artifacts get acceptance-2026-12 manifest --version 1
```
