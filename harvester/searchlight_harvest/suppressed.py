"""The suppressed list: objects removed from every index and never harvested."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path

from .core import StageError
from .manifests import read_object_ids
from .source import Source
from .state import StateStore

SUPPRESSED_LIST_FIELDS = ["id", "suppressed_on"]


def normalize_object_id(value: str, source: Source) -> str:
    object_id = source.normalize_id(value)
    if not object_id:
        raise StageError(f"Invalid object id: {value!r}")
    return object_id


def read_suppressed(path: Path, source: Source) -> set[str]:
    """Return the suppressed ids; a missing list means nothing is suppressed."""
    return read_object_ids(path, source) if path.exists() else set()


def record_suppressed(
    path: Path, object_ids: list[str], suppressed_on: str, source: Source
) -> list[str]:
    """Add ids to the suppressed list, keeping the original date of known ones."""
    rows: dict[str, str] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                rows[normalize_object_id(row["id"], source)] = row["suppressed_on"]
    added = [
        object_id for object_id in sorted(set(object_ids)) if object_id not in rows
    ]
    if not added:
        return []
    rows.update((object_id, suppressed_on) for object_id in added)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(SUPPRESSED_LIST_FIELDS)
        writer.writerows(sorted(rows.items()))
    temporary.replace(path)
    return added


def purge_local_state(store: StateStore, state_dir: Path, object_id: str) -> bool:
    """Delete every database row, cached record, artifact, and log for an object."""
    paths = [state_dir / "sources" / object_id, state_dir / "versions" / object_id]
    logs = state_dir / "logs"
    if logs.exists():
        paths.extend(logs.glob(f"*/{object_id}"))
        paths.extend(logs.glob(f"publish/*/{object_id}.jsonl"))
    found = store.forget(object_id)
    for path in paths:
        if path.is_dir():
            shutil.rmtree(path)
            found = True
        elif path.exists():
            path.unlink()
            found = True
    return found
