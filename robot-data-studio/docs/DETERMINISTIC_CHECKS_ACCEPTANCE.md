# Deterministic quality check acceptance report

Generated from `tests/acceptance/fixtures/quality_checks_manifest.json` by `scripts/generate_quality_acceptance_report.py`.

- Generator: `rds-quality-check-fixtures` version `1`
- Seed: `20240101`
- Injected fixtures: 310
- Clean-control episodes: 60

> These are constructed-fixture results. This report makes no production-accuracy claim and no claim of eight-dimension standard conformity.

## Injection targets

| target                                                     | check                     | fixtures | detected | requirement                    | outcome |
| ---------------------------------------------------------- | ------------------------- | -------- | -------- | ------------------------------ | ------- |
| camera swap, left/right and front/back                     | `camera_stream`           | 24       | 24       | 100% detected                  | met     |
| camera duplicate                                           | `camera_stream`           | 24       | 24       | 100% detected                  | met     |
| speed change 1.2x                                          | `video_timing`            | 10       | 10       | 100% detected                  | met     |
| speed change 1.5x                                          | `video_timing`            | 10       | 10       | 100% detected                  | met     |
| speed change 2x                                            | `video_timing`            | 10       | 10       | 100% detected                  | met     |
| dropped frames                                             | `video_timing`            | 14       | 14       | 100% detected                  | met     |
| repeated frames                                            | `video_timing`            | 12       | 12       | 100% detected                  | met     |
| pose jump                                                  | `signal_integrity`        | 20       | 20       | recall at least 95%            | met     |
| frozen gripper                                             | `signal_integrity`        | 20       | 20       | recall at least 95%            | met     |
| wrong unit                                                 | `field_metadata`          | 20       | 20       | 100% detected                  | met     |
| out-of-range value                                         | `field_metadata`          | 20       | 20       | 100% detected                  | met     |
| axis, extrinsic, missing declaration - axis                | `field_metadata`          | 12       | 12       | all constructed cases detected | met     |
| axis, extrinsic, missing declaration - extrinsic           | `field_metadata`          | 12       | 12       | all constructed cases detected | met     |
| axis, extrinsic, missing declaration - missing declaration | `field_metadata`          | 12       | 12       | all constructed cases detected | met     |
| instruction language                                       | `instruction_consistency` | 30       | 30       | 100% detected                  | met     |
| instruction task type                                      | `instruction_consistency` | 30       | 30       | 100% detected                  | met     |
| instruction conflict                                       | `instruction_consistency` | 30       | 30       | 100% detected                  | met     |

## Per-check summary

| check                     | injected fixtures | detected | clean controls | clean false positives |
| ------------------------- | ----------------- | -------- | -------------- | --------------------- |
| `camera_stream`           | 48                | 48       | 60             | 0                     |
| `video_timing`            | 56                | 56       | 60             | 0                     |
| `signal_integrity`        | 40                | 40       | 60             | 0                     |
| `field_metadata`          | 76                | 76       | 60             | 0                     |
| `instruction_consistency` | 90                | 90       | 60             | 0                     |

## Clean controls

| check                     | clean episodes | false positives | 95% upper bound | outcome |
| ------------------------- | -------------- | --------------- | --------------- | ------- |
| `camera_stream`           | 60             | 0               | 4.87%           | met     |
| `video_timing`            | 60             | 0               | 4.87%           | met     |
| `signal_integrity`        | 60             | 0               | 4.87%           | met     |
| `field_metadata`          | 60             | 0               | 4.87%           | met     |
| `instruction_consistency` | 60             | 0               | 4.87%           | met     |

## Instruction consistency by defect class

| defect class            | full cases | full detected | suite cases | suite detected |
| ----------------------- | ---------- | ------------- | ----------- | -------------- |
| `instruction_conflict`  | 30         | 30            | 20          | 20             |
| `instruction_language`  | 30         | 30            | 20          | 20             |
| `instruction_task_type` | 30         | 30            | 20          | 20             |

## Aggregate

- Injected recall: 310/310 (100.0%), target at least 95%.
- Instruction suite recall: 60/60 (100.0%), target at least 60 cases and 90%.

## Check semantics exercised

- **Primary camera precedence**: explicit profile `primary_camera` override, then dataset-declared `primary_camera`, otherwise `unconfigured`; an unmatched declaration is never replaced by an arbitrary stream and the source is recorded in `primary_camera_source`.
- **Motion evidence**: optical flow is estimated from decoded frames with `source=decoded_frame_block_matching`, `flow_motion_threshold_px` and `flow_minimum_coverage`; evidence records `status`, `sampled_pairs`, `evaluated_vectors`, `expected_vectors`, `coverage`, `mean_magnitude_px`, `moving_fraction`, `motion_detected` and `reason`. Missing or undecodable frames yield `unavailable`/`indeterminate`; container metadata is never motion evidence.
- **Stage aggregation**: enabled stages aggregate worst-first by `failed > unavailable > indeterminate > unconfigured > skipped > review > passed` with `status_counts` and reasons; `disabled` stages are excluded from the denominator and only all-`passed` enabled results report `passed`.
- **Historical contradictions**: stored summaries whose stage status disagrees with per-episode outcomes are flagged on read as `consistency.consistent=false` with `stored_status`, `expected_status`, `status_counts` and `reasons`; stored artifacts are not rewritten.

## Unverified and not claimed

- **production accuracy**: Every count in this report comes from constructed fixtures; no production dataset or gold set was measured, so no production accuracy is claimed.
- **eight-dimension standard conformity**: The eight-dimension standard text and thresholds are not verified here; this report makes no conformity claim.
- **front/back camera semantics**: Front/back exchange is simulated as a configured view pair. Production still needs an independent per-camera identity reference; semantic orientation is not inferred.
- **freeze and static-scene precedence**: Freeze precedence, static-scene indeterminate outcomes and unavailable evidence are covered by the detector fixtures and unit tests, not by the constructed recall targets in this report.
