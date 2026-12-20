# Deterministic quality checks

This document describes the pure detectors under
`robot-data-studio/packages/robot_data_studio/quality/checks/`. They consume
already resolved rule profiles and already sampled or timestamped data; they do
not decode video, call a model, or read project storage. The quality service
composes them with the eight existing inspection stages.

## Result contract

Every detector returns one check result with:

- `check_id`, `status`, `scope`, `reason`, `limitations`
- `identity` (`profile_id`, `version`, content digest) when a profile exists
- `coverage` (`evaluated`, `total`, `samples`, `sampling_rate`)
- findings carrying the canonical event code, affected interval, frame
  references and numeric measurements with their configured thresholds

Status precedence is `finding` > `indeterminate` > `unavailable` >
`unconfigured` > `passed`. `passed` requires every in-scope item to have been
evaluated with its required inputs. Findings and closed limitations are never
replaced by a passing status.

## Camera stream checks

Entry point: `evaluate_camera_stream_check(views, profile)`.

Inputs per camera:

- frames sampled over the same interval, each with frame index, timestamp and
  image
- an identity reference decoded independently of that interval: a configured
  `reference_frame` image and/or a declared `semantic_anchor`

Rules and behavior:

- **Swap** (`camera_stream_swap`): every configured camera pair is compared
  against the configured identity references. A finding requires both
  directions to match the other camera's identity better than their own by more
  than `ambiguity_margin`, with similarity at or above `similarity_threshold`.
  One-sided evidence, a missing reference frame, a supplied reference whose
  frame index disagrees with the profile, or a semantic anchor without a
  reference frame is `indeterminate`, never `passed`.
- **Duplicate** (`camera_stream_duplicate`): cross-camera samples must be
  similar at every aligned sample, and the frame-to-frame change sequences must
  co-vary with Pearson correlation at or above
  `min_covariation_correlation` over at least `min_covarying_samples` samples.
  Frame changes below `motion_similarity_delta` do not count as motion. A static
  scene therefore reports `indeterminate` instead of a duplicate. Identity
  references are not required for this item, so duplicate detection can still
  run when swap identity evidence is missing.
- Similarity is normalized mean absolute difference on downsampled grayscale
  frames in `[0, 1]`. It is a sampling-level proxy, not optical flow and not a
  semantic camera classifier.
- A swapped pair suppresses the duplicate finding for the same pair.

## Video timing checks

Entry point: `evaluate_video_timing_check(...)`.

Inputs:

- `frame_timestamps`: consecutive source frame timestamps, used for gaps
- `sampled_frames`: sampled frames with decoded images, used for repetition
- `timebase`: an independently recorded span with its source
- `video_span_seconds`: the recorded container/video span, or timestamps as a
  fallback
- `freeze`: the visual-quality freeze condition (`mse_threshold`, `min_run`,
  `has_motion`) for precedence
- the resolved timing rule profile

### Speed ratio

The ratio is:

```text
ratio = independent timebase span / recorded video span
```

Faster playback shortens the recorded span, so the ratio is above 1. A finding
requires `abs(ratio - 1) > speed_ratio_tolerance`. Evidence carries
`speed_ratio` (baseline 1.0) and `speed_ratio_deviation` (configured tolerance).
When `motion_estimator` is configured, `frame_content_motion_per_second` is
added as supporting evidence only; the decision remains the span ratio.

The timebase must be `state_action_timestamps` or `episode_duration`. A
`video_timestamps` or `video_container` source is rejected as circular and the
speed item is `unavailable` (R2.3). The source must also match
`reference_timebase` in the profile.

### Dropped frames

For consecutive source timestamps:

```text
gap_ratio = (current timestamp - previous timestamp) / expected_frame_interval
```

A gap above `dropped_frame_gap_multiple` emits `video_dropped_frames` with
`frame_timestamp_gap` and `frame_timestamp_gap_ratio`. If the median source
interval is already larger than that threshold, the timestamps are too sparse to
distinguish sampling from drops, so the item is `unavailable`, not a false
dropping.

### Repeated frames and freeze precedence

Consecutive sampled frames whose similarity is at or above
`repeated_frame_similarity` form a run. A run shorter than
`repeated_frame_min_run` is ignored. A run produces
`video_repeated_frames` only when at least one frame outside the run exists and
the change between the frames surrounding the run exceeds
`repeated_frame_motion_delta`. Without that external motion the result is
`indeterminate`, so a genuinely static scene is not reported as a repeated-frame
defect.

If the run overlaps a visual-quality freeze run, the repeated-frame finding is
suppressed: the defect is published as `freeze` only. `freeze` requires the
configured MSE threshold, minimum run and episode motion.

### Sampling limits

- `min_sampling_fps`, when set, makes repetition `unavailable` below that rate.
- Missing frame timestamps make both gap and repetition `unavailable`; the speed
  item can still run from the independent timebase and container span.
- `coverage.sampling_rate` records the rate used, and the coverage object is
  present for every `unavailable` outcome.
- The detector never claims dense optical flow. Frame-content motion is a
  downsampled MAD proxy.

## Signal integrity checks

Entry point: `evaluate_signal_integrity_check(profile, series)`.

Each `SignalSeries` carries a configured `path`, strictly increasing
`timestamps`, one tuple of components per sample and, for metadata checks, the
declared `unit`, `axis` and `extrinsic`. Rules come from
`FieldRuleProfile.signals`.

- **Addressing** (`select_components`): a rule with `indices` selects exactly
  those components. A vector sample without indices is `unavailable`; dimension
  semantics are never inferred from the field name or array position.
- **Pose jump** (`action_jump`): the step at frame `i` is the largest Euclidean
  change to any sample within the last `step_window_frames` frames. A step
  strictly above `step_threshold` is a breach. Consecutive breached frames merge
  into one finding whose interval covers the compared frames, and whose
  `pose_step` measurement carries the largest step and the threshold.
- **Frozen gripper** (`gripper_frozen`): a gripper rule must name a
  `command_path` that is declared as a `gripper_command` signal. Each command
  change of at least `command_delta` is a requested change. If the gripper then
  stays within `position_tolerance` for at least `freeze_duration_seconds`, the
  finding names the gripper path, the command reference, the frozen duration,
  the tolerance and the affected interval.
- A gripper that responds to the command is `passed`. A stationary gripper with
  no command series, no command change, or an observation window shorter than
  `freeze_duration_seconds` is `indeterminate`; the check never asserts a frozen
  gripper without command evidence. A moving gripper with no command change
  cannot be frozen and is `passed`.
- Missing samples are `unavailable`; an absent `signals` section, or a section
  with only `gripper_command` rules, is `unconfigured`. `coverage` counts the
  pose and gripper rules, and a rule whose command evidence is missing is not
  counted as fully evaluated.

## Field metadata checks

Entry point:
`evaluate_field_metadata_check(profile, signals, snapshot_store=...)`.

Rules come from `FieldRuleProfile.metadata` and compare declarations and samples
for the same path:

- `expected_unit` and `expected_axis` are exact textual comparisons. A differing
  declaration emits `field_unit_mismatch` or `field_axis_mismatch`.
- `extrinsic.expected` compares each declared key within `extrinsic.tolerance`;
  a value outside the tolerance or a missing key emits `extrinsic_mismatch`.
- `required_declarations` (`unit`, `axis`, `extrinsic`) emit
  `field_metadata_missing` when the source omits the declaration. A present
  declaration with no expected value produces no mismatch.
- `range` is inclusive. Values outside it emit `extreme_value`; contiguous
  violating samples merge into one finding with the furthest value, its sample
  index and timestamp, and `field_value`, `range_min` and `range_max`
  measurements. A vector range without `indices` is `unavailable`.
- Fields without a rule stay unchecked: they are counted in
  `coverage.detail.unchecked_fields`, named in `limitations`, and never reported
  as validated.

Every textual finding is persisted as a content-addressed declaration snapshot
before publication and cited by an `artifact` evidence item. The snapshot holds
the profile identity, path, expected rule, observed declaration and summary.
Snapshots are written atomically and verified on read; a missing store, an
unwritable store or a reference that does not match its content makes the whole
check `unavailable` and publishes no finding. Unit, axis, extrinsic and missing
findings target the `metadata_completeness` stage; range violations target
`extreme_value`. Signal findings target `sudden_change`.

## Instruction consistency checks

Entry point:
`evaluate_instruction_consistency_check(profile, episodes, snapshot_store=...)`.

Each `InstructionEpisode` carries its id, its instruction declarations and the
dataset or project `language` and `task_type`. A declaration carries `text`, a
`reference` and optional per-instruction `language`/`task_type` that fall back to
the episode declaration. Language and task type are never inferred from the
text; only declared metadata is compared.

- **Rule matching** is exact on normalized text (whitespace collapsed,
  case-folded). `InstructionRuleProfile` already forbids one form from belonging
  to two rules, so a text matches at most one rule.
- **Language** (`instruction_language_mismatch`) compares the declared tag with
  the matched rule after lower-casing and mapping `_` to `-`. A bare primary tag
  matches its regional variants (`en` with `en-US`); two different regions of the
  same primary (`zh-CN` and `zh-TW`) do not match.
- **Task type** (`instruction_task_mismatch`) compares the declared type with
  the rule case-insensitively.
- **Conflict** (`instruction_conflict`) requires two instructions in one episode
  that match two different rule ids listed in `incompatible_pairs`. Each
  incompatible pair produces at most one finding per episode, citing both
  instruction references.
- An absent declaration, or an instruction with no matching rule, is
  `indeterminate`; it never produces a mismatch. An episode without instructions
  is `unavailable`; an absent `instructions` section is `unconfigured`.
  `coverage` counts episodes and an episode is only `passed` when every
  instruction matched a rule and every declaration was present and compatible.
- Findings cite a declaration snapshot holding the profile identity, expected
  rule, observed declarations, instruction references and source texts. Unit,
  task and conflict findings target the `metadata_completeness` stage.

## Field-rule profile example

The example below exercises all five sections and links the profile to the shared
field dictionary fixture `contracts/field-dictionary/v1/fixtures/field_dictionary_valid_complete.json`.
The test `tests/quality/test_field_rules.py::test_documented_profile_examples_validate`
extracts every `json` block from this document and validates it with
`FieldRuleProfile`, so the example cannot drift from the schema. The same test module
checks that the documented `dictionary_digest` matches the complete fixture's content
digest. Legacy profiles without the dictionary triple keep their original digest;
new results display both `profile_id`/`profile_version`/`profile_digest` and the
dictionary identity attached to the profile.

```json
{
    "profile_id": "example-project",
    "version": "2026-12-14",
    "dictionary_id": "rds-canonical-fields",
    "dictionary_version": "1.0.0",
    "dictionary_digest": "a80047e92216a9d7bc09add5818544b1fe51d733e2a25533abc5d653d924c1d1",
    "cameras": {
        "primary_camera": "observation.images.front",
        "cameras": {
            "observation.images.front": { "reference_frame": 0 },
            "observation.images.left": { "semantic_anchor": "left-wrist" }
        },
        "similarity_threshold": 0.85,
        "ambiguity_margin": 0.05,
        "min_covarying_samples": 3,
        "min_covariation_correlation": 0.6,
        "motion_similarity_delta": 0.002
    },
    "timing": {
        "reference_timebase": "state_action_timestamps",
        "speed_ratio_tolerance": 0.05,
        "dropped_frame_gap_multiple": 2.0,
        "repeated_frame_similarity": 0.99,
        "repeated_frame_min_run": 2,
        "repeated_frame_motion_delta": 0.002,
        "expected_frame_interval_seconds": 0.033333,
        "min_sampling_fps": 2.0,
        "motion_estimator": "mean_absolute_difference"
    },
    "signals": [
        {
            "path": "observation.state",
            "indices": [0, 1, 2],
            "semantics": "pose",
            "step_threshold": 0.5,
            "step_window_frames": 2
        },
        {
            "path": "observation.state",
            "indices": [6],
            "semantics": "gripper",
            "position_tolerance": 0.001,
            "freeze_duration_seconds": 0.5,
            "command_path": "action",
            "command_indices": [6],
            "command_delta": 0.5
        },
        {
            "path": "action",
            "indices": [6],
            "semantics": "gripper_command"
        }
    ],
    "metadata": [
        {
            "path": "observation.state",
            "indices": [0],
            "camera": "observation.images.front",
            "expected_unit": "m",
            "range": { "min": -1.0, "max": 1.0 },
            "expected_axis": "z",
            "required_declarations": ["unit", "axis"]
        },
        {
            "path": "observation.images.front",
            "extrinsic": {
                "expected": { "tx": 0.0, "ty": 0.0, "tz": 1.2 },
                "tolerance": 0.001,
                "required": true
            }
        }
    ],
    "instructions": {
        "rules": [
            {
                "id": "pick",
                "language": "en",
                "task_type": "pick",
                "forms": ["pick up the cup"]
            },
            {
                "id": "place",
                "language": "en",
                "task_type": "place",
                "forms": ["place the cup"]
            }
        ],
        "incompatible_pairs": [["pick", "place"]]
    }
}
```

## Reproduce the checks

From `robot-data-studio/`:

```bash
PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python -m pytest tests/quality/test_camera_stream.py -q
# 21 passed

PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python -m pytest tests/quality/test_video_timing.py -q
# 18 passed

PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python -m pytest tests/quality/test_signal_integrity.py -q
# 63 passed

PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python -m pytest tests/quality/test_field_metadata.py -q
# 27 passed

PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python -m pytest tests/quality/test_instruction_consistency.py -q
# 46 passed
```

The timing suite covers 1.2x, 1.5x and 2x speed changes, dropped frames, repeated
frames, static scenes, boundary runs, freeze precedence, missing frame
timestamps, a video-derived timebase, mismatched timebase configuration and
low-sampling unavailability. The signal suite covers 20 injected pose jumps and
20 injected frozen grippers, vector indices, missing command evidence, short
observations and mixed outcomes. The metadata suite covers each finding class,
inclusive range boundaries, multi-component ranges, unchecked fields,
content-addressed snapshots and snapshot failures. The instruction suite covers
10 language mismatches, 10 task-type mismatches, 10 conflict cases, declared
metadata fallback, language-tag normalization and missing-store failures. These
are constructed fixtures; their results are not production accuracy or
conformity with the eight-dimension quality standard.

## Acceptance corpus and report

`tests/acceptance/fixtures/quality_checks_manifest.json` is the versioned
manifest for the constructed acceptance corpus: 310 injected fixtures across the
eighteen defect classes of the specification table plus 60 shared clean-control
episodes. Each entry records the generator name, version and seed, its injection
recipe and parameters, the input content hash, the resolved profile identity and
the expected code with its camera, signal or interval. Episode payloads are not
committed; the tests rebuild every fixture from the manifest and verify the hash.

```bash
cd robot-data-studio
PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python scripts/generate_quality_fixtures.py
PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python scripts/generate_quality_acceptance_report.py
PYTHONPYCACHEPREFIX=/tmp/rds_pycache ../.venv/bin/python -m pytest tests/acceptance -q
```

`docs/DETERMINISTIC_CHECKS_ACCEPTANCE.md` reports per-target recall,
clean-control false positives and every unverified target with its reason.

The service path now resolves observed declarations from two sources:
`DatasetMetadata.features[path]` may carry `unit`, `axis` and `extrinsic`, and
a dataset-scope `notes.json` sidecar may carry `instruction_language`,
`instruction_task_type`, `signals` and `cameras`. Sidecar entries override
metadata features. Invalid declarations are discarded without falling back to
a guessed value, and missing declarations still produce `indeterminate` or
`field_metadata_missing`. Camera declarations may supply `reference_frame` or
`semantic_anchor`; front/back semantic orientation still needs an independent
truth source and is not inferred.
