import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pymupdf
import pymupdf4llm

from searchlight_harvest.chunk import CHUNK_OVERLAP, CHUNK_SIZE, Chunker
from searchlight_harvest.core import StageError, fingerprint
from searchlight_harvest.create_solr_document import SolrDocumentBuilder
from searchlight_harvest.download import SourceFile
from searchlight_harvest.extract_pdf import (
    PdfExtractionStrategy,
    extract_pdf_to_markdown,
)
from searchlight_harvest.extract_text import TextExtractor
from searchlight_harvest.source import Access
from searchlight_harvest.stages import (
    ALTO_EXTRACT_SIGNATURE,
    CAPTIONS_EXTRACT_SIGNATURE,
    PDF_EXTRACT_SIGNATURE,
    StageSignatures,
)
from tests.fake_source import FakeSource
from tests.support import (
    OBJECT_ID,
    descriptor,
    llm_settings,
    write_page_files,
    write_pdf_object,
    write_selection,
)


def downloaded(version_dir, *files):
    """Write a version's selection and downloaded files: (descriptor, content)."""
    write_selection(version_dir, *(file for file, _ in files))
    version_dir.joinpath("metadata.json").write_text("{}")
    directory = version_dir / "files"
    directory.mkdir()
    for file, content in files:
        directory.joinpath(file.local_name).write_bytes(content)


def extract(version_dir):
    return TextExtractor(llm_settings()).run(version_dir, "files-fingerprint")


def write_markdown_sources(version_dir, sources):
    """Record each Markdown file's source file as an extraction would."""
    (version_dir / "markdown" / "pages.json").write_text(
        json.dumps({name: {"source_file": source} for name, source in sources.items()})
    )
    write_selection(version_dir, *(descriptor(source) for source in sources.values()))


def pdf_input(path):
    return [SourceFile(path, descriptor(path.name))]


class TextExtractorTest(unittest.TestCase):
    def test_media_extracts_caption_cues_with_speaker_breaks(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            downloaded(
                version_dir,
                (
                    descriptor("talk.vtt"),
                    (
                        "\ufeffWEBVTT\nKind: captions\nLanguage: en\n\n"
                        "NOTE produced by a captioning vendor\n\n"
                        "1\n00:00:00.500 --> 00:00:04.000\n(gentle music)\n\n"
                        "2\n00:00:05.250 --> 00:00:07.000 align:middle line:90%\n"
                        "<v ->Welcome to the</v>\n<i>program</i> &amp; panel.\n\n"
                        "3\n00:00:07.000 --> 00:00:09.000\nWe begin now.\n\n"
                        "4\n00:00:09.000 --> 00:00:10.000\nWe begin now.\n\n"
                        "5\n01:00:10.000 --> 01:00:12.500\n<v Henry>Thank you.\n"
                    ).encode(),
                ),
            )

            output = extract(version_dir)

            text = output.joinpath("talk.md").read_text()
            self.assertEqual(
                "Welcome to the program & panel.\nWe begin now.\n\nHenry: Thank you.",
                text,
            )
            cues = json.loads(output.joinpath("pages.json").read_text())["talk.md"][
                "cues"
            ]
            self.assertEqual(
                [[5.25, 7.0], [7.0, 10.0], [3610.0, 3612.5]],
                [cue[2:] for cue in cues],
            )
            self.assertEqual(
                [
                    "Welcome to the program & panel.",
                    "We begin now.",
                    "Henry: Thank you.",
                ],
                [text[start:end] for start, end, *_ in cues],
            )

    def test_rejects_caption_files_that_are_not_webvtt(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            downloaded(
                version_dir,
                (descriptor("talk.vtt"), b"1\n00:00:01,000 --> 00:00:02,000\nHi\n"),
            )

            with self.assertRaisesRegex(StageError, "not WebVTT"):
                extract(version_dir)

    def test_fails_when_no_files_were_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            downloaded(version_dir, (descriptor("talk.vtt"), b"WEBVTT\n"))
            selection = json.loads((version_dir / "files.json").read_text())
            selection["files"] = []
            (version_dir / "files.json").write_text(json.dumps(selection))

            with self.assertRaisesRegex(StageError, "No files were selected"):
                extract(version_dir)

    def test_extract_signature_follows_the_selected_strategy(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            signatures = StageSignatures(FakeSource(), llm_settings())

            write_selection(version_dir, descriptor("page.xml"))
            self.assertEqual(ALTO_EXTRACT_SIGNATURE, signatures("extract", version_dir))
            write_selection(version_dir, descriptor("document.pdf"))
            self.assertEqual(PDF_EXTRACT_SIGNATURE, signatures("extract", version_dir))
            write_selection(version_dir, descriptor("talk.vtt"))
            self.assertEqual(
                CAPTIONS_EXTRACT_SIGNATURE, signatures("extract", version_dir)
            )

    def test_extracts_alto_and_joins_line_break_hyphenation(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            downloaded(
                version_dir,
                (
                    descriptor("page-1.xml", page=1),
                    b"""<?xml version="1.0"?>
                <alto xmlns="http://www.loc.gov/standards/alto/ns-v2#">
                  <Layout><Page><PrintSpace><TextBlock>
                    <TextLine><String CONTENT="bac"/><HYP CONTENT="-"/></TextLine>
                    <TextLine><String CONTENT="teria"/><SP/><String CONTENT="cause"/></TextLine>
                    <TextLine><String CONTENT="disease."/></TextLine>
                  </TextBlock></PrintSpace></Page></Layout>
                </alto>""",
                ),
            )

            output = extract(version_dir)

            self.assertEqual(
                "bacteria cause\ndisease.",
                output.joinpath("page-1.md").read_text(),
            )
            self.assertEqual(
                {"page-1.md": {"page": 1, "source_file": "page-1.xml"}},
                json.loads(output.joinpath("pages.json").read_text()),
            )

    def test_extracts_pdfs(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            downloaded(version_dir, (descriptor("document.pdf"), b"pdf"))

            with patch(
                "searchlight_harvest.extract_pdf.pymupdf4llm.to_markdown",
                return_value="PDF text",
            ) as to_markdown:
                output = extract(version_dir)

            self.assertEqual("PDF text", output.joinpath("document.md").read_text())
            to_markdown.assert_called_once()

    def test_pdf_pages_are_extracted_and_chunked_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            downloaded(version_dir, (descriptor("document.pdf"), b"pdf"))
            first_page = "first " * 250
            second_page = "second " * 250
            page_chunks = [
                {"text": first_page, "metadata": {"page_number": 1}},
                {"text": second_page, "metadata": {"page_number": 2}},
            ]

            with patch(
                "searchlight_harvest.extract_pdf.pymupdf4llm.to_markdown",
                return_value=page_chunks,
            ):
                extract(version_dir)
            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            text_rows = [row for row in rows if row["pages"] is not None]

            self.assertTrue(all(row["file"] == "document.md" for row in text_rows))
            self.assertEqual({"1", "2"}, {row["pages"][0] for row in text_rows})
            self.assertTrue(
                all(row["source_file"] == "document.pdf" for row in text_rows)
            )
            self.assertEqual(
                first_page + second_page,
                (version_dir / "markdown" / "document.md").read_text(),
            )


class PdfExtractionRegressionTest(unittest.TestCase):
    def test_skips_pages_pymupdf4llm_cannot_convert(self):
        """Regression test for a document failing on one oversized page."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pdf = root / "document.pdf"
            document = pymupdf.open()
            for _ in range(3):
                document.new_page()
            document.save(pdf)
            document.close()

            def to_markdown(path, pages=None, **options):
                if pages is None or pages == [1]:
                    raise IndexError("index -1 is out of bounds")
                return [
                    {
                        "text": f"page {pages[0] + 1} ",
                        "metadata": {"page_number": pages[0] + 1},
                    }
                ]

            with patch(
                "searchlight_harvest.extract_pdf.pymupdf4llm.to_markdown",
                side_effect=to_markdown,
            ):
                extracted = extract_pdf_to_markdown(
                    pdf, root / "document.md", "document.pdf"
                )

            self.assertEqual("page 1 page 3 ", (root / "document.md").read_text())
            self.assertEqual(
                [
                    {"page": "1", "start": 0, "end": 7},
                    {"page": "2", "start": 7, "end": 7},
                    {"page": "3", "start": 7, "end": 14},
                ],
                extracted["document.md"]["pages"],
            )

    def test_one_page_pdf_takes_its_page_number_in_the_object(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch(
                "searchlight_harvest.extract_pdf.pymupdf4llm.to_markdown",
                return_value=[{"text": "Only page", "metadata": {"page_number": 1}}],
            ):
                extracted = extract_pdf_to_markdown(
                    root / "page-7.pdf", root / "page-7.md", "page-7.pdf", 7
                )

            self.assertEqual("7", extracted["page-7.md"]["pages"][0]["page"])

    def test_preserves_an_invisible_pdf_text_layer(self):
        """Regression test for a scanned PDF losing all non-heading text."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pdf = root / "invisible-text-layer.pdf"
            document = pymupdf.open()
            page = document.new_page()
            phrase = "Invisible text layers must remain searchable. "
            page.insert_textbox(
                pymupdf.Rect(50, 50, 550, 750),
                phrase * 30,
                fontsize=11,
                render_mode=3,
            )
            document.save(pdf)
            document.close()

            with pymupdf.open(pdf) as check:
                self.assertGreater(len(check[0].get_text()), 1_000)

            output = root / "markdown"
            output.mkdir()
            PdfExtractionStrategy().extract(pdf_input(pdf), output, {})

            extracted = output.joinpath("invisible-text-layer.md").read_text()
            self.assertIn("Invisible text layers must remain searchable", extracted)

    def test_page_metadata_does_not_change_extracted_markdown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pdf = root / "document.pdf"
            document = pymupdf.open()
            for page_number in range(1, 3):
                page = document.new_page()
                page.insert_text((72, 72), f"Content on page {page_number}")
            document.save(pdf)
            document.close()
            expected = pymupdf4llm.to_markdown(
                str(pdf),
                write_images=False,
                use_ocr=pymupdf4llm.ocr.OCRMode.NEVER,
            )
            output = root / "markdown"
            output.mkdir()

            PdfExtractionStrategy().extract(pdf_input(pdf), output, {})

            self.assertEqual(expected, output.joinpath("document.md").read_text())


class ChunkerTest(unittest.TestCase):
    def test_uses_larger_overlapping_chunks(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            (version_dir / "metadata.json").write_text(
                json.dumps({"title_tesi": "Example"})
            )
            markdown = version_dir / "markdown"
            markdown.mkdir()
            markdown.joinpath("example.md").write_text(
                " ".join(f"word-{index:04d}" for index in range(600))
            )
            write_markdown_sources(version_dir, {"example.md": "example.pdf"})

            table = Chunker().run(OBJECT_ID, version_dir)
            rows = pq.read_table(table).to_pylist()
            text_rows = [row for row in rows if row["file"] == "example.md"]

            self.assertGreater(len(text_rows), 1)
            self.assertTrue(all(len(row["text"]) <= CHUNK_SIZE for row in text_rows))
            self.assertTrue(all(len(row["text"]) > CHUNK_OVERLAP for row in text_rows))
            self.assertGreater(max(len(row["text"]) for row in text_rows), 1_000)
            for first, second in itertools.pairwise(text_rows):
                self.assertTrue(
                    set(first["text"].split()[-30:]) & set(second["text"].split()[:30])
                )

    def test_carries_extracted_page_metadata_into_chunks(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            markdown = version_dir / "markdown"
            markdown.mkdir()
            markdown.joinpath("page.md").write_text("ALTO page text")
            markdown.joinpath("pages.json").write_text(
                json.dumps(
                    {
                        "page.md": {
                            "page": "42",
                            "source_file": "page.xml",
                        }
                    }
                )
            )
            write_selection(version_dir, descriptor("page.xml"))

            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            row = next(row for row in rows if row["file"] == "page.md")

            self.assertEqual(["42"], row["pages"])
            self.assertIsNone(row["page_start_offsets"])
            self.assertEqual("page.xml", row["source_file"])

    def test_records_where_each_page_starts_in_a_chunk_spanning_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            markdown = version_dir / "markdown"
            markdown.mkdir()
            first = "alpha " * 100 + "91 "
            second = "\n" + "beta " * 100
            markdown.joinpath("document.md").write_text(first + second)
            markdown.joinpath("pages.json").write_text(
                json.dumps(
                    {
                        "document.md": {
                            "pages": [
                                {"page": "91", "start": 0, "end": len(first)},
                                {"page": "", "start": len(first), "end": len(first)},
                                {
                                    "page": "92",
                                    "start": len(first),
                                    "end": len(first) + len(second),
                                },
                            ],
                            "source_file": "document.pdf",
                        }
                    }
                )
            )
            write_selection(version_dir, descriptor("document.pdf"))

            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            row = next(row for row in rows if row["file"] == "document.md")

            self.assertEqual(["91", "92"], row["pages"])
            self.assertEqual([0, len(first)], row["page_start_offsets"])
            self.assertTrue(
                row["text"][row["page_start_offsets"][1] :].startswith("\nbeta")
            )

    def test_records_the_cue_time_span_of_each_caption_chunk(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            markdown = version_dir / "markdown"
            markdown.mkdir()
            lines = [
                f"Cue number {index:03d} says something worth indexing."
                for index in range(120)
            ]
            text = "\n".join(lines)
            cues, offset = [], 0
            for index, line in enumerate(lines):
                cues.append(
                    [offset, offset + len(line), index * 2.0, index * 2.0 + 1.5]
                )
                offset += len(line) + 1
            markdown.joinpath("talk.md").write_text(text)
            markdown.joinpath("pages.json").write_text(
                json.dumps({"talk.md": {"cues": cues, "source_file": "talk.vtt"}})
            )
            write_selection(version_dir, descriptor("talk.vtt"))

            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            metadata = next(row for row in rows if row["file"] == "_metadata_")
            chunks = [row for row in rows if row["file"] == "talk.md"]

            self.assertIsNone(metadata["start_seconds"])
            self.assertGreater(len(chunks), 1)
            self.assertEqual(0.0, chunks[0]["start_seconds"])
            self.assertEqual(239.5, chunks[-1]["end_seconds"])
            for chunk in chunks:
                first = int(chunk["text"].split("\n")[0].split()[2])
                last = int(chunk["text"].split("\n")[-1].split()[2])
                self.assertEqual(first * 2.0, chunk["start_seconds"])
                self.assertEqual(last * 2.0 + 1.5, chunk["end_seconds"])
                self.assertIsNone(chunk["pages"])

    def test_overlaps_chunks_across_consecutive_page_files(self):
        first = "".join(f"alpha line {index}\n" for index in range(150))
        first += "An additional $22"
        second = "million includes other services\n"
        second += "".join(f"beta line {index}\n" for index in range(150))
        for suffix in ("xml", "pdf"):
            with (
                self.subTest(suffix=suffix),
                tempfile.TemporaryDirectory() as directory,
            ):
                version_dir = Path(directory)
                names = [f"page-1.{suffix}", f"page-2.{suffix}"]
                write_page_files(
                    version_dir,
                    [(name, Access.PUBLIC) for name in names],
                    {names[0]: ("1", first), names[1]: ("2", second)},
                )

                rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
                text_rows = [row for row in rows if row["file"] != "_metadata_"]
                seam = next(row for row in text_rows if "$22\nmillion" in row["text"])

                self.assertEqual("page-1.md", seam["file"])
                self.assertEqual(names[0], seam["source_file"])
                self.assertEqual(["1", "2"], seam["pages"])
                self.assertTrue(
                    seam["text"][seam["page_start_offsets"][1] :].startswith("million")
                )
                # Chunks are numbered within the file they start in, so child
                # document IDs stay unique.
                for name in ("page-1.md", "page-2.md"):
                    self.assertEqual(
                        list(range(sum(row["file"] == name for row in text_rows))),
                        [
                            row["chunk_index"]
                            for row in text_rows
                            if row["file"] == name
                        ],
                    )

    def test_ends_a_page_sequence_where_access_changes_or_a_page_is_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            # Page 3 has no indexable file, so nothing was extracted for it.
            write_page_files(
                version_dir,
                [
                    ("page-1.xml", Access.PUBLIC),
                    ("page-2.xml", Access.RESTRICTED),
                    ("page-3.xml", Access.UNAVAILABLE),
                    ("page-4.xml", Access.RESTRICTED),
                ],
                {
                    "page-1.xml": ("1", "public " * 50),
                    "page-2.xml": ("2", "restricted " * 50),
                    "page-4.xml": ("4", "later " * 50),
                },
            )

            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            text_rows = [row for row in rows if row["file"] != "_metadata_"]

            self.assertEqual(
                [("page-1.md", ["1"]), ("page-2.md", ["2"]), ("page-4.md", ["4"])],
                [(row["file"], row["pages"]) for row in text_rows],
            )
            self.assertTrue(
                all(len(set(row["text"].split())) == 1 for row in text_rows)
            )

    def test_leaves_pdf_object_chunks_unchanged(self):
        # Joining page files must not change chunks for PDF objects, or every
        # PDF object in the corpus is embedded again. The baseline turns joining
        # off, so each file is split on its own as it was before page files were
        # joined. Rows are compared rather than Parquet bytes, which also record
        # the pyarrow version.
        def chunk_rows(version_dir):
            return pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()

        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            write_pdf_object(version_dir)

            with patch(
                "searchlight_harvest.chunk.page_sequences",
                lambda markdown_files, page_metadata, files: [
                    [(markdown, None)] for markdown in markdown_files
                ],
            ):
                unjoined = chunk_rows(version_dir)
            rows = chunk_rows(version_dir)

            self.assertTrue(any(row["page_start_offsets"] for row in rows))
            self.assertEqual(fingerprint(unjoined), fingerprint(rows))

    def test_leaves_page_unknown_without_page_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            markdown = version_dir / "markdown"
            markdown.mkdir()
            markdown.joinpath("page-10.md").write_text("Text without a known page")
            write_markdown_sources(version_dir, {"page-10.md": "page-10.pdf"})

            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            row = next(row for row in rows if row["file"] == "page-10.md")

            self.assertIsNone(row["pages"])

    def test_leaves_page_unknown_when_chunk_start_matches_no_page_range(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            markdown = version_dir / "markdown"
            markdown.mkdir()
            markdown.joinpath("document.md").write_text("Unmatched text")
            markdown.joinpath("pages.json").write_text(
                json.dumps(
                    {
                        "document.md": {
                            "pages": [{"page": "9", "start": 100, "end": 200}],
                            "source_file": "document.pdf",
                        }
                    }
                )
            )
            write_selection(version_dir, descriptor("document.pdf"))

            rows = pq.read_table(Chunker().run(OBJECT_ID, version_dir)).to_pylist()
            row = next(row for row in rows if row["file"] == "document.md")

            self.assertIsNone(row["pages"])


class SolrDocumentBuilderTest(unittest.TestCase):
    def test_records_chunk_pages_on_child_documents(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            write_selection(version_dir, descriptor("document.pdf"))
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "file": "_metadata_",
                            "source_file": "_metadata_",
                            "pages": None,
                            "page_start_offsets": None,
                            "chunk_index": 0,
                            "text": "Metadata",
                            "embedding": [0.1],
                        },
                        {
                            "file": "document.md",
                            "source_file": "document.pdf",
                            "pages": ["1"],
                            "page_start_offsets": None,
                            "chunk_index": 0,
                            "text": "First page",
                            "embedding": [0.2],
                        },
                        {
                            "file": "document.md",
                            "source_file": "document.pdf",
                            "pages": ["91", "92"],
                            "page_start_offsets": [0, 4],
                            "chunk_index": 1,
                            "text": "91 \nSecond page",
                            "embedding": [0.3],
                        },
                    ]
                ),
                version_dir / "embeddings.parquet",
            )

            output = SolrDocumentBuilder().run(OBJECT_ID, "source", version_dir)
            children = json.loads(output.read_text())["_childDocuments_"]

            self.assertNotIn("page_ss", children[0])
            self.assertEqual(["1", "91"], [child["page_ss"] for child in children[1:]])
            self.assertNotIn("pages_ism", children[0])
            self.assertEqual([1], children[1]["pages_ism"])
            self.assertEqual([0], children[1]["page_start_offsets_ism"])
            self.assertNotIn("page_start_offsets_ism", children[0])
            self.assertEqual([91, 92], children[2]["pages_ism"])
            self.assertEqual([0, 4], children[2]["page_start_offsets_ism"])
            self.assertEqual(3, len({child["id"] for child in children}))

    def test_files_caption_chunks_under_their_media_file_with_times(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            write_selection(
                version_dir,
                descriptor("talk.vtt", access=Access.PUBLIC, media_filename="talk.mp4"),
            )

            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "file": "_metadata_",
                            "source_file": "_metadata_",
                            "pages": None,
                            "page_start_offsets": None,
                            "chunk_index": 0,
                            "text": "Metadata",
                            "start_seconds": None,
                            "end_seconds": None,
                            "embedding": [0.1],
                        },
                        {
                            "file": "talk.md",
                            "source_file": "talk.vtt",
                            "pages": None,
                            "page_start_offsets": None,
                            "chunk_index": 0,
                            "text": "Welcome",
                            "start_seconds": 5.25,
                            "end_seconds": 98.2,
                            "embedding": [0.2],
                        },
                    ]
                ),
                version_dir / "embeddings.parquet",
            )

            output = SolrDocumentBuilder().run(OBJECT_ID, "source", version_dir)
            metadata_child, caption_child = json.loads(output.read_text())[
                "_childDocuments_"
            ]

            self.assertNotIn("start_seconds_i", metadata_child)
            self.assertNotIn("caption_file_ss", metadata_child)
            self.assertEqual(f"{OBJECT_ID}_talk_vtt_c0", caption_child["id"])
            self.assertEqual("talk.mp4", caption_child["filename_ss"])
            self.assertEqual("talk.vtt", caption_child["caption_file_ss"])
            self.assertEqual(5, caption_child["start_seconds_i"])
            self.assertEqual(99, caption_child["end_seconds_i"])
            self.assertNotIn("page_ss", caption_child)
            # Access follows the caption file whose text is indexed.
            self.assertTrue(caption_child["public_bsi"])

    def test_sets_public_bsi_from_file_access_view(self):
        with tempfile.TemporaryDirectory() as directory:
            version_dir = Path(directory)
            version_dir.joinpath("metadata.json").write_text("{}")
            write_selection(
                version_dir,
                descriptor("open.pdf", access=Access.PUBLIC),
                descriptor("sunet.pdf", access=Access.RESTRICTED),
            )

            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "file": name,
                            "source_file": source,
                            "pages": None,
                            "chunk_index": 0,
                            "text": "Text",
                            "embedding": [0.1],
                        }
                        for name, source in [
                            ("_metadata_", "_metadata_"),
                            ("open.md", "open.pdf"),
                            ("sunet.md", "sunet.pdf"),
                        ]
                    ]
                ),
                version_dir / "embeddings.parquet",
            )

            output = SolrDocumentBuilder().run(OBJECT_ID, "source", version_dir)
            children = json.loads(output.read_text())["_childDocuments_"]

            self.assertEqual(
                {"_metadata_": True, "open.pdf": True, "sunet.pdf": False},
                {child["filename_ss"]: child["public_bsi"] for child in children},
            )
