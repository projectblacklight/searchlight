"""The Stanford Digital Repository, read through PURL and Stacks.

Object metadata is the public Cocina JSON at
``https://purl.stanford.edu/<druid>.json``. Files download from Stacks, and
images of image objects are fetched as IIIF JPEG derivatives. Files whose
Cocina ``access.view`` is ``stanford`` need a Stacks service token in
``STACKS_TOKEN``. Metadata is mapped to Solr fields by the Traject
configuration in the Searchlight gem.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import requests

from ..core import StageError, TransientStageError
from ..source import (
    Access,
    Derivative,
    FileDescriptor,
    MetadataResponse,
    Selection,
    Source,
    Strategy,
    Validators,
)

PURL_URL = "https://purl.stanford.edu"
STACKS_URL = "https://stacks.stanford.edu"
DRUID_RE = re.compile(r"^(?:druid:)?([a-z]{2}\d{3}[a-z]{2}\d{4})$", re.IGNORECASE)

# Cocina file access.view values whose content may be indexed.
ACCESS_BY_VIEW = {"world": Access.PUBLIC, "stanford": Access.RESTRICTED}
# Image objects are described from a IIIF derivative instead of the full JP2.
# 1536px on the long edge keeps typed captions legible while staying small.
IIIF_LONG_EDGE = 1536
JPEG_MAGIC = b"\xff\xd8\xff"
PDF_MIME_TYPE = "application/pdf"
XML_MIME_TYPES = {"application/xml", "text/xml"}
JP2_MIME_TYPE = "image/jp2"
CAPTION_MIME_TYPE = "text/vtt"
MEDIA_MIME_PREFIXES = ("audio/", "video/")
# The files sul-embed plays for each resource type (its primary_mimetypes
# setting), so caption chunks name the file a viewer selects by filename.
PLAYABLE_MIME_TYPES = {
    "audio": {"audio/aac", "audio/mpeg", "audio/mp4"},
    "video": {"video/mp4", "video/quicktime"},
}
ENGLISH_LANGUAGE_TAGS = {"en", "eng"}

# The Searchlight gem holds the Traject configuration. These defaults find it
# in a checkout of the repository; installed elsewhere, set the variables.
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TRAJECT_CONFIG = (
    REPOSITORY_ROOT
    / "lib"
    / "searchlight"
    / "sources"
    / "stanford"
    / "traject_config.rb"
)
DEFAULT_TRAJECT_GEMFILE = REPOSITORY_ROOT / "harvester" / "Gemfile"
TRANSIENT_TRAJECT_ERRORS = (
    "connectionfailed",
    "timed out",
    "timeout",
    "temporary failure",
    "getaddrinfo",
)


def object_type(record: dict) -> str:
    return str(record.get("type", "")).rsplit("/", 1)[-1]


def iiif_size(presentation: dict) -> str:
    """Return the IIIF size parameter that fits an image in IIIF_LONG_EDGE.

    IIIF Image API 2 may upscale with ``!w,h``, so images that already fit
    are requested at full size.
    """
    width, height = presentation.get("width"), presentation.get("height")
    if width and height and max(width, height) <= IIIF_LONG_EDGE:
        return "full"
    return f"!{IIIF_LONG_EDGE},{IIIF_LONG_EDGE}"


@dataclass(frozen=True)
class _CocinaFile:
    node: dict
    resource_id: str
    resource_type: str
    page: int | None


def _cocina_files(record: dict) -> list[_CocinaFile]:
    """Walk structural metadata, numbering page resources in order.

    Each image resource of an image object is numbered like a page.
    """
    paged_types = {"page", "image"} if object_type(record) == "image" else {"page"}
    found: list[_CocinaFile] = []
    page_number = 0
    for number, resource in enumerate(
        record.get("structural", {}).get("contains", []), start=1
    ):
        resource_type = str(resource.get("type", "")).rsplit("/", 1)[-1]
        resource_id = str(resource.get("externalIdentifier") or f"resource:{number}")
        page = None
        if resource_type in paged_types:
            page_number += 1
            page = page_number
        found.extend(
            _CocinaFile(node, resource_id, resource_type, page)
            for node in resource.get("structural", {}).get("contains", [])
            if node.get("filename")
        )
    return found


def _playable_media(files: list[_CocinaFile]) -> dict[str, str]:
    """Map each resource with audio or video to the file a viewer plays."""
    media: dict[str, list[tuple[str, str]]] = {}
    playable: dict[str, set[str]] = {}
    for item in files:
        mime_type = str(item.node.get("hasMimeType", "")).lower()
        if mime_type.startswith(MEDIA_MIME_PREFIXES):
            media.setdefault(item.resource_id, []).append(
                (item.node["filename"], mime_type)
            )
            playable[item.resource_id] = PLAYABLE_MIME_TYPES.get(
                item.resource_type, set()
            )
    return {
        resource_id: next(
            (
                filename
                for filename, mime_type in candidates
                if mime_type in playable[resource_id]
            ),
            candidates[0][0],
        )
        for resource_id, candidates in media.items()
    }


def _sorted(files: list[FileDescriptor]) -> tuple[FileDescriptor, ...]:
    return tuple(sorted(files, key=lambda file: (file.filename, file.file_id)))


def _caption_rank(file: FileDescriptor) -> tuple[bool, str]:
    """Order a resource's caption tracks: English first, then by filename."""
    language = (file.language or "").split("-", 1)[0]
    return (language not in ENGLISH_LANGUAGE_TAGS, file.filename)


class StanfordSource(Source):
    """Harvest SDR objects from PURL and Stacks."""

    selection_signature = (
        "image-iiif-v1-prefer-complete-book-alto-v2-then-transcript-pdf-or-vtt-v1"
        "-indexable-access"
    )
    metadata_signature = "traject-stanford-v1"
    metadata_text_excluded_fields = frozenset({"cocina_ss", "all_search_tesi"})

    def __init__(
        self,
        *,
        http: requests.Session | None = None,
        environ: Mapping[str, str] = os.environ,
    ) -> None:
        self.http = http or requests.Session()
        token = environ.get("STACKS_TOKEN")
        # Sent per request so the token never reaches other hosts on the session.
        self.stacks_headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.traject_config = Path(
            environ.get("SEARCHLIGHT_TRAJECT_CONFIG", DEFAULT_TRAJECT_CONFIG)
        )
        self.traject_gemfile = Path(
            environ.get("SEARCHLIGHT_TRAJECT_GEMFILE", DEFAULT_TRAJECT_GEMFILE)
        )

    def normalize_id(self, value: str) -> str | None:
        match = DRUID_RE.match(value.strip())
        return match.group(1).lower() if match else None

    def fetch_metadata(
        self, object_id: str, validators: Validators | None
    ) -> MetadataResponse:
        headers = {}
        if validators and validators.etag:
            headers["If-None-Match"] = validators.etag
        elif validators and validators.last_modified:
            headers["If-Modified-Since"] = validators.last_modified
        response = self.http.get(
            f"{PURL_URL}/{object_id}.json", headers=headers, timeout=60
        )
        returned = Validators(
            response.headers.get("ETag"), response.headers.get("Last-Modified")
        )
        if response.status_code == 304:
            return MetadataResponse(None, returned)
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientStageError(f"PURL HTTP {response.status_code}")
        if response.status_code != 200:
            raise StageError(f"PURL HTTP {response.status_code}")
        try:
            record = response.json()
        except ValueError as exc:
            raise StageError(f"Invalid Cocina JSON: {exc}") from exc
        if record.get("externalIdentifier") != f"druid:{object_id}":
            raise StageError("Cocina externalIdentifier does not match requested druid")
        return MetadataResponse(record, returned)

    def list_files(self, object_id: str, record: dict) -> list[FileDescriptor]:
        files = _cocina_files(record)
        media = _playable_media(files)
        is_image_object = object_type(record) == "image"
        descriptors = []
        for item in files:
            node = item.node
            mime_type = str(node.get("hasMimeType", "")).lower()
            view = str((node.get("access") or {}).get("view", "")).lower()
            filename = node["filename"]
            descriptors.append(
                FileDescriptor(
                    file_id=str(node.get("externalIdentifier") or filename),
                    filename=filename,
                    mime_type=mime_type,
                    access=ACCESS_BY_VIEW.get(view, Access.UNAVAILABLE),
                    use=str(node.get("use", "")).lower() or None,
                    size=node.get("size"),
                    checksums={
                        digest["type"]: digest["digest"]
                        for digest in node.get("hasMessageDigests", [])
                    },
                    version=(
                        str(node["version"])
                        if node.get("version") is not None
                        else None
                    ),
                    page=item.page,
                    resource_id=item.resource_id,
                    resource_type=item.resource_type,
                    language=str(node.get("languageTag") or "").lower() or None,
                    media_filename=(
                        media.get(item.resource_id)
                        if mime_type == CAPTION_MIME_TYPE
                        else None
                    ),
                    derivative=(
                        Derivative(
                            f"{Path(filename).stem}.jpg",
                            iiif_size(node.get("presentation") or {}),
                        )
                        if is_image_object and mime_type == JP2_MIME_TYPE
                        else None
                    ),
                )
            )
        return descriptors

    def select_files(self, record: dict, files: list[FileDescriptor]) -> Selection:
        """Choose the sources to index for an object.

        Image objects use their JP2 images. Books with complete page-level ALTO
        use the ALTO. Objects whose audio or video files have caption tracks
        use their transcript PDFs (PDFs with use "transcription") when they
        have any, and otherwise the captions: one track per media file,
        English preferred. Their other PDFs, such as release forms, are not
        indexed. All other objects use their PDFs, preferring whole-object
        PDFs to page PDFs.
        """
        indexable = [file for file in files if file.access is not Access.UNAVAILABLE]
        if object_type(record) == "image" and (
            images := [file for file in indexable if file.mime_type == JP2_MIME_TYPE]
        ):
            return Selection(Strategy.IMAGE_DESCRIPTION, _sorted(images))

        if object_type(record) == "book" and (alto := self._complete_alto(files)):
            return Selection(Strategy.ALTO, _sorted(alto))

        tracks: dict[str, list[FileDescriptor]] = {}
        for file in indexable:
            if file.mime_type == CAPTION_MIME_TYPE and file.media_filename:
                tracks.setdefault(file.resource_id, []).append(file)
        pdfs = [file for file in indexable if file.mime_type == PDF_MIME_TYPE]
        if tracks:
            transcripts = [file for file in pdfs if file.use == "transcription"]
            if transcripts:
                return Selection(Strategy.PDF, _sorted(transcripts))
            captions = [min(track, key=_caption_rank) for track in tracks.values()]
            return Selection(Strategy.CAPTIONS, _sorted(captions))

        if any(file.resource_type == "object" for file in pdfs):
            pdfs = [file for file in pdfs if file.resource_type != "page"]
        return Selection(Strategy.PDF, _sorted(pdfs))

    @staticmethod
    def _complete_alto(files: list[FileDescriptor]) -> list[FileDescriptor]:
        """Return one indexable ALTO file per page resource, or none."""
        pages = {file.resource_id for file in files if file.resource_type == "page"}
        alto: dict[str, list[FileDescriptor]] = {}
        for file in files:
            if (
                file.resource_type == "page"
                and file.mime_type in XML_MIME_TYPES
                and file.use == "transcription"
                and file.access is not Access.UNAVAILABLE
            ):
                alto.setdefault(file.resource_id, []).append(file)
        if not pages or any(len(alto.get(page, [])) != 1 for page in pages):
            return []
        return [alto[page][0] for page in pages]

    def stream_file(self, object_id: str, file: FileDescriptor) -> Iterator[bytes]:
        if file.derivative:
            identifier = quote(f"{object_id}/{Path(file.filename).stem}", safe="")
            url = (
                f"{STACKS_URL}/image/iiif/{identifier}/full/"
                f"{file.derivative.spec}/0/default.jpg"
            )
        else:
            url = f"{STACKS_URL}/file/{object_id}/{quote(file.filename, safe='')}"
        name = file.local_name
        with self.http.get(
            url,
            headers=self.stacks_headers,
            timeout=120,
            stream=True,
            allow_redirects=False,
        ) as response:
            self._check_stacks_response(response, name)
            blocks = (
                block
                for block in response.iter_content(chunk_size=1024 * 1024)
                if block
            )
            if file.derivative:
                first = next(blocks, b"")
                if not first.startswith(JPEG_MAGIC):
                    raise StageError(f"IIIF response for {name} is not a JPEG")
                yield first
            yield from blocks

    @staticmethod
    def _check_stacks_response(response: requests.Response, name: str) -> None:
        if 300 <= response.status_code < 400:
            raise StageError(
                f"Stacks requires authentication for {name} "
                f"(HTTP {response.status_code} redirect to "
                f"{response.headers.get('Location')})"
            )
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientStageError(f"Stacks HTTP {response.status_code} for {name}")
        if response.status_code != 200:
            raise StageError(f"Stacks HTTP {response.status_code} for {name}")

    def map_metadata(self, object_id: str, record: dict) -> dict:
        """Run the gem's Traject configuration over the Cocina record."""
        with tempfile.TemporaryDirectory() as input_dir:
            Path(input_dir, f"{object_id}.json").write_text(
                json.dumps(record), encoding="utf-8"
            )
            env = {
                **os.environ,
                "BUNDLE_GEMFILE": str(self.traject_gemfile),
                "TRAJECT_INPUT_DIR": input_dir,
            }
            try:
                result = subprocess.run(
                    ["bundle", "exec", "traject", "-c", str(self.traject_config)],
                    cwd=self.traject_gemfile.parent,
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise StageError(
                    "bundle executable is not installed; install Ruby and run "
                    "`bundle install` in the harvester directory"
                ) from exc
        if result.returncode:
            detail = result.stderr[-2000:]
            if any(
                token in result.stderr.lower() for token in TRANSIENT_TRAJECT_ERRORS
            ):
                raise TransientStageError(f"Traject dependency failed: {detail}")
            raise StageError(f"Traject failed: {detail}")
        try:
            return json.loads(result.stdout)
        except ValueError as exc:
            raise StageError(
                f"Traject output was not one valid JSON record: {exc}"
            ) from exc

    def close(self) -> None:
        self.http.close()
