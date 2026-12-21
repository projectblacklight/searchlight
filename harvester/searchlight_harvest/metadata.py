from __future__ import annotations

import json
from pathlib import Path

from .core import write_json
from .records import RECORD_FILENAME
from .source import Source


class MetadataMapper:
    """The metadata stage: map a version's record to searchable Solr fields."""

    def __init__(self, source: Source) -> None:
        self.source = source

    def run(self, object_id: str, version_dir: Path) -> Path:
        record = json.loads((version_dir / RECORD_FILENAME).read_text())
        output = version_dir / "metadata.json"
        write_json(output, self.source.map_metadata(object_id, record))
        return output
