from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Protocol

from .core import StageError, fingerprint, previous_versions, write_json
from .download import SourceFile, downloaded_files
from .extract_alto import AltoXmlExtractionStrategy
from .extract_image import ImageDescriptionStrategy
from .extract_pdf import PdfExtractionStrategy
from .extract_vtt import VttExtractionStrategy
from .llm import LlmSettings
from .source import Strategy, read_selection

# Records what produced a Markdown directory so later versions can reuse it.
REUSE_MARKER = "extract.json"


class ExtractionStrategy(Protocol):
    """Turns one kind of source file into Markdown."""

    signature: str

    def context(self, metadata: dict) -> dict | None:
        """The parts of the mapped metadata that extraction reads, if any."""
        ...

    def extract(
        self, files: list[SourceFile], output: Path, metadata: dict
    ) -> dict[str, dict[str, object]]:
        """Write Markdown files and return each one's source file and pages."""
        ...


class TextExtractor:
    """Run the extraction strategy the source selected for an object."""

    def __init__(self, llm: LlmSettings) -> None:
        self.strategies: dict[Strategy, ExtractionStrategy] = {
            Strategy.ALTO: AltoXmlExtractionStrategy(),
            Strategy.IMAGE_DESCRIPTION: ImageDescriptionStrategy(llm),
            Strategy.CAPTIONS: VttExtractionStrategy(),
            Strategy.PDF: PdfExtractionStrategy(),
        }

    def _provenance(self, version_dir: Path, files_fp: str) -> dict[str, str]:
        """Describe everything extraction reads.

        Descriptive metadata is excluded unless the strategy reads it, as image
        description does through ``context``.
        """
        selection = read_selection(version_dir)
        strategy = self.strategies[selection.strategy]
        inputs: dict[str, object] = {
            "files": files_fp,
            "pages": {file.filename: file.page for file in selection.files},
        }
        metadata = json.loads((version_dir / "metadata.json").read_text())
        if context := strategy.context(metadata):
            inputs["context"] = context
        return {"signature": strategy.signature, "inputs": fingerprint(inputs)}

    def reusable_output(self, version_dir: Path, files_fp: str) -> Path | None:
        """Find Markdown from an earlier version built from identical inputs."""
        wanted = self._provenance(version_dir, files_fp)
        for previous in previous_versions(version_dir):
            marker = previous / "markdown" / REUSE_MARKER
            if marker.exists() and json.loads(marker.read_text()) == wanted:
                return marker.parent
        return None

    def run(
        self, version_dir: Path, files_fp: str, *, reuse_from: Path | None = None
    ) -> Path:
        output = version_dir / "markdown"
        provenance = self._provenance(version_dir, files_fp)
        if reuse_from is not None:
            shutil.rmtree(output, ignore_errors=True)
            shutil.copytree(reuse_from, output)
        else:
            output.mkdir(exist_ok=True)
            (output / REUSE_MARKER).unlink(missing_ok=True)
            selection = read_selection(version_dir)
            if not selection.files:
                raise StageError("No files were selected for indexing")
            metadata = json.loads((version_dir / "metadata.json").read_text())
            extracted = self.strategies[selection.strategy].extract(
                downloaded_files(version_dir, selection), output, metadata
            )
            for stale in output.glob("*.md"):
                if stale.name not in extracted:
                    stale.unlink()
            write_json(output / "pages.json", extracted)
        # Written last so an interrupted extraction is never offered for reuse.
        write_json(output / REUSE_MARKER, provenance)
        return output
