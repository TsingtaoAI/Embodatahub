from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from robot_data_studio.formats.contract import (
    AdapterCapabilities,
    ConflictingAdapterRegistration,
    ContractNotFoundError,
    DatasetAdapterContract,
    adapter_contract_conflicts,
    read_adapter_contract,
)
from robot_data_studio.formats.droid import DroidDemoDatasetAdapter
from robot_data_studio.formats.hdf5 import (
    ActHDF5DatasetAdapter,
    RobomimicHDF5DatasetAdapter,
    write_act_hdf5,
    write_robomimic_hdf5,
)
from robot_data_studio.formats.mapped_hdf5 import MappedHDF5DatasetAdapter
from robot_data_studio.formats.mcap_reader import MCAP_AVAILABLE, McapDatasetAdapter
from robot_data_studio.formats.models import (
    DatasetAdapter,
    ExportResult,
    FormatInfo,
    conversion_report,
)
from robot_data_studio.formats.robodojo import RoboDojoDemoDatasetAdapter
from robot_data_studio.formats.robodojo_hdf5 import RoboDojoHDF5DatasetAdapter
from robot_data_studio.formats.rosbag2_reader import (
    ROSBAG2_AVAILABLE,
    Rosbag2DatasetAdapter,
)
from robot_data_studio.formats.umi_zarr import UMIZarrDatasetAdapter, write_umi_zarr
from robot_data_studio.formats.video_directory import VideoDirectoryDatasetAdapter
from robot_data_studio.lerobot.reader import LeRobotDatasetReader
from robot_data_studio.quality.metadata_completeness import build_metadata_inspection_report

# Formats covered by the forge cross-validation matrix. `forge_available` in the
# conversion report describes this output coverage, not whether the optional
# forge Python package happens to be importable in the API process.
FORGE_READABLE_FORMATS = frozenset(
    {
        "act_hdf5",
        "robomimic_hdf5",
        "umi_zarr",
        "lerobot_v2_1",
        "lerobot_v3",
    }
)


class UnsupportedDatasetFormat(ValueError):
    pass


class FormatRegistry:
    def __init__(self, adapters: Iterable[type] | None = None) -> None:
        self._readers: dict[str, type] = {
            "mapped_hdf5": MappedHDF5DatasetAdapter,
            "lerobot_v2_1": LeRobotDatasetReader,
            "lerobot_v3": LeRobotDatasetReader,
            "lerobot": LeRobotDatasetReader,
            "act_hdf5": ActHDF5DatasetAdapter,
            "robomimic_hdf5": RobomimicHDF5DatasetAdapter,
            "umi_zarr": UMIZarrDatasetAdapter,
            "mcap_ros2": McapDatasetAdapter,
            "mcap": McapDatasetAdapter,
            "rosbag2_sqlite": Rosbag2DatasetAdapter,
            "rosbag2": Rosbag2DatasetAdapter,
            "db3": Rosbag2DatasetAdapter,
            "video_directory": VideoDirectoryDatasetAdapter,
        }
        # mapped_hdf5 排最前: 用户显式写下的字段映射应当压过自动探测。
        # mcap / rosbag2 / video_directory 垫底: 它们只认各自的后缀/目录形态,
        # 放在最后可以保证既有格式的优先级一字不变。
        self._probe_order = [
            ("mapped_hdf5", MappedHDF5DatasetAdapter),
            ("lerobot_v3", LeRobotDatasetReader),
            ("act_hdf5", ActHDF5DatasetAdapter),
            ("robomimic_hdf5", RobomimicHDF5DatasetAdapter),
            ("umi_zarr", UMIZarrDatasetAdapter),
            ("mcap_ros2", McapDatasetAdapter),
            ("rosbag2_sqlite", Rosbag2DatasetAdapter),
            ("video_directory", VideoDirectoryDatasetAdapter),
        ]
        self._contracts: dict[tuple[str, str], DatasetAdapterContract] = {}
        self._contract_adapters: dict[tuple[str, str], type] = {}
        self._contract_order: list[tuple[str, str]] = []
        for adapter_cls in (
            RoboDojoDemoDatasetAdapter,
            DroidDemoDatasetAdapter,
            RoboDojoHDF5DatasetAdapter,
        ):
            self.register_adapter(adapter_cls)
        for adapter_cls in adapters or ():
            self.register_adapter(adapter_cls)

    @classmethod
    def default(cls) -> FormatRegistry:
        return cls()

    def register_adapter(self, adapter_cls: type) -> DatasetAdapterContract:
        """Validate and register a contract-declared adapter class.

        Incomplete declarations raise :class:`IncompleteAdapterContract` with the
        missing list; conflicting declarations for the same format identity raise
        :class:`ConflictingAdapterRegistration` naming the conflicting items.
        """

        contract = read_adapter_contract(adapter_cls)
        format_id = contract.identity.format_id
        format_version = contract.identity.format_version
        key = (format_id, format_version)
        if key in self._contracts:
            conflicts = adapter_contract_conflicts(self._contracts[key], contract)
            raise ConflictingAdapterRegistration(format_id, format_version, conflicts)
        if format_id in self._readers:
            raise ConflictingAdapterRegistration(
                format_id,
                format_version,
                [f"format_id {format_id!r} is already registered as a built-in format"],
            )
        self._contracts[key] = contract
        self._contract_adapters[key] = adapter_cls
        self._contract_order.append(key)
        return contract

    def list_adapter_contracts(self) -> list[DatasetAdapterContract]:
        return [self._contracts[key] for key in self._contract_order]

    def adapter_contract(
        self,
        format_id: str,
        format_version: str | None = None,
    ) -> DatasetAdapterContract:
        keys = [key for key in self._contract_order if key[0] == format_id]
        if format_version is not None:
            keys = [key for key in keys if key[1] == format_version]
        if not keys:
            suffix = f"@{format_version}" if format_version else ""
            raise ContractNotFoundError(
                f"No adapter contract registered for format {format_id}{suffix}"
            )
        if len(keys) > 1:
            versions = ", ".join(key[1] for key in keys)
            raise ContractNotFoundError(
                f"Multiple adapter versions registered for {format_id}: {versions}; "
                "specify format_version"
            )
        return self._contracts[keys[0]]

    def capabilities(
        self,
        format_id: str,
        format_version: str | None = None,
    ) -> AdapterCapabilities:
        return self.adapter_contract(format_id, format_version).capabilities

    def _resolve_contract_adapter(self, hint: str) -> type | None:
        if "@" in hint:
            format_id, _, format_version = hint.partition("@")
            return self._contract_adapters.get((format_id, format_version))
        keys = [key for key in self._contract_order if key[0] == hint]
        if not keys:
            return None
        if len(keys) > 1:
            versions = ", ".join(key[1] for key in keys)
            raise UnsupportedDatasetFormat(
                f"Multiple adapter versions registered for {hint!r}: {versions}; "
                "specify format_hint as '<format_id>@<format_version>'"
            )
        return self._contract_adapters[keys[0]]

    def _format_candidates(self) -> list[str]:
        candidates = [
            f"{format_id}@{format_version}"
            for format_id, format_version in self._contract_order
        ]
        candidates.extend(self._readers.keys())
        return candidates

    def list_formats(self) -> list[FormatInfo]:
        formats = [
            FormatInfo(
                id="mapped_hdf5",
                label="Mapped HDF5 (field map)",
                profile="hdf5",
                can_import=True,
                can_export=True,
            ),
            FormatInfo(id="lerobot_v2_1", label="LeRobot v2.1", profile="lerobot", can_import=True, can_export=True),
            FormatInfo(id="lerobot_v3", label="LeRobot v3", profile="lerobot", can_import=True, can_export=True),
            FormatInfo(id="act_hdf5", label="ACT HDF5", profile="hdf5", can_import=True, can_export=True),
            FormatInfo(id="robomimic_hdf5", label="robomimic HDF5", profile="hdf5", can_import=True, can_export=True),
            FormatInfo(id="umi_zarr", label="UMI Zarr", profile="zarr", can_import=True, can_export=True),
            # 只读: mcap 里带的是原始话题流, 反向写出一个 bag 需要话题 schema, 不是
            # 「导出成训练格式」这条链路要做的事。
            FormatInfo(
                id="mcap_ros2",
                label="ROS2 MCAP",
                profile="mcap",
                can_import=True,
                can_export=False,
                requires_extra=not MCAP_AVAILABLE,
            ),
            FormatInfo(
                id="rosbag2_sqlite",
                label="ROS2 rosbag2 (SQLite)",
                profile="rosbag2",
                can_import=True,
                can_export=False,
                requires_extra=not ROSBAG2_AVAILABLE,
            ),
            FormatInfo(
                id="video_directory",
                label="Video directory",
                profile="video",
                can_import=True,
                can_export=False,
            ),
        ]
        for key in self._contract_order:
            contract = self._contracts[key]
            adapter_cls = self._contract_adapters[key]
            capabilities = contract.capabilities
            formats.append(
                FormatInfo(
                    id=contract.identity.format_id,
                    label=str(
                        getattr(adapter_cls, "label", contract.identity.format_id)
                    ),
                    profile=str(
                        getattr(adapter_cls, "profile", contract.identity.format_id)
                    ),
                    can_import=capabilities.can_import,
                    can_export=capabilities.can_export,
                    format_version=contract.identity.format_version,
                    contract_version=contract.identity.contract_version,
                    capabilities=capabilities.as_dict(),
                    validation_rules=[
                        rule.rule_id for rule in contract.validation_rules
                    ],
                    sidecar_requirements=[
                        requirement.name
                        for requirement in contract.sidecar_requirements
                    ],
                )
            )
        return formats

    def probe_dataset(self, path: str | Path) -> str | None:
        """Return the format ID if *path* is a valid dataset of any supported format.

        Returns ``None`` when no registered reader recognises the path.
        """
        for key in self._contract_order:
            adapter_cls = self._contract_adapters[key]
            try:
                if adapter_cls.probe(path):
                    return key[0]
            except Exception:  # noqa: BLE001, S112
                continue
        for fmt_id, reader in self._probe_order:
            try:
                result = reader.probe(path)
                if result:
                    return fmt_id
            except Exception:  # noqa: BLE001, S112
                continue
        return None

    def open_dataset(self, path: str | Path, format_hint: str | None = None) -> DatasetAdapter:
        if format_hint and format_hint != "auto":
            contract_adapter = self._resolve_contract_adapter(format_hint)
            if contract_adapter is not None:
                return contract_adapter(path)
            reader = self._readers.get(format_hint)
            if reader is None:
                candidates = ", ".join(self._format_candidates())
                raise UnsupportedDatasetFormat(
                    f"Unsupported dataset format: {format_hint}. Known formats: {candidates}"
                )
            return reader(path)
        matched: list[tuple[tuple[str, str], type]] = []
        errors: list[str] = []
        for key in self._contract_order:
            adapter_cls = self._contract_adapters[key]
            try:
                if adapter_cls.probe(path):
                    matched.append((key, adapter_cls))
            except Exception as error:  # noqa: BLE001
                errors.append(f"{key[0]}@{key[1]}: {error}")
        if len(matched) > 1:
            labels = ", ".join(f"{key[0]}@{key[1]}" for key, _ in matched)
            raise UnsupportedDatasetFormat(
                f"Ambiguous dataset format for {path}: multiple adapters matched "
                f"({labels}); specify format_hint"
            )
        if len(matched) == 1:
            _, adapter_cls = matched[0]
            return adapter_cls(path)
        for _, reader in self._probe_order:
            try:
                if reader.probe(path):
                    return reader(path)
            except Exception as error:  # noqa: BLE001
                errors.append(str(error))
        detail = "; ".join(errors[-3:])
        candidates = ", ".join(self._format_candidates())
        raise UnsupportedDatasetFormat(
            (
                f"Could not detect dataset format for {path}. "
                f"Checked candidates: {candidates}. {detail}"
            ).strip()
        )

    def export_dataset(
        self,
        *,
        adapter: DatasetAdapter,
        target_format: str,
        episode_indexes: list[int],
        output_root: Path,
        provenance: Mapping[str, object] | None = None,
        provenance_by_episode: Mapping[int, Mapping[str, object] | None] | None = None,
        require_boolean_sim: bool = False,
    ) -> ExportResult:
        if not episode_indexes:
            raise UnsupportedDatasetFormat("Export at least one episode")
        output_root.parent.mkdir(parents=True, exist_ok=True)
        if target_format == "act_hdf5":
            output_path = write_act_hdf5(
                adapter,
                episode_indexes,
                output_root,
                provenance=provenance,
                provenance_by_episode=provenance_by_episode,
                require_boolean_sim=require_boolean_sim,
            )
            mapping = {"observation.state": "observations/qpos", "action": "action"}
        elif target_format == "robomimic_hdf5":
            output_path = write_robomimic_hdf5(
                adapter,
                episode_indexes,
                output_root,
                provenance_by_episode=provenance_by_episode,
                require_boolean_sim=require_boolean_sim,
            )
            mapping = {"observation.state": "data/demo_*/obs/qpos", "action": "data/demo_*/actions"}
        elif target_format == "umi_zarr":
            output_path = write_umi_zarr(adapter, episode_indexes, output_root)
            mapping = {"observation.state": "data/robot0_eef_pos", "action": "data/action"}
        elif target_format in {"lerobot_v3", "lerobot_v2_1"}:
            output_path = self._write_lerobot_placeholder(adapter, episode_indexes, output_root, target_format)
            mapping = {"observation.state": "observation.state", "action": "action"}
        else:
            raise UnsupportedDatasetFormat(f"Unsupported export format: {target_format}")
        report_path = output_path if output_path.is_dir() else output_path.parent
        report_path = report_path / "conversion_report.json"
        lerobot_module_available = importlib.util.find_spec("lerobot") is not None
        backend = {
            "lerobot_available": lerobot_module_available,
            "lerobot_module_available": lerobot_module_available,
            "forge_available": target_format in FORGE_READABLE_FORMATS,
            "forge_module_available": importlib.util.find_spec("forge") is not None,
            "any4lerobot_available": importlib.util.find_spec("any4lerobot") is not None,
        }
        if target_format in {"lerobot_v3", "lerobot_v2_1"}:
            writer_backend = (
                "jsonl_fallback"
                if output_path.is_dir() and (output_path / "frames.jsonl").is_file()
                else "lerobot"
            )
            backend["writer_backend"] = writer_backend
            if writer_backend == "jsonl_fallback":
                # The report describes the writer that actually produced the data.
                # An importable lerobot whose writer failed is not a usable backend.
                backend["lerobot_available"] = False
        report = conversion_report(
            source=adapter.metadata(),
            target_format=target_format,
            episode_indexes=episode_indexes,
            output_path=output_path,
            field_mapping=mapping,
            backend=backend,
            metadata_completeness=build_metadata_inspection_report(adapter),
        )
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return ExportResult(
            output_path=output_path,
            report_path=report_path,
            format=target_format,
            episode_count=len(episode_indexes),
        )

    def _write_lerobot_placeholder(
        self,
        adapter: DatasetAdapter,
        episode_indexes: list[int],
        output_root: Path,
        target_format: str,
    ) -> Path:
        output_root.mkdir(parents=True, exist_ok=True)
        # Prefer the official LeRobot writer when installed. The lightweight JSONL fallback keeps
        # local tests usable in environments where torch/lerobot are intentionally absent.
        if importlib.util.find_spec("lerobot") is not None:
            try:
                from robot_data_studio.formats.lerobot_writer import write_lerobot_dataset

                return write_lerobot_dataset(adapter, episode_indexes, output_root, target_format)
            except Exception:  # noqa: BLE001, S110
                pass
        data_path = output_root / "frames.jsonl"
        with data_path.open("w", encoding="utf-8") as file:
            for episode_index in episode_indexes:
                for frame in adapter.read_episode_frames(episode_index):
                    file.write(
                        json.dumps(
                            {
                                "episode_index": episode_index,
                                "frame_index": frame.frame_index,
                                "timestamp": frame.timestamp,
                                "observation.state": frame.observation_state,
                                "action": frame.action,
                            }
                        )
                        + "\n"
                    )
        meta = output_root / "meta"
        meta.mkdir(exist_ok=True)
        (meta / "info.json").write_text(
            json.dumps(
                {
                    "codebase_version": "v3.0" if target_format == "lerobot_v3" else "v2.1",
                    "source_format": adapter.metadata().format,
                    "total_episodes": len(episode_indexes),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return output_root
