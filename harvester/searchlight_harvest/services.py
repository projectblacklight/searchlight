from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .attempts import StageAttempts
from .chunk import Chunker
from .core import Settings
from .create_solr_document import SolrDocumentBuilder
from .download import FileDownloader
from .embed import Embedder
from .extract_text import TextExtractor
from .metadata import MetadataMapper
from .records import RecordFetcher
from .source import Source, load_source
from .stages import StageSignatures
from .state import StateStore


@dataclass
class PipelineServices:
    """The collaborators used to process pipeline objects."""

    source: Source
    signatures: StageSignatures
    attempts: StageAttempts
    records: RecordFetcher
    metadata: MetadataMapper
    downloader: FileDownloader
    extractor: TextExtractor
    chunker: Chunker
    embedder: Embedder
    document_builder: SolrDocumentBuilder

    def __enter__(self) -> PipelineServices:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.source.close()


class PipelineServiceFactory(Protocol):
    def create(self, settings: Settings, store: StateStore) -> PipelineServices: ...


def create_services(
    source: Source, settings: Settings, store: StateStore
) -> PipelineServices:
    """Wire the pipeline's collaborators around one source."""
    attempts = StageAttempts(settings, store)
    return PipelineServices(
        source=source,
        signatures=StageSignatures(source, settings.llm),
        attempts=attempts,
        records=RecordFetcher(settings, store, source, attempts),
        metadata=MetadataMapper(source),
        downloader=FileDownloader(
            source, keep_failed_downloads=settings.keep_failed_downloads
        ),
        extractor=TextExtractor(settings.llm),
        chunker=Chunker(source.metadata_text_excluded_fields),
        embedder=Embedder(settings.llm),
        document_builder=SolrDocumentBuilder(),
    )


class DefaultPipelineServiceFactory:
    """Construct services around the source named in the settings."""

    def create(self, settings: Settings, store: StateStore) -> PipelineServices:
        return create_services(load_source(settings.source), settings, store)
