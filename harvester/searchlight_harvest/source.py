"""The interface between the generic pipeline and a repository it harvests.

A source knows how to fetch an object's metadata record, describe and choose
its files, download them, and map the record to Solr fields. Everything else
(caching, fingerprints, extraction, chunking, embedding, and publication)
belongs to the pipeline.
"""

from __future__ import annotations

import importlib
import json
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path

from .core import fingerprint, safe_name

FILES_FILENAME = "files.json"


class Access(StrEnum):
    """Who may read a file's content."""

    PUBLIC = "public"
    RESTRICTED = "restricted"
    UNAVAILABLE = "unavailable"


class Strategy(StrEnum):
    """How the pipeline turns selected files into text."""

    ALTO = "alto"
    PDF = "pdf"
    IMAGE_DESCRIPTION = "image_description"
    CAPTIONS = "captions"


@dataclass(frozen=True)
class Derivative:
    """A rendition of a file that is downloaded instead of the file itself.

    ``filename`` is the local name of the downloaded rendition, and ``spec``
    holds whatever parameters the source needs to request it, such as a IIIF
    size. A descriptor's checksums describe the original file, so the
    rendition is not checked against them.
    """

    filename: str
    spec: str


@dataclass(frozen=True)
class FileDescriptor:
    """One file of an object, described in repository-neutral terms."""

    file_id: str
    filename: str
    mime_type: str
    access: Access
    # The file's role, such as "transcription" or "caption".
    use: str | None = None
    size: int | None = None
    # Hex digests keyed by hashlib algorithm name, such as {"sha1": ...}.
    checksums: Mapping[str, str] = field(default_factory=dict)
    version: str | None = None
    # The 1-based position of the file's page in the object's sequence.
    page: int | None = None
    # The structural unit (page, image, media) holding the file.
    resource_id: str | None = None
    resource_type: str | None = None
    language: str | None = None
    # For a caption track, the media file it accompanies.
    media_filename: str | None = None
    derivative: Derivative | None = None

    @property
    def local_name(self) -> str:
        """The traversal-safe name the file is stored under once downloaded."""
        return safe_name(self.derivative.filename if self.derivative else self.filename)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> FileDescriptor:
        derivative = data["derivative"]
        return cls(
            **{
                **data,
                "access": Access(data["access"]),
                "derivative": Derivative(**derivative) if derivative else None,
            }
        )


@dataclass(frozen=True)
class Selection:
    """The files to index for an object and how to extract their text."""

    strategy: Strategy
    files: tuple[FileDescriptor, ...]

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy.value,
            "files": [file.to_dict() for file in self.files],
        }

    @classmethod
    def from_dict(cls, data: dict) -> Selection:
        return cls(
            Strategy(data["strategy"]),
            tuple(FileDescriptor.from_dict(file) for file in data["files"]),
        )


def read_selection(version_dir: Path) -> Selection:
    return Selection.from_dict(json.loads((version_dir / FILES_FILENAME).read_text()))


def source_fingerprint(record: dict, selection: Selection) -> str:
    """Identify a version of an object by its whole record and selected files.

    The whole record matters because its metadata is indexed with the text.
    """
    return fingerprint({"record": record, "selection": selection.to_dict()})


@dataclass(frozen=True)
class Validators:
    """HTTP cache validators from the last successful metadata fetch."""

    etag: str | None = None
    last_modified: str | None = None


@dataclass(frozen=True)
class MetadataResponse:
    """The outcome of a metadata fetch.

    ``record`` is None when the source reports that the record has not changed
    since the validators it was given.
    """

    record: dict | None
    validators: Validators


class Source(ABC):
    """A repository the pipeline harvests objects from.

    Implementations are constructed without arguments, once per worker
    process, so they read any configuration from the environment.
    """

    # Change whenever list_files or select_files would choose differently.
    selection_signature: str
    # Change whenever map_metadata would produce different fields.
    metadata_signature: str
    # Mapped fields left out of the object-metadata chunk that is embedded.
    metadata_text_excluded_fields: frozenset[str] = frozenset()

    @abstractmethod
    def normalize_id(self, value: str) -> str | None:
        """Return the canonical object id in a manifest cell, or None.

        The id names directories and Solr documents, so it must be safe to
        use as a file name.
        """

    @abstractmethod
    def fetch_metadata(
        self, object_id: str, validators: Validators | None
    ) -> MetadataResponse:
        """Fetch an object's raw metadata record.

        ``validators`` are given when a valid cached copy exists, so the
        source can make a conditional request and report it unchanged.
        """

    @abstractmethod
    def list_files(self, object_id: str, record: dict) -> list[FileDescriptor]:
        """Describe every file of the object."""

    @abstractmethod
    def select_files(self, record: dict, files: list[FileDescriptor]) -> Selection:
        """Choose the files to index and the strategy that extracts them."""

    @abstractmethod
    def stream_file(self, object_id: str, file: FileDescriptor) -> Iterator[bytes]:
        """Yield the content of a file, or of its derivative when it has one."""

    @abstractmethod
    def map_metadata(self, object_id: str, record: dict) -> dict:
        """Map a metadata record to the object's Solr fields."""

    def close(self) -> None:  # noqa: B027 - optional for sources without connections
        """Release connections held by the source."""


def load_source(spec: str) -> Source:
    """Construct the source named by ``module.path:ClassName``."""
    module_name, _, class_name = spec.partition(":")
    return getattr(importlib.import_module(module_name), class_name)()
