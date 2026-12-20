import io
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import yaml
from robot_data_studio.formats.rosbag2_reader import (
    NotRosbag2Profile,
    Rosbag2DatasetAdapter,
    Rosbag2FieldMapping,
    load_rosbag2_field_mapping,
    save_rosbag2_field_mapping,
)

pytest.importorskip("mcap_ros2")

from mcap_ros2._cdr import CdrWriter

JOINT_STATE_TOPIC = "/joint_states"
JOINT_STATE_TYPE = "sensor_msgs/msg/JointState"
TWIST_TOPIC = "/arm_controller/command"
TWIST_TYPE = "geometry_msgs/msg/Twist"
IMU_TOPIC = "/device_0/sensor_2/Gyro_0/imu/data"
IMU_TYPE = "sensor_msgs/msg/Imu"
ODOM_TOPIC = "/odom"
ODOM_TYPE = "nav_msgs/msg/Odometry"

JOINT_STATE_DEF = """std_msgs/Header header
string[] name
float64[] position
float64[] velocity
float64[] effort

================================================================================
MSG: std_msgs/Header
builtin_interfaces/Time stamp
string frame_id

================================================================================
MSG: builtin_interfaces/Time
int32 sec
uint32 nanosec
"""


def imu_payload(
    *,
    orientation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
    angular: tuple[float, float, float] = (0.0, 0.0, 0.0),
    linear: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    writer.write_int32(0)
    writer.write_uint32(0)
    writer.write_string("imu")
    for value in orientation:
        writer.write_float64(value)
    writer.write_float64_array([0.0] * 9)
    for value in angular:
        writer.write_float64(value)
    writer.write_float64_array([0.0] * 9)
    for value in linear:
        writer.write_float64(value)
    writer.write_float64_array([0.0] * 9)
    return out.getvalue()


def odometry_payload(
    *,
    position: tuple[float, float, float] = (0.0, 0.0, 0.0),
    linear: tuple[float, float, float] = (0.0, 0.0, 0.0),
    angular: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    writer.write_int32(0)
    writer.write_uint32(0)
    writer.write_string("map")
    writer.write_string("base_link")
    for value in position:
        writer.write_float64(value)
    writer.write_float64_array([0.1, 0.2, 0.3, 0.4])
    writer.write_float64_array([0.0] * 36)
    for value in linear:
        writer.write_float64(value)
    for value in angular:
        writer.write_float64(value)
    writer.write_float64_array([0.0] * 36)
    return out.getvalue()


def imu_series(
    frames: int, *, start_ns: int = 1_000_000_000, period_ns: int = 100_000_000
) -> list[tuple[int, bytes]]:
    return [
        (
            start_ns + index * period_ns,
            imu_payload(
                angular=(float(index), float(index) * 2, 0.0),
                linear=(0.0, 0.0, float(index)),
            ),
        )
        for index in range(frames)
    ]


def joint_state_payload(positions: list[float]) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    writer.write_int32(0)
    writer.write_uint32(0)
    writer.write_string("base")
    names = [f"j{index}" for index in range(len(positions))]
    writer.write_uint32(len(names))
    writer.write_string_array(names)
    writer.write_uint32(len(positions))
    writer.write_float64_array(positions)
    writer.write_uint32(0)
    writer.write_uint32(0)
    return out.getvalue()


def twist_payload(x: float, y: float) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    for value in (x, y, 0.0, 0.0, 0.0, 0.0):
        writer.write_float64(value)
    return out.getvalue()


def multi_array_payload(values: list[float]) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    writer.write_uint32(0)
    writer.write_uint32(0)
    writer.write_uint32(len(values))
    writer.write_float64_array(values)
    return out.getvalue()


def write_bag(
    path: Path,
    *,
    topics: list[tuple[str, str]],
    series: dict[str, list[tuple[int, bytes]]] | None = None,
    message_definitions: list[tuple[str, str, str]] | None = None,
    schemas: list[tuple[str, str | bytes]] | None = None,
    serialization_formats: dict[str, str | None] | None = None,
    include_serialization_column: bool = True,
    compression_value: str | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        serialization_column = (
            ", serialization_format TEXT NOT NULL" if include_serialization_column else ""
        )
        connection.execute(
            f"CREATE TABLE topics (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            f"type TEXT NOT NULL{serialization_column})"
        )
        compression_column = ", compression TEXT" if compression_value is not None else ""
        connection.execute(
            f"CREATE TABLE messages (id INTEGER PRIMARY KEY, topic_id INTEGER NOT NULL, "
            f"timestamp INTEGER NOT NULL, data BLOB NOT NULL{compression_column})"
        )
        if message_definitions is not None:
            connection.execute(
                "CREATE TABLE message_definitions (id INTEGER PRIMARY KEY, topic_id INTEGER "
                "NOT NULL, encoding TEXT NOT NULL, encoded_message_definition TEXT NOT NULL)"
            )
        if schemas is not None:
            connection.execute("CREATE TABLE schemas (name TEXT, data)")
        topic_ids: dict[str, int] = {}
        for index, (name, type_name) in enumerate(topics, start=1):
            topic_ids[name] = index
            if include_serialization_column:
                serialization = (
                    serialization_formats.get(name, "cdr")
                    if serialization_formats is not None
                    else "cdr"
                )
                connection.execute(
                    "INSERT INTO topics (id, name, type, serialization_format) "
                    "VALUES (?, ?, ?, ?)",
                    (index, name, type_name, serialization),
                )
            else:
                connection.execute(
                    "INSERT INTO topics (id, name, type) VALUES (?, ?, ?)",
                    (index, name, type_name),
                )
        for topic_name, messages in (series or {}).items():
            for timestamp, payload in messages:
                if compression_value is None:
                    connection.execute(
                        "INSERT INTO messages (topic_id, timestamp, data) VALUES (?, ?, ?)",
                        (topic_ids[topic_name], timestamp, payload),
                    )
                else:
                    connection.execute(
                        "INSERT INTO messages (topic_id, timestamp, data, compression) "
                        "VALUES (?, ?, ?, ?)",
                        (topic_ids[topic_name], timestamp, payload, compression_value),
                    )
        for topic_name, encoding, definition in message_definitions or []:
            connection.execute(
                "INSERT INTO message_definitions "
                "(topic_id, encoding, encoded_message_definition) VALUES (?, ?, ?)",
                (topic_ids[topic_name], encoding, definition),
            )
        for name, data in schemas or []:
            connection.execute("INSERT INTO schemas (name, data) VALUES (?, ?)", (name, data))
        connection.commit()
    finally:
        connection.close()
    return path


def joint_series(
    frames: int,
    *,
    start_ns: int = 1_000_000_000,
    period_ns: int = 100_000_000,
    offset: int = 0,
) -> list[tuple[int, bytes]]:
    return [
        (
            start_ns + index * period_ns,
            joint_state_payload([float(index + offset), float(index + offset) * 2]),
        )
        for index in range(frames)
    ]


def write_metadata(
    bag_dir: Path,
    *,
    relative_file_paths: list[str],
    topics: list[dict[str, Any]],
    **overrides: Any,
) -> Path:
    info: dict[str, Any] = {
        "version": 5,
        "storage_identifier": "sqlite3",
        "duration": {"nanoseconds": 700_000_000},
        "starting_time": {"nanoseconds_since_epoch": 1_000_000_000},
        "message_count": 8,
        "topics_with_message_count": [
            {
                "topic_metadata": {
                    "name": topic["name"],
                    "type": topic["type"],
                    "serialization_format": "cdr",
                },
                "message_count": topic.get("message_count", 8),
            }
            for topic in topics
        ],
        "compression_format": "",
        "compression_mode": "",
        "relative_file_paths": relative_file_paths,
    }
    info.update(overrides)
    path = bag_dir / "metadata.yaml"
    path.write_text(
        yaml.safe_dump({"rosbag2_bagfile_information": info}, sort_keys=False),
        encoding="utf-8",
    )
    return path


def write_split_bag(bag_dir: Path, *, declared_topics: list[dict[str, Any]] | None = None):
    topics = [(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)]
    write_bag(
        bag_dir / "bag_0.db3",
        topics=topics,
        series={JOINT_STATE_TOPIC: joint_series(4, start_ns=1_000_000_000, offset=0)},
    )
    write_bag(
        bag_dir / "bag_1.db3",
        topics=topics,
        series={JOINT_STATE_TOPIC: joint_series(4, start_ns=1_400_000_000, offset=4)},
    )
    write_metadata(
        bag_dir,
        relative_file_paths=["bag_0.db3", "bag_1.db3"],
        topics=declared_topics
        if declared_topics is not None
        else [{"name": JOINT_STATE_TOPIC, "type": JOINT_STATE_TYPE, "message_count": 8}],
    )
    return bag_dir


def test_single_bag_reads_as_one_episode_with_resampled_frames(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE), (TWIST_TOPIC, TWIST_TYPE)],
        series={
            JOINT_STATE_TOPIC: joint_series(10),
            TWIST_TOPIC: [
                (1_000_000_000 + index * 100_000_000, twist_payload(float(index), -float(index)))
                for index in range(10)
            ],
        },
    )
    adapter = Rosbag2DatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.format == "rosbag2_sqlite"
    assert metadata.version == "rosbag2"
    assert metadata.fps == 10.0
    assert metadata.total_episodes == 1
    assert metadata.total_frames == 10
    assert metadata.video_keys == []
    assert metadata.scalar_keys == ["observation.state", "action"]
    assert metadata.features["observation.state"]["topic"] == JOINT_STATE_TOPIC
    assert metadata.features["action"]["schema"] == TWIST_TYPE
    rosbag_meta = metadata.features["rosbag2.metadata"]
    assert rosbag_meta["storage_identifier"] == "sqlite3"
    assert rosbag_meta["episodes"][0]["message_count"] == 20

    episodes = adapter.list_episodes()
    assert len(episodes) == 1
    assert episodes[0].length == 10
    assert episodes[0].duration_seconds == 1.0
    assert episodes[0].data_file == str(bag)
    assert adapter.episode(0) == episodes[0]

    frames = adapter.read_episode_frames(0)
    assert len(frames) == 10
    assert frames[0].timestamp == 0.0
    assert frames[3].timestamp == 0.3
    assert frames[3].observation_state == [3.0, 6.0]
    assert frames[3].action[:2] == [3.0, -3.0]
    assert len(frames[3].action) == 6

    with pytest.raises(KeyError):
        adapter.episode(5)
    with pytest.raises(KeyError):
        adapter.read_episode_frames(5)


def test_action_falls_back_to_the_state_topic(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(4)},
    )
    adapter = Rosbag2DatasetAdapter(bag)

    frames = adapter.read_episode_frames(0)
    assert len(frames) == 4
    assert frames[2].action == frames[2].observation_state == [2.0, 4.0]
    assert adapter.metadata().features["action"]["topic"] == JOINT_STATE_TOPIC


def test_imu_only_bag_exposes_sensor_observations_without_fabricating_action(
    tmp_path: Path,
) -> None:
    bag = write_bag(
        tmp_path / "imu_only.db3",
        topics=[(IMU_TOPIC, IMU_TYPE)],
        series={IMU_TOPIC: imu_series(6)},
    )
    adapter = Rosbag2DatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.scalar_keys == []
    semantics = metadata.features["rosbag2.signal_semantics"]
    assert semantics["resolved_mode"] == "observation_only"
    assert semantics["action_topic"] is None
    assert semantics["action_source"] == "none"
    sensor = metadata.features["rosbag2.sensor_observations"]
    assert sensor["topic"] == IMU_TOPIC
    assert sensor["shape"] == [10]
    assert sensor["components"][:4] == [
        "orientation.x",
        "orientation.y",
        "orientation.z",
        "orientation.w",
    ]
    assert sensor["components"][4:] == [
        "angular_velocity.x",
        "angular_velocity.y",
        "angular_velocity.z",
        "linear_acceleration.x",
        "linear_acceleration.y",
        "linear_acceleration.z",
    ]
    assert "observation.state" not in metadata.features
    assert "action" not in metadata.features

    frames = adapter.read_episode_frames(0)
    assert len(frames) == 6
    assert frames[2].observation_state == []
    assert frames[2].action == []
    assert frames[2].sensor_observations[IMU_TOPIC][4:7] == [2.0, 4.0, 0.0]


def test_odometry_only_bag_decodes_full_kinematic_vector(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "odom_only.db3",
        topics=[(ODOM_TOPIC, ODOM_TYPE)],
        series={
            ODOM_TOPIC: [
                (
                    1_000_000_000 + index * 100_000_000,
                    odometry_payload(
                        position=(float(index), 0.0, 0.0),
                        linear=(float(index) * 2, 0.0, 0.0),
                    ),
                )
                for index in range(4)
            ]
        },
    )
    adapter = Rosbag2DatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.scalar_keys == []
    assert metadata.features["rosbag2.signal_semantics"]["resolved_mode"] == "observation_only"
    sensor = metadata.features["rosbag2.sensor_observations"]
    assert sensor["shape"] == [13]
    assert sensor["components"][0] == "pose.pose.position.x"
    assert sensor["components"][-1] == "twist.twist.angular.z"

    frames = adapter.read_episode_frames(0)
    vector = frames[2].sensor_observations[ODOM_TOPIC]
    assert vector[:3] == [2.0, 0.0, 0.0]
    assert vector[7:10] == [4.0, 0.0, 0.0]


def test_explicit_signal_mode_overrides_schema_inference(tmp_path: Path) -> None:
    imu_bag = write_bag(
        tmp_path / "imu_as_state.db3",
        topics=[(IMU_TOPIC, IMU_TYPE)],
        series={IMU_TOPIC: imu_series(3)},
    )
    save_rosbag2_field_mapping(
        imu_bag, Rosbag2FieldMapping(state_topic=IMU_TOPIC, signal_mode="state_action")
    )
    adapter = Rosbag2DatasetAdapter(imu_bag)

    assert adapter.metadata().scalar_keys == ["observation.state", "action"]
    assert adapter.metadata().features["rosbag2.signal_semantics"]["resolved_mode"] == (
        "state_action"
    )
    frames = adapter.read_episode_frames(0)
    assert frames[1].action == frames[1].observation_state
    assert frames[1].sensor_observations == {}

    joint_bag = write_bag(
        tmp_path / "joint_as_sensor.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(3)},
    )
    save_rosbag2_field_mapping(
        joint_bag,
        Rosbag2FieldMapping(
            state_topic=JOINT_STATE_TOPIC, signal_mode="observation_only"
        ),
    )
    joint_adapter = Rosbag2DatasetAdapter(joint_bag)
    assert joint_adapter.metadata().scalar_keys == []
    joint_frames = joint_adapter.read_episode_frames(0)
    assert joint_frames[1].observation_state == []
    assert joint_frames[1].action == []
    assert joint_frames[1].sensor_observations[JOINT_STATE_TOPIC] == [1.0, 2.0]


def test_mixed_bag_prefers_joint_state_unless_observation_only_is_explicit(
    tmp_path: Path,
) -> None:
    bag = write_bag(
        tmp_path / "mixed.db3",
        topics=[(IMU_TOPIC, IMU_TYPE), (JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={IMU_TOPIC: imu_series(3), JOINT_STATE_TOPIC: joint_series(3)},
    )
    adapter = Rosbag2DatasetAdapter(bag)

    semantics = adapter.metadata().features["rosbag2.signal_semantics"]
    assert semantics["state_topic"] == JOINT_STATE_TOPIC
    assert semantics["resolved_mode"] == "state_action"
    frames = adapter.read_episode_frames(0)
    assert frames[1].observation_state == [1.0, 2.0]
    assert frames[1].action == [1.0, 2.0]
    assert frames[1].sensor_observations == {}

    save_rosbag2_field_mapping(
        bag, Rosbag2FieldMapping(signal_mode="observation_only")
    )
    sensor_adapter = Rosbag2DatasetAdapter(bag)
    sensor_semantics = sensor_adapter.metadata().features["rosbag2.signal_semantics"]
    assert sensor_semantics["state_topic"] == IMU_TOPIC
    assert sensor_semantics["resolved_mode"] == "observation_only"
    assert sensor_adapter.read_episode_frames(0)[1].sensor_observations[IMU_TOPIC]


def test_action_topic_conflicts_with_observation_only_mode(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "conflict.db3",
        topics=[(IMU_TOPIC, IMU_TYPE), (TWIST_TOPIC, TWIST_TYPE)],
        series={IMU_TOPIC: imu_series(3)},
    )
    save_rosbag2_field_mapping(
        bag,
        Rosbag2FieldMapping(
            state_topic=IMU_TOPIC,
            action_topic=TWIST_TOPIC,
            signal_mode="observation_only",
        ),
    )

    with pytest.raises(NotRosbag2Profile, match="action_topic"):
        Rosbag2DatasetAdapter(bag)


def test_topics_are_matched_by_name_hints(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[
            ("/odom/feedback", JOINT_STATE_TYPE),
            ("/arm/command", "geometry_msgs/msg/Twist"),
        ],
        series={
            "/odom/feedback": joint_series(3),
            "/arm/command": [
                (1_000_000_000 + index * 100_000_000, twist_payload(float(index), 0.0))
                for index in range(3)
            ],
        },
    )
    frames = Rosbag2DatasetAdapter(bag).read_episode_frames(0)

    assert frames[1].observation_state == [1.0, 2.0]
    assert frames[1].action[0] == 1.0


def test_sidecar_overrides_topics_fps_and_robot_type(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[
            ("/weird/telemetry", JOINT_STATE_TYPE),
            ("/weird/drive", "geometry_msgs/msg/Twist"),
        ],
        series={
            "/weird/telemetry": joint_series(5, period_ns=50_000_000),
            "/weird/drive": [
                (1_000_000_000 + index * 50_000_000, twist_payload(float(index), 0.0))
                for index in range(5)
            ],
        },
    )
    original = bag.read_bytes()
    mapping = Rosbag2FieldMapping(
        state_topic="/weird/telemetry",
        action_topic="/weird/drive",
        fps=10.0,
        robot_type="lite6",
        max_frames=3,
    )
    saved = save_rosbag2_field_mapping(bag, mapping)

    assert saved == bag.with_name(f"{bag.name}.rosbag2_fieldmap.json")
    assert saved.parent == bag.parent
    assert load_rosbag2_field_mapping(bag) == mapping
    adapter = Rosbag2DatasetAdapter(bag)
    assert adapter.metadata().fps == 10.0
    assert adapter.metadata().robot_type == "lite6"
    assert bag.read_bytes() == original
    assert len(adapter.read_episode_frames(0)) == 3


def test_sidecar_pointing_at_a_missing_topic_fails_loudly(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(3)},
    )
    save_rosbag2_field_mapping(bag, Rosbag2FieldMapping(state_topic="/typo/state"))

    with pytest.raises(NotRosbag2Profile, match="/typo/state"):
        Rosbag2DatasetAdapter(bag)


def test_directory_of_loose_bags_yields_one_episode_per_file(tmp_path: Path) -> None:
    for name, frames in (("run_10.db3", 4), ("run_2.db3", 7)):
        write_bag(
            tmp_path / name,
            topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
            series={JOINT_STATE_TOPIC: joint_series(frames)},
        )
    adapter = Rosbag2DatasetAdapter(tmp_path)

    episodes = adapter.list_episodes()
    assert [Path(item.data_file).name for item in episodes] == ["run_2.db3", "run_10.db3"]
    assert [item.length for item in episodes] == [7, 4]
    assert adapter.metadata().total_episodes == 2
    assert adapter.metadata().total_frames == 11


def test_multiple_bag_directories_yield_ordered_episodes(tmp_path: Path) -> None:
    for name, frames in (("bag_b", 3), ("bag_a", 5)):
        bag_dir = tmp_path / name
        write_bag(
            bag_dir / "seg_0.db3",
            topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
            series={JOINT_STATE_TOPIC: joint_series(frames)},
        )
        write_metadata(
            bag_dir,
            relative_file_paths=["seg_0.db3"],
            topics=[
                {
                    "name": JOINT_STATE_TOPIC,
                    "type": JOINT_STATE_TYPE,
                    "message_count": frames,
                }
            ],
        )
    adapter = Rosbag2DatasetAdapter(tmp_path)

    episodes = adapter.list_episodes()
    assert [Path(item.data_file).parent.name for item in episodes] == ["bag_a", "bag_b"]
    assert [item.length for item in episodes] == [5, 3]
    assert adapter.metadata().total_episodes == 2


def test_non_overlapping_topic_intervals_fall_back_to_union(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "staggered.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE), (TWIST_TOPIC, TWIST_TYPE)],
        series={
            JOINT_STATE_TOPIC: [
                (1_000_000_000, joint_state_payload([0.0])),
                (1_200_000_000, joint_state_payload([1.0])),
            ],
            TWIST_TOPIC: [
                (1_300_000_000, twist_payload(2.0, 0.0)),
                (1_500_000_000, twist_payload(3.0, 0.0)),
            ],
        },
    )
    frames = Rosbag2DatasetAdapter(bag).read_episode_frames(0)

    assert len(frames) == 2
    assert frames[0].action[0] == 2.0
    assert frames[1].action[0] == 3.0


def test_float_multi_array_action_decodes_data(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "array_action.db3",
        topics=[
            (JOINT_STATE_TOPIC, JOINT_STATE_TYPE),
            ("/cmd_array", "std_msgs/msg/Float64MultiArray"),
        ],
        series={
            JOINT_STATE_TOPIC: joint_series(3),
            "/cmd_array": [
                (1_000_000_000 + index * 100_000_000, multi_array_payload([index, index + 1.0]))
                for index in range(3)
            ],
        },
    )
    frames = Rosbag2DatasetAdapter(bag).read_episode_frames(0)
    assert frames[2].action == [2.0, 3.0]


@pytest.mark.parametrize(
    "type_name",
    [
        "sensor_msgs/msg/JointState",
        "trajectory_msgs/msg/JointTrajectory",
        "geometry_msgs/msg/Twist",
        "std_msgs/msg/Float64MultiArray",
        "std_msgs/msg/Float32MultiArray",
        "sensor_msgs/msg/Imu",
        "nav_msgs/msg/Odometry",
    ],
)
def test_builtin_standard_definitions_build_decoders(tmp_path: Path, type_name: str) -> None:
    bag = write_bag(
        tmp_path / "builtin.db3",
        topics=[("/joint_states", type_name)],
        series={"/joint_states": [(1_000_000_000, b"\x00")]},
    )
    metadata = Rosbag2DatasetAdapter(bag).metadata()
    assert metadata.total_episodes == 1


def test_metadata_yaml_split_segments_form_one_episode(tmp_path: Path) -> None:
    bag_dir = write_split_bag(tmp_path / "split_bag")
    adapter = Rosbag2DatasetAdapter(bag_dir)

    episodes = adapter.list_episodes()
    assert len(episodes) == 1
    assert episodes[0].length == 8
    assert adapter.metadata().total_frames == 8
    metadata_feature = adapter.metadata().features["rosbag2.metadata"]["episodes"][0]
    assert metadata_feature["version"] == 5
    assert metadata_feature["message_count"] == 8
    assert metadata_feature["declared_duration_ns"] == 700_000_000
    assert len(metadata_feature["segments"]) == 2
    assert metadata_feature["topics"][0]["declared_message_count"] == 8

    frames = adapter.read_episode_frames(0)
    assert len(frames) == 8
    assert frames[0].observation_state == [0.0, 0.0]
    assert frames[7].observation_state == [7.0, 14.0]
    assert frames[7].timestamp == 0.7


def test_metadata_extra_sqlite_topics_are_tolerated_and_images_not_decoded(
    tmp_path: Path,
) -> None:
    bag_dir = tmp_path / "bag"
    image_topic = "/camera/image"
    topics = [(JOINT_STATE_TOPIC, JOINT_STATE_TYPE), (image_topic, "sensor_msgs/msg/Image")]
    write_bag(
        bag_dir / "bag_0.db3",
        topics=topics,
        series={
            JOINT_STATE_TOPIC: joint_series(4),
            image_topic: [(1_000_000_000, b"\x00\x01not-cdr-image-bytes")],
        },
    )
    write_metadata(
        bag_dir,
        relative_file_paths=["bag_0.db3"],
        topics=[{"name": JOINT_STATE_TOPIC, "type": JOINT_STATE_TYPE, "message_count": 4}],
    )
    adapter = Rosbag2DatasetAdapter(bag_dir)

    metadata = adapter.metadata()
    episode_meta = metadata.features["rosbag2.metadata"]["episodes"][0]
    assert [topic["name"] for topic in episode_meta["topics"]] == [image_topic, JOINT_STATE_TOPIC]
    assert metadata.features["rosbag2.images"]["topics"] == [image_topic]
    assert metadata.video_keys == []
    frames = adapter.read_episode_frames(0)
    assert len(frames) == 4


def test_metadata_consistency_failures(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    write_split_bag(
        missing,
        declared_topics=[{"name": "/absent", "type": JOINT_STATE_TYPE, "message_count": 1}],
    )
    with pytest.raises(NotRosbag2Profile, match="/absent"):
        Rosbag2DatasetAdapter(missing)

    mismatch = tmp_path / "mismatch"
    write_split_bag(
        mismatch,
        declared_topics=[{"name": JOINT_STATE_TOPIC, "type": TWIST_TYPE, "message_count": 8}],
    )
    with pytest.raises(NotRosbag2Profile, match="has type"):
        Rosbag2DatasetAdapter(mismatch)

    unlisted = tmp_path / "unlisted"
    write_split_bag(unlisted)
    (unlisted / "extra.db3").write_bytes(b"")
    with pytest.raises(NotRosbag2Profile, match="Unlisted .db3 segment"):
        Rosbag2DatasetAdapter(unlisted)

    escaped = tmp_path / "escaped"
    write_bag(
        escaped / "bag_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(4)},
    )
    write_metadata(
        escaped,
        relative_file_paths=["../outside.db3"],
        topics=[{"name": JOINT_STATE_TOPIC, "type": JOINT_STATE_TYPE, "message_count": 4}],
    )
    with pytest.raises(NotRosbag2Profile, match="escapes bag directory"):
        Rosbag2DatasetAdapter(escaped)


def test_malformed_or_unsupported_metadata_fails_loudly(tmp_path: Path) -> None:
    broken = write_split_bag(tmp_path / "broken")
    (broken / "metadata.yaml").write_text("{{{ not yaml", encoding="utf-8")
    assert Rosbag2DatasetAdapter.probe(broken) is True
    with pytest.raises(NotRosbag2Profile, match="Malformed rosbag2 metadata"):
        Rosbag2DatasetAdapter(broken)

    missing_root = write_split_bag(tmp_path / "missing_root")
    (missing_root / "metadata.yaml").write_text(
        yaml.safe_dump({"other": {}}), encoding="utf-8"
    )
    with pytest.raises(NotRosbag2Profile, match="Missing rosbag2_bagfile_information"):
        Rosbag2DatasetAdapter(missing_root)

    wrong_storage = write_split_bag(tmp_path / "wrong_storage")
    write_metadata(
        wrong_storage,
        relative_file_paths=["bag_0.db3", "bag_1.db3"],
        topics=[{"name": JOINT_STATE_TOPIC, "type": JOINT_STATE_TYPE, "message_count": 8}],
        storage_identifier="mcap",
    )
    with pytest.raises(NotRosbag2Profile, match="storage_identifier"):
        Rosbag2DatasetAdapter(wrong_storage)


def test_unsupported_compression_is_reported_explicitly(tmp_path: Path) -> None:
    metadata_compressed = write_split_bag(tmp_path / "meta_compressed")
    write_metadata(
        metadata_compressed,
        relative_file_paths=["bag_0.db3", "bag_1.db3"],
        topics=[{"name": JOINT_STATE_TOPIC, "type": JOINT_STATE_TYPE, "message_count": 8}],
        compression_format="zstd",
    )
    assert Rosbag2DatasetAdapter.probe(metadata_compressed) is True
    with pytest.raises(NotRosbag2Profile, match="compression_format"):
        Rosbag2DatasetAdapter(metadata_compressed)

    table_compressed = write_bag(
        tmp_path / "table_compressed.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(3)},
        compression_value="zstd",
    )
    assert Rosbag2DatasetAdapter.probe(table_compressed) is True
    with pytest.raises(NotRosbag2Profile, match="Unsupported rosbag2 message compression"):
        Rosbag2DatasetAdapter(table_compressed)

    none_compressed = write_bag(
        tmp_path / "none_compressed.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(3)},
        compression_value="none",
    )
    assert len(Rosbag2DatasetAdapter(none_compressed).read_episode_frames(0)) == 3

    standalone = tmp_path / "run.db3.zstd"
    standalone.write_bytes(b"compressed")
    assert Rosbag2DatasetAdapter.probe(standalone) is False
    with pytest.raises(NotRosbag2Profile, match="Compressed rosbag2 storage"):
        Rosbag2DatasetAdapter(standalone)

    compressed_dir = tmp_path / "compressed_dir"
    compressed_dir.mkdir()
    (compressed_dir / "run.db3.zstd").write_bytes(b"compressed")
    assert Rosbag2DatasetAdapter.probe(compressed_dir) is False
    with pytest.raises(NotRosbag2Profile, match="Compressed rosbag2 storage"):
        Rosbag2DatasetAdapter(compressed_dir)


def test_message_definitions_table_is_used_for_custom_schema(tmp_path: Path) -> None:
    custom_type = "custom_msgs/msg/JointState"
    bag = write_bag(
        tmp_path / "custom.db3",
        topics=[("/custom/state", custom_type)],
        series={"/custom/state": joint_series(3)},
        message_definitions=[("/custom/state", "ros2msg", JOINT_STATE_DEF)],
    )
    frames = Rosbag2DatasetAdapter(bag).read_episode_frames(0)
    assert frames[1].observation_state == [1.0, 2.0]


def test_schemas_table_is_used_when_message_definitions_absent(tmp_path: Path) -> None:
    custom_type = "custom_msgs/msg/JointState"
    bag = write_bag(
        tmp_path / "schemas.db3",
        topics=[("/custom/state", custom_type)],
        series={"/custom/state": joint_series(3)},
        schemas=[(custom_type, JOINT_STATE_DEF)],
    )
    frames = Rosbag2DatasetAdapter(bag).read_episode_frames(0)
    assert frames[2].observation_state == [2.0, 4.0]


def test_definition_failures_are_explicit(tmp_path: Path) -> None:
    custom_type = "custom_msgs/msg/JointState"
    missing = write_bag(
        tmp_path / "missing.db3",
        topics=[("/custom/state", custom_type)],
        series={"/custom/state": joint_series(2)},
    )
    with pytest.raises(NotRosbag2Profile, match="Missing message definition"):
        Rosbag2DatasetAdapter(missing)

    idl = write_bag(
        tmp_path / "idl.db3",
        topics=[("/custom/state", custom_type)],
        series={"/custom/state": joint_series(2)},
        message_definitions=[("/custom/state", "ros2idl", JOINT_STATE_DEF)],
    )
    with pytest.raises(NotRosbag2Profile, match="encoding"):
        Rosbag2DatasetAdapter(idl)

    malformed = write_bag(
        tmp_path / "malformed.db3",
        topics=[("/custom/state", custom_type)],
        series={"/custom/state": joint_series(2)},
        message_definitions=[("/custom/state", "ros2msg", "!!! not a message definition")],
    )
    with pytest.raises(NotRosbag2Profile, match="/custom/state"):
        Rosbag2DatasetAdapter(malformed)


def test_missing_or_unsupported_serialization_format_fails(tmp_path: Path) -> None:
    no_column = write_bag(
        tmp_path / "no_column.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(2)},
        include_serialization_column=False,
    )
    assert Rosbag2DatasetAdapter.probe(no_column) is True
    with pytest.raises(NotRosbag2Profile, match="serialization_format"):
        Rosbag2DatasetAdapter(no_column)

    wrong_format = write_bag(
        tmp_path / "wrong_format.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(2)},
        serialization_formats={JOINT_STATE_TOPIC: "protobuf"},
    )
    with pytest.raises(NotRosbag2Profile, match="serialization_format"):
        Rosbag2DatasetAdapter(wrong_format)

    empty_format = write_bag(
        tmp_path / "empty_format.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(2)},
        serialization_formats={JOINT_STATE_TOPIC: ""},
    )
    with pytest.raises(NotRosbag2Profile, match="serialization_format"):
        Rosbag2DatasetAdapter(empty_format)


def test_payload_contradicting_schema_fails_on_reading(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "bad_payload.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE), (TWIST_TOPIC, TWIST_TYPE)],
        series={
            JOINT_STATE_TOPIC: joint_series(3),
            TWIST_TOPIC: [(1_000_000_000, b"\x00")],
        },
    )
    adapter = Rosbag2DatasetAdapter(bag)
    with pytest.raises(NotRosbag2Profile, match=TWIST_TOPIC):
        adapter.read_episode_frames(0)


def test_bag_without_supported_vector_topics_fails_loudly(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "image_only.db3",
        topics=[("/camera/image", "sensor_msgs/msg/Image")],
        series={"/camera/image": [(1_000_000_000, b"\x00")]},
    )
    with pytest.raises(NotRosbag2Profile, match="No joint/command topics"):
        Rosbag2DatasetAdapter(bag)


def test_episode_glob_sidecar_overrides_directory_discovery(tmp_path: Path) -> None:
    write_bag(
        tmp_path / "run_a.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(3)},
    )
    write_bag(
        tmp_path / "sub" / "run_b.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(3)},
    )
    save_rosbag2_field_mapping(tmp_path, Rosbag2FieldMapping(episode_glob="sub/*.db3"))
    episodes = Rosbag2DatasetAdapter(tmp_path).list_episodes()

    assert [Path(item.data_file).name for item in episodes] == ["run_b.db3"]


def test_non_rosbag_files_are_not_claimed(tmp_path: Path) -> None:
    plain_sqlite = tmp_path / "other.db3"
    connection = sqlite3.connect(plain_sqlite)
    try:
        connection.execute("CREATE TABLE stuff (id INTEGER PRIMARY KEY)")
        connection.commit()
    finally:
        connection.close()
    assert Rosbag2DatasetAdapter.probe(plain_sqlite) is False

    corrupt = tmp_path / "corrupt.db3"
    corrupt.write_text("definitely not sqlite", encoding="utf-8")
    assert Rosbag2DatasetAdapter.probe(corrupt) is False
    assert Rosbag2DatasetAdapter.probe(tmp_path / "missing") is False

    notes = tmp_path / "notes.txt"
    notes.write_text("hello", encoding="utf-8")
    assert Rosbag2DatasetAdapter.probe(tmp_path) is False

    metadata_only = tmp_path / "metadata_only"
    metadata_only.mkdir()
    write_metadata(
        metadata_only,
        relative_file_paths=["missing.db3"],
        topics=[
            {
                "name": JOINT_STATE_TOPIC,
                "type": JOINT_STATE_TYPE,
                "message_count": 1,
            }
        ],
    )
    assert Rosbag2DatasetAdapter.probe(metadata_only) is False
    with pytest.raises(NotRosbag2Profile, match="Missing rosbag2 segment"):
        Rosbag2DatasetAdapter(metadata_only)


def test_longer_extra_topic_does_not_change_timeline(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "with_extra.db3",
        topics=[
            (JOINT_STATE_TOPIC, JOINT_STATE_TYPE),
            ("/camera/info", "std_msgs/msg/String"),
        ],
        series={
            JOINT_STATE_TOPIC: joint_series(10),
            "/camera/info": [
                (1_000_000_000 + index * 100_000_000, b"info") for index in range(16)
            ],
        },
    )
    adapter = Rosbag2DatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.fps == 10.0
    assert metadata.total_frames == 10
    assert adapter.list_episodes()[0].length == 10
    frames = adapter.read_episode_frames(0)
    assert len(frames) == 10
    assert frames[-1].observation_state == [9.0, 18.0]


def test_timeline_uses_state_action_overlap(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "action_short.db3",
        topics=[
            (JOINT_STATE_TOPIC, JOINT_STATE_TYPE),
            (TWIST_TOPIC, TWIST_TYPE),
        ],
        series={
            JOINT_STATE_TOPIC: joint_series(10),
            TWIST_TOPIC: [
                (1_000_000_000 + index * 100_000_000, twist_payload(float(index), 0.0))
                for index in range(5)
            ],
        },
    )
    adapter = Rosbag2DatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.fps == 10.0
    assert metadata.total_frames == 5
    assert adapter.list_episodes()[0].length == 5
    frames = adapter.read_episode_frames(0)
    assert len(frames) == 5
    assert frames[-1].timestamp == 0.4
    assert frames[-1].action[0] == 4.0
