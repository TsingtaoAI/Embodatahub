"""Registry and public descriptions for dataset collection sources."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class CollectionSourceField:
    name: str
    label: str
    input_type: str
    required: bool = True


@dataclass(frozen=True)
class CollectionSourceDescription:
    source_type: str
    label: str
    fields: tuple[CollectionSourceField, ...]
    capabilities: tuple[str, ...]
    enabled: bool = True


class CollectionSourceAdapter(Protocol):
    source_type: str

    def prepare(self, source_ref: dict[str, object]) -> dict[str, object]: ...


class DuplicateCollectionSource(ValueError):
    pass


class UnknownCollectionSource(ValueError):
    def __init__(self, source_type: str, available: list[str]) -> None:
        super().__init__(
            f"Unknown or disabled collection source {source_type!r}; available: "
            + ", ".join(available)
        )
        self.source_type = source_type
        self.available = available


class CollectionSourceRegistry:
    def __init__(self, sources: tuple[CollectionSourceDescription, ...] | None = None) -> None:
        self._sources: dict[str, CollectionSourceDescription] = {}
        for source in sources or default_collection_sources():
            self.register(source)

    def register(self, source: CollectionSourceDescription) -> None:
        if source.source_type in self._sources:
            raise DuplicateCollectionSource(
                f"Collection source {source.source_type!r} is already registered"
            )
        self._sources[source.source_type] = source

    def list_enabled(self) -> list[CollectionSourceDescription]:
        return [source for source in self._sources.values() if source.enabled]

    def resolve(self, source_type: str) -> CollectionSourceDescription:
        source = self._sources.get(source_type)
        if source is None or not source.enabled:
            raise UnknownCollectionSource(
                source_type,
                [item.source_type for item in self.list_enabled()],
            )
        return source


def default_collection_sources() -> tuple[CollectionSourceDescription, ...]:
    return (
        CollectionSourceDescription(
            source_type="upload",
            label="Upload files or folders",
            fields=(CollectionSourceField("manifest", "Selected files", "manifest"),),
            capabilities=("multipart_upload", "resume", "manifest_validation"),
        ),
        CollectionSourceDescription(
            source_type="server_path",
            label="Server files or folders",
            fields=(CollectionSourceField("path", "Server path", "path"),),
            capabilities=("scan_manifest", "no_copy"),
        ),
        CollectionSourceDescription(
            source_type="open_dataset",
            label="Open dataset download",
            fields=(CollectionSourceField("jobUuid", "Completed download job", "job"),),
            capabilities=("scan_manifest", "download_job"),
        ),
    )
