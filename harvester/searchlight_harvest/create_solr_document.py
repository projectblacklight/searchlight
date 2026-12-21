from __future__ import annotations

import json
import math
from pathlib import Path

import pyarrow.parquet as pq

from .core import StageError
from .source import Access, read_selection


class SolrDocumentBuilder:
    """Create one nested parent/child Solr JSON document from embeddings."""

    def run(self, object_id: str, source_fp: str, version_dir: Path) -> Path:
        metadata = json.loads((version_dir / "metadata.json").read_text())
        metadata["id"] = object_id
        metadata["doc_type_ssi"] = "parent"
        metadata["pipeline_fingerprint_ss"] = source_fp
        files = read_selection(version_dir).files
        public_files = {file.filename for file in files if file.access is Access.PUBLIC}
        caption_media = {
            file.filename: file.media_filename for file in files if file.media_filename
        }
        table = pq.read_table(version_dir / "embeddings.parquet").to_pylist()
        children = []
        for row in table:
            filename = row["source_file"]
            base = "".join(
                character if character.isalnum() or character in "-_" else "_"
                for character in filename
            )
            child = {
                "id": f"{object_id}_{base}_c{row['chunk_index']}",
                "chunk_text_tesi": row["text"],
                "vector": row["embedding"],
                "chunk_index_i": row["chunk_index"],
                # For VTTs, use the filename of the media file they
                # go with. Otherwise use the file's own filename
                "filename_ss": caption_media.get(filename, filename),
                "doc_type_ssi": "child",
                # Object metadata is always public; file text follows file access.
                "public_bsi": filename == "_metadata_" or filename in public_files,
            }
            if row.get("pages"):
                pages = [str(page) for page in row["pages"]]
                # The page the chunk starts on. Deprecated in favor of
                # pages_ism[0]; kept until search clients stop reading it.
                child["page_ss"] = pages[0]
                # Parallel lists, written for single-page chunks too: every page
                # the chunk spans, and where each starts in chunk_text_tesi.
                child["pages_ism"] = [int(page) for page in pages]
                child["page_start_offsets_ism"] = row["page_start_offsets"] or [0]
            if row.get("start_seconds") is not None:
                child["caption_file_ss"] = filename
                child["start_seconds_i"] = math.floor(row["start_seconds"])
                child["end_seconds_i"] = math.ceil(row["end_seconds"])
            children.append(child)
        ids = [child["id"] for child in children]
        if len(ids) != len(set(ids)):
            raise StageError("Generated duplicate child IDs")
        metadata["_childDocuments_"] = children
        metadata["child_count_i"] = len(children)
        output = version_dir / "solr.json"
        output.write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
        return output
