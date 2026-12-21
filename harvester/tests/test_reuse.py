"""Metadata-only changes should not redo file-derived work."""

import json
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from searchlight_harvest.core import directory_fingerprint
from searchlight_harvest.embed import (
    SIGNATURE_METADATA_KEY,
    Embedder,
    retrieval_document,
)
from searchlight_harvest.extract_text import REUSE_MARKER, TextExtractor
from tests.support import descriptor, llm_settings, write_selection


def write_extraction_inputs(version_dir: Path, content: bytes, page=None) -> None:
    write_selection(version_dir, descriptor("document.pdf", page=page))
    version_dir.joinpath("metadata.json").write_text("{}")
    version_dir.joinpath("files").mkdir()
    version_dir.joinpath("files", "document.pdf").write_bytes(content)


def extract(version_dir: Path, text: str = "PDF text") -> Path:
    with patch(
        "searchlight_harvest.extract_pdf.pymupdf4llm.to_markdown", return_value=text
    ):
        return TextExtractor(llm_settings()).run(
            version_dir, directory_fingerprint(version_dir / "files")
        )


def test_extraction_is_reused_when_files_and_pages_match(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    write_extraction_inputs(old, b"pdf")
    extract(old)
    write_extraction_inputs(new, b"pdf")
    extractor = TextExtractor(llm_settings())
    files_fp = directory_fingerprint(new / "files")

    reuse = extractor.reusable_output(new, files_fp)
    with patch("searchlight_harvest.extract_pdf.pymupdf4llm.to_markdown") as convert:
        output = extractor.run(new, files_fp, reuse_from=reuse)

    assert reuse == old / "markdown"
    convert.assert_not_called()
    assert output.joinpath("document.md").read_text() == "PDF text"
    assert output.joinpath(REUSE_MARKER).exists()


def test_extraction_is_not_reused_when_files_differ(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    write_extraction_inputs(old, b"pdf")
    extract(old)
    write_extraction_inputs(new, b"changed pdf")

    assert (
        TextExtractor(llm_settings()).reusable_output(
            new, directory_fingerprint(new / "files")
        )
        is None
    )


def test_extraction_is_not_reused_when_page_numbers_differ(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    write_extraction_inputs(old, b"pdf", page=1)
    extract(old)
    write_extraction_inputs(new, b"pdf", page=2)

    assert (
        TextExtractor(llm_settings()).reusable_output(
            new, directory_fingerprint(new / "files")
        )
        is None
    )


def test_interrupted_extraction_is_not_offered_for_reuse(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    write_extraction_inputs(old, b"pdf")
    extract(old).joinpath(REUSE_MARKER).unlink()
    write_extraction_inputs(new, b"pdf")

    assert (
        TextExtractor(llm_settings()).reusable_output(
            new, directory_fingerprint(new / "files")
        )
        is None
    )


def embed(version_dir: Path, title: str, texts: list[str]):
    version_dir.mkdir(parents=True, exist_ok=True)
    version_dir.joinpath("metadata.json").write_text(
        json.dumps({"title_display_tesi": title})
    )
    pq.write_table(
        pa.Table.from_pylist([{"text": text} for text in texts]),
        version_dir / "chunks.parquet",
    )
    with patch.object(
        Embedder,
        "embed_batch",
        side_effect=lambda batch: [[0.5] * 768 for _ in batch],
    ) as embed_batch:
        Embedder(llm_settings()).run(version_dir)
    return embed_batch


def test_embeddings_are_reused_for_identical_retrieval_text(tmp_path):
    embed(tmp_path / "old", "Title", ["old metadata", "body"])

    embed_batch = embed(tmp_path / "new", "Title", ["new metadata", "body"])

    embed_batch.assert_called_once()
    assert embed_batch.call_args.args[0] == [
        retrieval_document("Title", "new metadata")
    ]
    assert pq.read_table(tmp_path / "new" / "embeddings.parquet").num_rows == 2


def test_title_change_reembeds_every_chunk(tmp_path):
    embed(tmp_path / "old", "Title", ["metadata", "body"])

    embed_batch = embed(tmp_path / "new", "New title", ["metadata", "body"])

    assert len(embed_batch.call_args.args[0]) == 2


def test_embeddings_with_another_signature_are_not_reused(tmp_path):
    embed(tmp_path / "old", "Title", ["metadata", "body"])
    old = tmp_path / "old" / "embeddings.parquet"
    pq.write_table(
        pq.read_table(old).replace_schema_metadata(
            {SIGNATURE_METADATA_KEY: b"other-model"}
        ),
        old,
    )

    embed_batch = embed(tmp_path / "new", "Title", ["metadata", "body"])

    assert len(embed_batch.call_args.args[0]) == 2
