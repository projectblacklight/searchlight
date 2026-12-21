from __future__ import annotations

from importlib.metadata import version
from pathlib import Path
from typing import Protocol

from .llm import LlmSettings
from .source import Source, Strategy, read_selection

STAGES = ("source", "download", "metadata", "extract", "chunk", "embed", "document")
BUILD_STAGES = STAGES[1:]

SOURCE_SIGNATURE = "source-v1-conditional-get"
DOWNLOAD_SIGNATURE = "download-v2-checksums"
CHUNK_SIGNATURE = "recursive-1500-200-v4"
DOCUMENT_SIGNATURE = "nested-solr-document-v4-pages-every-chunk"

ALTO_EXTRACT_SIGNATURE = "alto-xml-source-file-v2"
PDF_EXTRACT_SIGNATURE = f"pymupdf4llm-{version('pymupdf4llm')}-no-ocr-v2"
CAPTIONS_EXTRACT_SIGNATURE = "webvtt-cues-v1"


def image_extract_signature(llm: LlmSettings) -> str:
    # Change the prompt version when the prompt in extract_image.py changes.
    return f"image-description-{llm.vision_model}-prompt-v3"


def embed_signature(llm: LlmSettings) -> str:
    return f"{llm.embedding_model}-{llm.embedding_dimensions}-retrieval-document-v2"


def extract_signatures(llm: LlmSettings) -> dict[Strategy, str]:
    return {
        Strategy.ALTO: ALTO_EXTRACT_SIGNATURE,
        Strategy.PDF: PDF_EXTRACT_SIGNATURE,
        Strategy.CAPTIONS: CAPTIONS_EXTRACT_SIGNATURE,
        Strategy.IMAGE_DESCRIPTION: image_extract_signature(llm),
    }


class StageState(Protocol):
    status: str
    input_fingerprint: str | None
    stage_signature: str | None


def stage_is_current(
    record: StageState | None,
    input_fingerprint: str | None,
    signature: str,
    *,
    artifact_is_current: bool,
) -> bool:
    """Whether a recorded stage result can stand for this run."""
    return bool(
        record
        and record.status == "succeeded"
        and record.input_fingerprint == input_fingerprint
        and record.stage_signature == signature
        and artifact_is_current
    )


class StageSignatures:
    """Resolve the version string of each build stage for an object version.

    Every signature but extract's is the same for every object. Extract's
    depends on the strategy selected for the version.
    """

    def __init__(self, source: Source, llm: LlmSettings) -> None:
        self.fixed = {
            "source": SOURCE_SIGNATURE,
            "download": DOWNLOAD_SIGNATURE,
            "metadata": source.metadata_signature,
            "chunk": CHUNK_SIGNATURE,
            "embed": embed_signature(llm),
            "document": DOCUMENT_SIGNATURE,
        }
        self.extract = extract_signatures(llm)

    def __call__(self, stage: str, version_dir: Path) -> str:
        if stage == "extract":
            return self.extract[read_selection(version_dir).strategy]
        return self.fixed[stage]
