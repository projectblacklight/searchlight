from __future__ import annotations

import csv
from pathlib import Path

from .core import safe_name
from .source import Source


def row_object_id(row: list[str], source: Source) -> str | None:
    """Return the first value in a CSV row that the source recognizes as an id."""
    for value in row:
        if object_id := source.normalize_id(value):
            return safe_name(object_id)
    return None


def read_object_ids(path: Path, source: Source) -> set[str]:
    """Return the object id named in each row of a CSV file."""
    with path.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.reader(stream))
    return {object_id for row in rows if (object_id := row_object_id(row, source))}


def parse_manifest(path: Path, source: Source) -> set[str]:
    if not path.exists():
        raise FileNotFoundError(path)
    object_ids = read_object_ids(path, source)
    if not object_ids:
        raise ValueError(f"No object ids found in {path}")
    return object_ids


def merge_manifests(
    inputs: list[Path], output: Path, source: Source, exclude: set[str] = frozenset()
) -> dict:
    """Merge manifest files into a deterministic, deduplicated id CSV.

    Ids in ``exclude`` (the suppressed list) are omitted from the output.
    """
    if len(inputs) < 2:
        raise ValueError("At least two input manifests are required")
    resolved_inputs = {path.resolve() for path in inputs}
    if output.resolve() in resolved_inputs:
        raise ValueError("Output manifest must not overwrite an input manifest")

    per_input = {str(path): parse_manifest(path, source) for path in inputs}
    merged: set[str] = set().union(*per_input.values())
    excluded = merged & exclude
    merged -= excluded

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    with temporary.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id"])
        writer.writerows((object_id,) for object_id in sorted(merged))
    temporary.replace(output)
    input_records = sum(len(ids) for ids in per_input.values())
    return {
        "inputs": {path: len(ids) for path, ids in per_input.items()},
        "input_records": input_records,
        "unique_records": len(merged),
        "duplicates_removed": input_records - len(merged) - len(excluded),
        "suppressed_excluded": len(excluded),
        "output": str(output),
    }


def remove_from_manifest(path: Path, object_ids: set[str], source: Source) -> int:
    """Drop manifest rows naming one of the ids, preserving every other row."""
    with path.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.reader(stream))
    kept = [row for row in rows if row_object_id(row, source) not in object_ids]
    removed = len(rows) - len(kept)
    if removed:
        temporary = path.with_name(f".{path.name}.tmp")
        with temporary.open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(kept)
        temporary.replace(path)
    return removed
