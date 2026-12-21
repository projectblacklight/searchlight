import json
import shutil
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from searchlight_harvest.core import StageError, TransientStageError
from searchlight_harvest.source import Access, Derivative, Strategy, Validators
from searchlight_harvest.sources.stanford import (
    DEFAULT_TRAJECT_CONFIG,
    DEFAULT_TRAJECT_GEMFILE,
    IIIF_LONG_EDGE,
    StanfordSource,
)
from tests.support import DRUID, StreamingResponse, cocina, paged_cocina

FIXTURES = Path(__file__).parent / "fixtures"
IMAGE_TYPE = "https://cocina.sul.stanford.edu/models/image"
JPEG = b"\xff\xd8\xff\xe0jpeg"


@pytest.fixture
def http():
    return Mock()


@pytest.fixture
def source(http):
    return StanfordSource(http=http, environ={})


def selected(source, record):
    selection = source.select_files(record, source.list_files(DRUID, record))
    return selection.strategy, [file.filename for file in selection.files]


def response(status, *, data=None, headers=None):
    result = Mock(status_code=status, headers=headers or {})
    result.json.return_value = data
    return result


def page_resource(number, *, include_alto):
    files = [
        {
            "externalIdentifier": f"file:page-pdf-{number}",
            "filename": f"page-{number}.pdf",
            "hasMimeType": "application/pdf",
            "access": {"view": "world"},
        }
    ]
    if include_alto:
        files.append(
            {
                "externalIdentifier": f"file:page-alto-{number}",
                "filename": f"page-{number}.xml",
                "hasMimeType": "application/xml",
                "access": {"view": "world"},
                "use": "transcription",
            }
        )
    return {
        "externalIdentifier": f"resource:page-{number}",
        "type": "https://cocina.sul.stanford.edu/models/resources/page",
        "structural": {"contains": files},
    }


def object_pdf_resource(filename="full.pdf", use=None, view="world"):
    pdf = {
        "externalIdentifier": f"file:{filename}",
        "filename": filename,
        "hasMimeType": "application/pdf",
        "access": {"view": view},
    }
    if use:
        pdf["use"] = use
    return {
        "type": "https://cocina.sul.stanford.edu/models/resources/object",
        "structural": {"contains": [pdf]},
    }


def media_resource(number, captions, kind="video"):
    """A media resource with captions given as (filename, language, view)."""
    files = [
        {
            "externalIdentifier": f"file:{kind}-{number}",
            "filename": f"{kind}-{number}.mp4",
            "hasMimeType": f"{kind}/mp4",
            "access": {"view": "world"},
        }
    ]
    files += [
        {
            "externalIdentifier": f"file:{filename}",
            "filename": filename,
            "hasMimeType": "text/vtt",
            "use": "caption",
            "languageTag": language,
            "access": {"view": view},
        }
        for filename, language, view in captions
    ]
    return {
        "externalIdentifier": f"resource:{kind}-{number}",
        "type": f"https://cocina.sul.stanford.edu/models/resources/{kind}",
        "structural": {"contains": files},
    }


def image_file(name, *, width=5993, height=4806, view="world"):
    return {
        "externalIdentifier": f"file:{name}",
        "filename": name,
        "hasMimeType": "image/jp2",
        "size": 5_000_000,
        "access": {"view": view},
        "presentation": {"width": width, "height": height},
        "hasMessageDigests": [{"type": "sha1", "digest": f"sha1-{name}"}],
    }


def image_cocina(*files, object_type=IMAGE_TYPE):
    return {
        "type": object_type,
        "structural": {
            "contains": [
                {
                    "type": "https://cocina.sul.stanford.edu/models/resources/image",
                    "externalIdentifier": f"resource:{index}",
                    "structural": {"contains": [file]},
                }
                for index, file in enumerate(files)
            ]
        },
    }


class TestIdentifiers:
    def test_normalizes_druids_and_rejects_other_values(self, source):
        assert source.normalize_id(" druid:AB123CD4567 ") == "ab123cd4567"
        assert source.normalize_id("ab123cd4567") == "ab123cd4567"
        assert source.normalize_id("identifier") is None


class TestFetchMetadata:
    def test_fetches_the_purl_record_with_its_validators(self, source, http):
        http.get.return_value = response(
            200, data=cocina(), headers={"ETag": 'W/"new"'}
        )

        result = source.fetch_metadata(DRUID, None)

        assert result.record == cocina()
        assert result.validators == Validators('W/"new"', None)
        http.get.assert_called_once_with(
            f"https://purl.stanford.edu/{DRUID}.json", headers={}, timeout=60
        )

    def test_prefers_the_etag_for_a_conditional_request(self, source, http):
        http.get.return_value = response(304, headers={"ETag": 'W/"old"'})

        result = source.fetch_metadata(DRUID, Validators('W/"old"', "Wed"))

        assert result.record is None
        assert http.get.call_args.kwargs["headers"] == {"If-None-Match": 'W/"old"'}
        http.get.return_value.json.assert_not_called()

    def test_uses_last_modified_without_an_etag(self, source, http):
        http.get.return_value = response(304)

        source.fetch_metadata(DRUID, Validators(None, "Wed, 29 Jul 2026"))

        assert http.get.call_args.kwargs["headers"] == {
            "If-Modified-Since": "Wed, 29 Jul 2026"
        }

    def test_server_errors_are_transient(self, source, http):
        http.get.return_value = response(503)
        with pytest.raises(TransientStageError, match="PURL HTTP 503"):
            source.fetch_metadata(DRUID, None)

    def test_not_found_is_permanent(self, source, http):
        http.get.return_value = response(404)
        with pytest.raises(StageError, match="PURL HTTP 404") as raised:
            source.fetch_metadata(DRUID, None)
        assert not isinstance(raised.value, TransientStageError)

    def test_rejects_a_record_for_another_object(self, source, http):
        http.get.return_value = response(200, data=cocina())
        with pytest.raises(StageError, match="does not match"):
            source.fetch_metadata("bb005wc0080", None)


class TestListFiles:
    def test_describes_identity_access_and_checksums(self, source):
        [file] = source.list_files(DRUID, cocina())

        assert (file.file_id, file.filename, file.mime_type) == (
            "file:1",
            "example.pdf",
            "application/pdf",
        )
        assert file.access is Access.PUBLIC
        assert (file.size, dict(file.checksums), file.version) == (
            3,
            {"sha1": "abc"},
            "1",
        )

    def test_maps_access_views(self, source):
        data = cocina()
        template = data["structural"]["contains"][0]["structural"]["contains"][0]
        files = [
            {**template, "filename": f"{view}.pdf", "access": {"view": view}}
            for view in ["world", "stanford", "location-based", "dark"]
        ]
        unknown = {**template, "filename": "unknown.pdf"}
        del unknown["access"]
        data["structural"]["contains"][0]["structural"]["contains"] = [
            *files,
            unknown,
        ]

        assert {
            file.filename: file.access for file in source.list_files(DRUID, data)
        } == {
            "world.pdf": Access.PUBLIC,
            "stanford.pdf": Access.RESTRICTED,
            "location-based.pdf": Access.UNAVAILABLE,
            "dark.pdf": Access.UNAVAILABLE,
            "unknown.pdf": Access.UNAVAILABLE,
        }

    def test_numbers_the_files_of_page_resources(self, source):
        data = cocina()
        data["structural"]["contains"] = [
            page_resource(1, include_alto=True),
            object_pdf_resource(),
            page_resource(2, include_alto=False),
        ]

        assert {
            file.filename: file.page for file in source.list_files(DRUID, data)
        } == {"page-1.pdf": 1, "page-1.xml": 1, "full.pdf": None, "page-2.pdf": 2}

    def test_numbers_image_resources_of_image_objects_like_pages(self, source):
        files = source.list_files(
            DRUID, image_cocina(image_file("first.jp2"), image_file("second.jp2"))
        )
        assert [file.page for file in files] == [1, 2]

    def test_requests_image_derivatives_that_fit_the_long_edge(self, source):
        files = source.list_files(
            DRUID,
            image_cocina(
                image_file("big.jp2"), image_file("small.jp2", width=800, height=600)
            ),
        )

        assert [file.derivative for file in files] == [
            Derivative("big.jpg", f"!{IIIF_LONG_EDGE},{IIIF_LONG_EDGE}"),
            Derivative("small.jpg", "full"),
        ]

    def test_captions_name_the_media_file_the_viewer_plays(self, source):
        data = cocina()
        resource = media_resource(1, [("audio.vtt", "en", "world")], kind="audio")
        resource["structural"]["contains"][0:1] = [
            {"filename": "master.wav", "hasMimeType": "audio/x-wav"},
            {"filename": "derivative.m4a", "hasMimeType": "audio/mp4"},
        ]
        data["structural"]["contains"] = [resource]

        captions = [
            file
            for file in source.list_files(DRUID, data)
            if file.mime_type == "text/vtt"
        ]
        assert [file.media_filename for file in captions] == ["derivative.m4a"]


class TestSelectFiles:
    def test_selects_only_indexable_pdfs(self, source):
        data = cocina()
        template = data["structural"]["contains"][0]["structural"]["contains"][0]
        data["structural"]["contains"][0]["structural"]["contains"] = [
            {**template, "filename": f"{view}.pdf", "access": {"view": view}}
            for view in ["world", "stanford", "location-based", "dark"]
        ]

        assert selected(source, data) == (Strategy.PDF, ["stanford.pdf", "world.pdf"])

    def test_prefers_object_pdf_over_page_pdfs(self, source):
        data = cocina()
        data["structural"]["contains"] = [
            page_resource(1, include_alto=False),
            object_pdf_resource("full-document.pdf"),
        ]
        assert selected(source, data) == (Strategy.PDF, ["full-document.pdf"])

    def test_keeps_page_pdfs_when_no_object_pdf_exists(self, source):
        data = cocina()
        data["structural"]["contains"][0]["type"] = (
            "https://cocina.sul.stanford.edu/models/resources/page"
        )
        assert selected(source, data) == (Strategy.PDF, ["example.pdf"])

    def test_book_prefers_complete_page_alto_over_pdfs(self, source):
        data = cocina()
        data["type"] = "https://cocina.sul.stanford.edu/models/book"
        data["structural"]["contains"] = [
            page_resource(1, include_alto=True),
            page_resource(2, include_alto=True),
            object_pdf_resource(),
        ]
        assert selected(source, data) == (Strategy.ALTO, ["page-1.xml", "page-2.xml"])

    def test_book_falls_back_to_object_pdf_when_page_alto_is_incomplete(self, source):
        data = cocina()
        data["type"] = "https://cocina.sul.stanford.edu/models/book"
        data["structural"]["contains"] = [
            page_resource(1, include_alto=True),
            page_resource(2, include_alto=False),
            object_pdf_resource(),
        ]
        assert selected(source, data) == (Strategy.PDF, ["full.pdf"])

    def test_book_alto_must_be_indexable(self, source):
        data = paged_cocina(("page-1.xml", "world"), ("page-2.xml", "dark"))
        assert selected(source, data) == (Strategy.PDF, [])

    def test_media_prefers_transcript_pdfs_over_captions(self, source):
        data = cocina()
        data["type"] = "https://cocina.sul.stanford.edu/models/media"
        data["structural"]["contains"] = [
            media_resource(1, [("video-1.vtt", "en", "world")]),
            media_resource(2, [("video-2.vtt", "en", "stanford")]),
            object_pdf_resource("transcript.pdf", use="transcription"),
            object_pdf_resource("release.pdf"),
        ]
        assert selected(source, data) == (Strategy.PDF, ["transcript.pdf"])

    def test_media_without_a_transcript_uses_its_captions(self, source):
        data = cocina()
        data["type"] = "https://cocina.sul.stanford.edu/models/media"
        data["structural"]["contains"] = [
            media_resource(1, [("video-1.vtt", "en", "world")]),
            media_resource(2, [("video-2.vtt", "en", "stanford")]),
            media_resource(3, []),
            # A PDF that is not a transcript, such as a release form.
            object_pdf_resource("release.pdf"),
            # A transcript the pipeline may not index.
            object_pdf_resource(
                "transcript.pdf", use="transcription", view="location-based"
            ),
        ]

        selection = source.select_files(data, source.list_files(DRUID, data))

        assert selection.strategy is Strategy.CAPTIONS
        assert {file.filename: file.media_filename for file in selection.files} == {
            "video-1.vtt": "video-1.mp4",
            "video-2.vtt": "video-2.mp4",
        }

    def test_selects_one_caption_track_per_media_file_preferring_english(self, source):
        data = cocina()
        data["structural"]["contains"] = [
            media_resource(
                1,
                [
                    ("video-1-de.vtt", "de", "world"),
                    ("video-1-en.vtt", "en-US", "world"),
                ],
            ),
            media_resource(
                2, [("video-2-b.vtt", "", "world"), ("video-2-a.vtt", "", "world")]
            ),
        ]
        assert selected(source, data) == (
            Strategy.CAPTIONS,
            ["video-1-en.vtt", "video-2-a.vtt"],
        )

    def test_ignores_captions_outside_media_resources(self, source):
        data = cocina()
        data["structural"]["contains"][0]["structural"]["contains"].append(
            {
                "externalIdentifier": "file:loose",
                "filename": "loose.vtt",
                "hasMimeType": "text/vtt",
                "access": {"view": "world"},
            }
        )
        assert selected(source, data) == (Strategy.PDF, ["example.pdf"])

    def test_image_object_selects_its_indexable_jp2s(self, source):
        data = image_cocina(
            image_file("b.jp2"),
            image_file("a.jp2"),
            image_file("dark.jp2", view="dark"),
        )
        assert selected(source, data) == (
            Strategy.IMAGE_DESCRIPTION,
            ["a.jp2", "b.jp2"],
        )

    def test_jp2s_of_other_object_types_are_not_selected(self, source):
        data = image_cocina(
            image_file("page.jp2"),
            object_type="https://cocina.sul.stanford.edu/models/book",
        )
        assert selected(source, data) == (Strategy.PDF, [])


class TestStreamFile:
    def test_streams_a_stacks_file(self, source, http):
        http.get.return_value = StreamingResponse(b"pdf content")
        [file] = source.list_files(DRUID, cocina())

        assert b"".join(source.stream_file(DRUID, file)) == b"pdf content"
        http.get.assert_called_once_with(
            f"https://stacks.stanford.edu/file/{DRUID}/example.pdf",
            headers={},
            timeout=120,
            stream=True,
            allow_redirects=False,
        )

    def test_sends_the_stacks_token(self, http):
        source = StanfordSource(http=http, environ={"STACKS_TOKEN": "secret"})
        http.get.return_value = StreamingResponse(b"pdf")
        [file] = source.list_files(DRUID, cocina())

        list(source.stream_file(DRUID, file))

        assert http.get.call_args.kwargs["headers"] == {
            "Authorization": "Bearer secret"
        }

    def test_redirect_reports_authentication_required(self, source, http):
        location = f"https://stacks.stanford.edu/file/auth/{DRUID}/example.pdf"
        http.get.return_value = StreamingResponse(
            b"", status_code=302, headers={"Location": location}
        )
        [file] = source.list_files(DRUID, cocina())

        with pytest.raises(
            StageError, match=r"Stacks requires authentication for example\.pdf"
        ) as raised:
            list(source.stream_file(DRUID, file))
        assert f"HTTP 302 redirect to {location}" in str(raised.value)

    def test_fetches_a_iiif_derivative_of_an_image(self, source, http):
        http.get.return_value = StreamingResponse(JPEG)
        [file] = source.list_files(
            DRUID, image_cocina(image_file("HopkinsMarineStation0000231.jp2"))
        )

        assert b"".join(source.stream_file(DRUID, file)) == JPEG
        assert http.get.call_args.args[0] == (
            "https://stacks.stanford.edu/image/iiif/"
            f"{DRUID}%2FHopkinsMarineStation0000231/full/!1536,1536/0/default.jpg"
        )

    def test_rejects_a_derivative_that_is_not_jpeg(self, source, http):
        http.get.return_value = StreamingResponse(b"<html>error</html>")
        [file] = source.list_files(DRUID, image_cocina(image_file("a.jp2")))

        with pytest.raises(StageError, match="not a JPEG"):
            list(source.stream_file(DRUID, file))


class TestMapMetadata:
    def test_runs_traject_with_the_gem_configuration(self, source):
        metadata = {"id": [DRUID], "abstract_tesi": ["before\u2028after"]}
        result = Mock(
            returncode=0, stdout=json.dumps(metadata, ensure_ascii=False), stderr=""
        )

        with patch(
            "searchlight_harvest.sources.stanford.subprocess.run", return_value=result
        ) as run:
            assert source.map_metadata(DRUID, cocina()) == metadata

        command = run.call_args.args[0]
        assert command == [
            "bundle",
            "exec",
            "traject",
            "-c",
            str(DEFAULT_TRAJECT_CONFIG),
        ]
        assert run.call_args.kwargs["env"]["BUNDLE_GEMFILE"] == str(
            DEFAULT_TRAJECT_GEMFILE
        )
        assert DEFAULT_TRAJECT_CONFIG.exists()
        assert DEFAULT_TRAJECT_GEMFILE.exists()

    def test_configuration_paths_can_be_overridden(self, http):
        source = StanfordSource(
            http=http,
            environ={
                "SEARCHLIGHT_TRAJECT_CONFIG": "/etc/traject.rb",
                "SEARCHLIGHT_TRAJECT_GEMFILE": "/etc/Gemfile",
            },
        )
        assert source.traject_config == Path("/etc/traject.rb")
        assert source.traject_gemfile == Path("/etc/Gemfile")

    def test_network_failures_in_traject_are_transient(self, source):
        result = Mock(returncode=1, stdout="", stderr="Faraday::ConnectionFailed")
        with (
            patch(
                "searchlight_harvest.sources.stanford.subprocess.run",
                return_value=result,
            ),
            pytest.raises(TransientStageError, match="Traject dependency failed"),
        ):
            source.map_metadata(DRUID, cocina())

    @pytest.mark.skipif(shutil.which("bundle") is None, reason="requires Ruby")
    def test_maps_a_real_record(self, source):
        record = json.loads((FIXTURES / "zd240tq9137.json").read_text())

        metadata = source.map_metadata("zd240tq9137", record)

        assert metadata["id"] == ["zd240tq9137"]
        assert metadata["title_display_tesi"] == [
            "Intermarriage and the Jewish Future: A National Study in Summary"
        ]
        assert "cocina_ss" in metadata
