"""An in-memory source, proving the pipeline needs nothing repository-specific."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator

from searchlight_harvest.core import fingerprint
from searchlight_harvest.source import (
    Access,
    FileDescriptor,
    MetadataResponse,
    Selection,
    Source,
    Strategy,
    Validators,
)

FAKE_SOURCE = "tests.fake_source:FakeSource"

CAPTIONS = (
    "WEBVTT\n\n"
    "00:00:01.000 --> 00:00:04.000\n<v Ada>Welcome to the harbor archive.\n\n"
    "00:00:04.000 --> 00:00:09.500\nWe begin with the lighthouse.\n"
)


def alto(text: str) -> str:
    return (
        '<alto xmlns="http://www.loc.gov/standards/alto/ns-v2#"><Layout><Page>'
        f'<TextLine><String CONTENT="{text}"/></TextLine>'
        "</Page></Layout></alto>"
    )


RECORDS = {
    "obj-1": {
        "title": "Harbor oral history",
        "subjects": ["Harbors"],
        "files": [
            {"name": "interview.mp4", "mime": "video/mp4", "access": "restricted"},
            {
                "name": "interview.vtt",
                "mime": "text/vtt",
                "access": "public",
                "content": CAPTIONS,
                "media": "interview.mp4",
            },
        ],
    },
    "obj-2": {
        "title": "Ship log",
        "files": [
            {
                "name": f"page-{page}.xml",
                "mime": "application/xml",
                "access": "public" if page < 3 else "restricted",
                "content": alto(f"Entry for day {page}"),
                "page": page,
            }
            for page in (1, 2, 3)
        ],
    },
}

STRATEGIES = {"text/vtt": Strategy.CAPTIONS, "application/xml": Strategy.ALTO}


class FakeSource(Source):
    selection_signature = "fake-selection-v1"
    metadata_signature = "fake-metadata-v1"

    def __init__(self, records: dict | None = None) -> None:
        self.records = RECORDS if records is None else records

    def normalize_id(self, value: str) -> str | None:
        value = value.strip()
        return value if re.fullmatch(r"obj-\d+", value) else None

    def fetch_metadata(
        self, object_id: str, validators: Validators | None
    ) -> MetadataResponse:
        record = self.records[object_id]
        etag = fingerprint(record)
        if validators and validators.etag == etag:
            return MetadataResponse(None, Validators(etag))
        return MetadataResponse(record, Validators(etag))

    def list_files(self, object_id: str, record: dict) -> list[FileDescriptor]:
        descriptors = []
        for file in record["files"]:
            content = file.get("content", "").encode()
            descriptors.append(
                FileDescriptor(
                    file_id=file["name"],
                    filename=file["name"],
                    mime_type=file["mime"],
                    access=Access(file["access"]),
                    size=len(content),
                    checksums={"sha256": hashlib.sha256(content).hexdigest()},
                    page=file.get("page"),
                    media_filename=file.get("media"),
                )
            )
        return descriptors

    def select_files(self, record: dict, files: list[FileDescriptor]) -> Selection:
        text = [file for file in files if file.mime_type in STRATEGIES]
        return Selection(STRATEGIES[text[0].mime_type], tuple(text))

    def stream_file(self, object_id: str, file: FileDescriptor) -> Iterator[bytes]:
        for item in self.records[object_id]["files"]:
            if item["name"] == file.filename:
                yield item["content"].encode()

    def map_metadata(self, object_id: str, record: dict) -> dict:
        return {
            "title_display_tesi": [record["title"]],
            "topic_ssim": record.get("subjects", []),
        }
