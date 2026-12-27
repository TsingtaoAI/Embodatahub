# Candidate sample inventory

Inventory observed on 2026-12-27. Machine-readable paths, byte sizes, and
SHA-256 values are in [`candidate-sample-inventory.json`](candidate-sample-inventory.json).
The local files are present, but no candidate is confirmed for formal acceptance
use: source-to-file mapping, licensing/consent, and scope approval remain
unconfirmed. Hashes establish file identity only.

| Candidate | Local observation | Source / license | Applicability |
| --- | --- | --- | --- |
| `droid_100` | 100 episodes and 32,212 frames in local `meta/info.json`; `robot_type` is `unknown`. | The upstream DROID guide documents a 100-episode debugging sample, but the local files are LeRobot v3 and have no conversion lineage. License mapping is unconfirmed. | `unconfirmed`; robot type and converted-file provenance need confirmation. |
| `robodojo_real` | One HDF5 file; no provenance sidecar. | The RoboDojo upstream page declares Apache-2.0, but this HDF5 file is not linked to a release/revision. | `unconfirmed`; provenance and scope are missing. |
| `robodojo_official_lerobot` | Local metadata reports 3,500 episodes and 1,856,102 frames, but the directory has eight physical files, including only three video files. | The public RoboDojo page includes LeRobot releases and declares Apache-2.0; local `meta/source.json` and revision mapping are absent. | `unconfirmed`; completeness and release mapping are unresolved. |
| `rosbag2-samples/mr-radio` | DB3, `metadata.yaml`, and a large `mr_radio_dataset.tar.gz.parallel` file. | No local source or license record. | `unconfirmed`. |
| `rosbag2-samples/lidar` | One DB3 file without adjacent `metadata.yaml`. | No local source or license record. | `unconfirmed`; bag metadata and check scope are missing. |
| `rosbag2-samples/racecar` | DB3 and `metadata.yaml`; two local run `checks.json` files and `filter_summary.json` report checks as `unconfigured`. | No local source or license record. | `unconfirmed`; unconfigured checks cannot count as passing. The task notes a `video_missing` aggregate/episode contradiction, but its original report is not present here and the available racecar checks contain no such event. |
| `video-quality-samples` | Five video files; no sidecar metadata, source record, license, or consent record. | Unconfirmed. | `unconfirmed`; metadata and rights evidence are missing. |

The [upstream DROID guide](https://github.com/droid-dataset/droid/blob/main/docs/the-droid-dataset.md)
is linked for source identification only; it does not confirm that the local
LeRobot files were converted from that sample. The
[RoboDojo dataset page](https://huggingface.co/datasets/RoboDojo-Benchmark/RoboDojo)
declares Apache-2.0 and lists real and LeRobot data, but does not establish that
the files in this workspace came from a particular revision.

Validate the inventory from the repository root:

```bash
python3 robot-data-studio/scripts/validate_candidate_samples.py
```

The validator checks that every recorded path exists and that its byte size and
SHA-256 match. It does not promote any candidate from `unconfirmed`.
