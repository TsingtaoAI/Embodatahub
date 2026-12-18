"""批量元数据扫描。

只读 adapter 的 metadata()(LeRobot 读 info.json、HDF5 只读 shape、video_directory 只探视频流头), 不解码图像/传感器荷载,
所以 GB 级数据集也能秒级扫完。扫不出来但看着像 HDF5 的条目会被标成 unmapped_hdf5 ——
这类正是需要字段映射(见 formats/mapped_hdf5.py)才能接入的私有格式。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from robot_data_studio.formats.mapped_hdf5 import fieldmap_path
from robot_data_studio.formats.mcap_reader import fieldmap_path as mcap_fieldmap_path
from robot_data_studio.formats.registry import FormatRegistry
from robot_data_studio.formats.rosbag2_reader import rosbag2_fieldmap_path

HDF5_SUFFIXES = (".hdf5", ".h5")
DATASET_FILE_SUFFIXES = HDF5_SUFFIXES + (".mcap", ".db3")


class ScannedDataset(BaseModel):
    path: str
    name: str
    kind: str
    format: str | None = None
    format_label: str | None = None
    size_bytes: int = 0
    total_episodes: int | None = None
    total_frames: int | None = None
    fps: float | None = None
    duration_seconds: float | None = None
    video_keys: list[str] = Field(default_factory=list)
    scalar_keys: list[str] = Field(default_factory=list)
    robot_type: str | None = None
    has_fieldmap: bool = False
    error: str | None = None


class ScanResult(BaseModel):
    root: str
    scanned_at: str
    total_size_bytes: int
    dataset_count: int
    unmapped_count: int
    truncated: bool
    datasets: list[ScannedDataset]


def _looks_like_hdf5(path: Path) -> bool:
    return path.is_file() and path.name.lower().endswith(HDF5_SUFFIXES)


def _looks_like_dataset_file(path: Path) -> bool:
    """能直接构成数据集的裸文件后缀。

    只管「值不值得拿去 probe」, 和 _looks_like_hdf5 的用途不同 —— 后者还决定一条
    失败的记录要不要标成 unmapped_hdf5, 所以不能并成一个函数。
    """
    return path.is_file() and path.name.lower().endswith(DATASET_FILE_SUFFIXES)


def _dir_has_hdf5(path: Path) -> bool:
    for pattern in ("**/*.hdf5", "**/*.h5"):
        try:
            for item in path.glob(pattern):
                if item.is_file():
                    return True
        except OSError:
            continue
    return False


def _path_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        for item in path.rglob("*"):
            if not item.is_file():
                continue
            try:
                total += item.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


class MetadataScanner:
    def __init__(self, registry: FormatRegistry | None = None) -> None:
        self.registry = registry or FormatRegistry.default()
        self._labels = {info.id: info.label for info in self.registry.list_formats()}

    def scan(self, root: str | Path, limit: int | None = None) -> ScanResult:
        base = Path(root).expanduser().resolve()
        if not base.exists():
            raise FileNotFoundError(f"Path does not exist: {base}")
        rows = [
            row
            for candidate in self._candidates(base)
            if (row := self._inspect(candidate)) is not None
        ]
        rows.sort(key=lambda row: (row.kind != "dataset", row.name.lower()))
        truncated = False
        if limit is not None and len(rows) > limit:
            rows = rows[:limit]
            truncated = True
        return ScanResult(
            root=str(base),
            scanned_at=datetime.now(UTC).isoformat(timespec="seconds"),
            total_size_bytes=sum(row.size_bytes for row in rows),
            dataset_count=sum(1 for row in rows if row.kind == "dataset"),
            unmapped_count=sum(1 for row in rows if row.kind != "dataset"),
            truncated=truncated,
            datasets=rows,
        )

    def _candidates(self, base: Path) -> list[Path]:
        if base.is_file():
            return [base]
        try:
            entries = [entry for entry in sorted(base.iterdir()) if not entry.name.startswith(".")]
        except OSError:
            return []
        directories = [entry for entry in entries if entry.is_dir()]
        loose = [entry for entry in entries if _looks_like_dataset_file(entry)]
        if not directories:
            # 裸 HDF5 文件直接躺在 root 下, 三种排布靠两次探测分开:
            # 1. 整个 root 就是一个数据集(一文件一集的 ACT 形态) -> 合成一行, 否则集数被摊平;
            # 2. root 不成立但单文件成立(robomimic 形态, 一个文件本身就是单集数据集) -> 逐个报;
            # 3. 两个都不成立(私有格式) -> 仍按整个 root 报一行。这时文件只是"一集",
            #    逐文件报会变成"200 个 1 集的数据集", 且每行都引导去配一份只覆盖单文件的映射 ——
            #    用户真正要的是给整个目录配一份字段映射。
            if (
                loose
                and not self.registry.probe_dataset(str(base))
                and self._opens_as_dataset(loose[0])
            ):
                return loose
            return [base]
        # 有子目录时不再试用整个 root: root 的 glob 会把子目录的文件也吞进去, 造成重复计数。
        return directories + loose

    def _opens_as_dataset(self, path: Path) -> bool:
        """单个文件能否独立被某个 adapter 打开(用于判断"文件即数据集"还是"文件只是一集")。"""
        try:
            self.registry.open_dataset(str(path))
        except Exception:  # noqa: BLE001
            return False
        return True

    def _inspect(self, path: Path) -> ScannedDataset | None:
        # 两种 sidecar 文件名不同, 但对用户来说都只是「这份数据集配过映射」。
        has_fieldmap = (
            fieldmap_path(path).is_file()
            or mcap_fieldmap_path(path).is_file()
            or rosbag2_fieldmap_path(path).is_file()
        )
        size_bytes = _path_size(path)
        try:
            metadata = self.registry.open_dataset(str(path)).metadata()
        except Exception as error:  # noqa: BLE001 - 探任意用户目录, 异常不能拖垮整次扫描
            if not (_looks_like_hdf5(path) or (path.is_dir() and _dir_has_hdf5(path))):
                return None
            return ScannedDataset(
                path=str(path),
                name=path.name,
                kind="unmapped_hdf5",
                size_bytes=size_bytes,
                has_fieldmap=has_fieldmap,
                error=f"{type(error).__name__}: {error}",
            )
        fps = float(metadata.fps) if metadata.fps else 0.0
        return ScannedDataset(
            path=str(path),
            name=path.name,
            kind="dataset",
            format=metadata.format,
            format_label=self._labels.get(metadata.format, metadata.format),
            size_bytes=size_bytes,
            total_episodes=metadata.total_episodes,
            total_frames=metadata.total_frames,
            fps=fps or None,
            duration_seconds=round(metadata.total_frames / fps, 2) if fps > 0 else None,
            video_keys=list(metadata.video_keys),
            scalar_keys=list(metadata.scalar_keys),
            robot_type=metadata.robot_type,
            has_fieldmap=has_fieldmap,
        )
