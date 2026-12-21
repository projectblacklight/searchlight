import hashlib
import json
from unittest.mock import Mock

import pytest

from searchlight_harvest.core import StageError
from searchlight_harvest.download import DERIVATIVES_FILENAME, FileDownloader
from searchlight_harvest.source import Derivative, Selection, Strategy
from tests.support import OBJECT_ID, descriptor

JPEG = b"\xff\xd8\xff\xe0jpeg"


def pdf(content: bytes, **overrides):
    return descriptor(
        "example.pdf",
        size=len(content),
        checksums={
            "sha1": hashlib.sha1(content).hexdigest(),
            "md5": hashlib.md5(content).hexdigest(),
        },
        **overrides,
    )


def image(spec="!1536,1536"):
    return descriptor(
        "HopkinsMarineStation0000231.jp2",
        size=5_000_000,
        checksums={"sha1": "abc"},
        derivative=Derivative("HopkinsMarineStation0000231.jpg", spec),
    )


def source_streaming(*contents: bytes):
    source = Mock()
    source.stream_file.side_effect = [iter([content]) for content in contents]
    return source


def download(source, version_dir, *files, **options):
    strategy = Strategy.IMAGE_DESCRIPTION if files[0].derivative else Strategy.PDF
    return FileDownloader(source, **options).run(
        OBJECT_ID, Selection(strategy, files), version_dir
    )


def test_streams_and_validates_a_file(tmp_path):
    content = b"pdf content"
    file = pdf(content)
    source = source_streaming(content)

    output = download(source, tmp_path, file)

    assert output.joinpath("example.pdf").read_bytes() == content
    source.stream_file.assert_called_once_with(OBJECT_ID, file)
    assert [path.name for path in output.iterdir()] == ["example.pdf"]


def test_mismatch_reports_every_expected_and_actual_value(tmp_path):
    expected, actual = b"expected", b"different content"

    with pytest.raises(StageError, match="Download integrity mismatch") as raised:
        download(source_streaming(actual), tmp_path, pdf(expected))

    message = str(raised.value)
    assert f"size expected={len(expected)} actual={len(actual)}" in message
    for algorithm in ("sha1", "md5"):
        assert (
            f"{algorithm} expected={hashlib.new(algorithm, expected).hexdigest()} "
            f"actual={hashlib.new(algorithm, actual).hexdigest()}"
        ) in message
    assert "invalid_file=deleted" in message
    assert list((tmp_path / "files").iterdir()) == []


def test_can_retain_an_invalid_download(tmp_path):
    actual = b"different content"

    with pytest.raises(StageError) as raised:
        download(
            source_streaming(actual),
            tmp_path,
            pdf(b"expected"),
            keep_failed_downloads=True,
        )

    invalid = tmp_path / "files" / "example.pdf.invalid"
    assert invalid.read_bytes() == actual
    assert f"invalid_file={invalid}" in str(raised.value)


def test_failed_stream_leaves_no_partial_file(tmp_path):
    source = Mock()
    source.stream_file.side_effect = StageError("HTTP 403")

    with pytest.raises(StageError, match="HTTP 403"):
        download(source, tmp_path, pdf(b"pdf"))

    assert list((tmp_path / "files").iterdir()) == []


def test_rejects_duplicate_local_names(tmp_path):
    with pytest.raises(StageError, match="duplicate"):
        download(Mock(), tmp_path, pdf(b"a"), pdf(b"b", file_id="other"))


def test_links_a_verified_file_from_a_previous_version(tmp_path):
    content = b"pdf content"
    old = tmp_path / "old" / "files"
    old.mkdir(parents=True)
    old.joinpath("example.pdf").write_bytes(content)
    source = Mock()

    output = download(source, tmp_path / "new", pdf(content))

    source.stream_file.assert_not_called()
    assert output.joinpath("example.pdf").read_bytes() == content
    assert (
        old.joinpath("example.pdf").stat().st_ino
        == output.joinpath("example.pdf").stat().st_ino
    )


def test_ignores_a_previous_file_with_a_different_digest(tmp_path):
    content = b"pdf content"
    old = tmp_path / "old" / "files"
    old.mkdir(parents=True)
    old.joinpath("example.pdf").write_bytes(b"pdf CONTENT")
    source = source_streaming(content)

    output = download(source, tmp_path / "new", pdf(content))

    source.stream_file.assert_called_once()
    assert output.joinpath("example.pdf").read_bytes() == content


def test_downloads_a_derivative_and_records_its_original(tmp_path):
    version_dir = tmp_path / OBJECT_ID / "fp1"
    source = source_streaming(JPEG)

    output = download(source, version_dir, image())

    assert {path.name for path in output.iterdir()} == {
        "HopkinsMarineStation0000231.jpg",
        DERIVATIVES_FILENAME,
    }
    assert json.loads(output.joinpath(DERIVATIVES_FILENAME).read_text()) == {
        "HopkinsMarineStation0000231.jpg": {
            "source_file": "HopkinsMarineStation0000231.jp2",
            "checksums": {"sha1": "abc"},
            "spec": "!1536,1536",
        }
    }

    download(source, version_dir, image())
    source.stream_file.assert_called_once()


def test_reuses_a_derivative_from_an_identical_earlier_version(tmp_path):
    source = source_streaming(JPEG, JPEG)
    download(source, tmp_path / OBJECT_ID / "fp1", image())

    output = download(source, tmp_path / OBJECT_ID / "fp2", image())

    source.stream_file.assert_called_once()
    assert output.joinpath("HopkinsMarineStation0000231.jpg").read_bytes() == JPEG

    download(source, tmp_path / OBJECT_ID / "fp3", image(spec="full"))
    assert source.stream_file.call_count == 2
