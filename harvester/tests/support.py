import json
from pathlib import Path

from searchlight_harvest.core import Settings
from searchlight_harvest.llm import LlmSettings
from searchlight_harvest.source import (
    FILES_FILENAME,
    Access,
    FileDescriptor,
    Selection,
    Strategy,
)
from tests.fake_source import FAKE_SOURCE

OBJECT_ID = "obj-1"
DRUID = "ab123cd4567"

MIME_TYPES = {
    ".pdf": "application/pdf",
    ".xml": "application/xml",
    ".vtt": "text/vtt",
    ".jp2": "image/jp2",
}
STRATEGIES = {
    ".pdf": Strategy.PDF,
    ".xml": Strategy.ALTO,
    ".vtt": Strategy.CAPTIONS,
    ".jp2": Strategy.IMAGE_DESCRIPTION,
}


def llm_settings(**overrides) -> LlmSettings:
    return LlmSettings(api_base="https://llm.example", api_key="secret", **overrides)


def make_settings(state_dir: Path, **overrides) -> Settings:
    return Settings(
        state_dir=state_dir, source=FAKE_SOURCE, llm=llm_settings(), **overrides
    )


def descriptor(filename: str, **overrides) -> FileDescriptor:
    values = {
        "file_id": filename,
        "filename": filename,
        "mime_type": MIME_TYPES[Path(filename).suffix],
        "access": Access.PUBLIC,
    }
    return FileDescriptor(**{**values, **overrides})


def write_selection(version_dir: Path, *files: FileDescriptor) -> Selection:
    """Record a version's selected files, choosing the strategy by extension."""
    selection = Selection(STRATEGIES[Path(files[0].filename).suffix], files)
    version_dir.mkdir(parents=True, exist_ok=True)
    (version_dir / FILES_FILENAME).write_text(json.dumps(selection.to_dict()))
    return selection


def write_page_files(version_dir, files, pages):
    """Write extracted page Markdown as the ALTO or PDF strategy would.

    ``files`` are (filename, access) pairs, one per page in order; ``pages``
    maps the files that have text to their (page, text).
    """
    write_selection(
        version_dir,
        *(
            descriptor(filename, access=access, page=number)
            for number, (filename, access) in enumerate(files, 1)
        ),
    )
    version_dir.joinpath("metadata.json").write_text("{}")
    markdown = version_dir / "markdown"
    markdown.mkdir()
    manifest = {}
    for source_file, (page, text) in pages.items():
        name = Path(source_file).with_suffix(".md").name
        markdown.joinpath(name).write_text(text)
        manifest[name] = (
            {
                "pages": [{"page": page, "start": 0, "end": len(text)}],
                "source_file": source_file,
            }
            if source_file.endswith(".pdf")
            else {"page": page, "source_file": source_file}
        )
    markdown.joinpath("pages.json").write_text(json.dumps(manifest))


def write_pdf_object(version_dir):
    """Write a PDF object as the PDF strategy extracts it.

    Two multi-page PDFs sit in consecutive page resources, followed by a
    one-page PDF. Pages are long enough that chunks span page breaks.
    """
    files = {"report.pdf": 3, "appendix.pdf": 2, "letter.pdf": 1}
    write_selection(
        version_dir,
        *(descriptor(name, page=number) for number, name in enumerate(files, 1)),
    )
    version_dir.joinpath("metadata.json").write_text(
        json.dumps({"title_tesi": "Annual report", "date_ssim": ["1999"]})
    )
    markdown = version_dir / "markdown"
    markdown.mkdir()
    manifest = {}
    for structural_page, (source_file, page_count) in enumerate(files.items(), 1):
        text, ranges = "", []
        for internal_page in range(1, page_count + 1):
            body = "".join(
                f"Paragraph {index} of {source_file} page {internal_page}.\n\n"
                for index in range(40)
            )
            page = str(structural_page if page_count == 1 else internal_page)
            ranges.append(
                {"page": page, "start": len(text), "end": len(text) + len(body)}
            )
            text += body
        name = Path(source_file).with_suffix(".md").name
        markdown.joinpath(name).write_text(text)
        manifest[name] = {"pages": ranges, "source_file": source_file}
    markdown.joinpath("pages.json").write_text(json.dumps(manifest))


class StreamingResponse:
    def __init__(
        self, content: bytes, status_code: int = 200, headers: dict | None = None
    ):
        self.content = content
        self.status_code = status_code
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def iter_content(self, chunk_size: int):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]


def cocina(version=1, digest="abc"):
    """A minimal Cocina record with one world-readable PDF."""
    return {
        "externalIdentifier": f"druid:{DRUID}",
        "type": "https://cocina.sul.stanford.edu/models/document",
        "version": version,
        "description": {"title": [{"value": "Example"}]},
        "structural": {
            "contains": [
                {
                    "type": "https://cocina.sul.stanford.edu/models/resources/file",
                    "structural": {
                        "contains": [
                            {
                                "externalIdentifier": "file:1",
                                "filename": "example.pdf",
                                "hasMimeType": "application/pdf",
                                "access": {"view": "world"},
                                "size": 3,
                                "version": 1,
                                "hasMessageDigests": [
                                    {"type": "sha1", "digest": digest}
                                ],
                            }
                        ]
                    },
                }
            ]
        },
    }


def paged_cocina(*files, object_type="book"):
    """Return Cocina with one page resource per (filename, view) pair."""
    return {
        "type": f"https://cocina.sul.stanford.edu/models/{object_type}",
        "structural": {
            "contains": [
                {
                    "type": "https://cocina.sul.stanford.edu/models/resources/page",
                    "structural": {
                        "contains": [
                            {
                                "filename": filename,
                                "hasMimeType": (
                                    "application/pdf"
                                    if filename.endswith(".pdf")
                                    else "application/xml"
                                ),
                                "use": "transcription",
                                "access": {"view": view},
                            }
                        ]
                    },
                }
                for filename, view in files
            ]
        },
    }
