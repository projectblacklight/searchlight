"""The source stage: keep a current copy of each object's metadata record."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .attempts import StageAttempts
from .core import EventLog, Settings, StageError, file_sha256, write_json
from .source import Selection, Source, Validators, source_fingerprint
from .stages import SOURCE_SIGNATURE
from .state import ObjectRecord, StateStore, now

# A cached record is trusted without asking the source for this long.
RECHECK_AFTER = timedelta(days=7)
RECORD_FILENAME = "record.json"


def checked_recently(checked_at: str | None) -> bool:
    """Return whether the source was last asked within the recheck window."""
    if not checked_at:
        return False
    return datetime.fromisoformat(checked_at) >= datetime.now(UTC) - RECHECK_AFTER


@dataclass(frozen=True)
class SourceVersion:
    """An object's record, its selected files, and the fingerprint of both."""

    record_path: Path
    record: dict
    selection: Selection
    fingerprint: str


class RecordFetcher:
    """Fetch metadata records, reusing the cached copy while it is current.

    A cached record is used without a request when its checksum matches the
    state store, it was checked within RECHECK_AFTER, and the source's file
    selection rules are unchanged. Otherwise the source is asked with the
    stored cache validators, and may report the record unchanged.
    """

    def __init__(
        self,
        settings: Settings,
        store: StateStore,
        source: Source,
        attempts: StageAttempts,
    ) -> None:
        self.settings = settings
        self.store = store
        self.source = source
        self.attempts = attempts

    def fetch(self, run_id: int, object_id: str) -> SourceVersion:
        cache_dir = self.settings.state_dir / "sources" / object_id
        cache_dir.mkdir(parents=True, exist_ok=True)
        path = cache_dir / RECORD_FILENAME
        stored = self.store.object(object_id)
        cache_valid = bool(
            stored
            and stored.source_fingerprint
            and stored.source_cache_sha256
            and path.exists()
            and file_sha256(path) == stored.source_cache_sha256
        )
        log = EventLog(
            self.settings.state_dir / "logs" / str(run_id) / object_id / "source.jsonl"
        )

        if cache_valid and checked_recently(stored.source_checked_at):
            return self._use_cache(run_id, object_id, path, stored, log)

        outcome: dict[str, object] = {}

        def refresh() -> Path:
            response = self.source.fetch_metadata(
                object_id, stored.validators if cache_valid else None
            )
            if response.record is None:
                if not cache_valid:
                    raise StageError(
                        "Source reported the record unchanged but no valid "
                        "cached record exists"
                    )
                outcome["event"] = "source_not_modified"
                # A 304 may omit validators that still apply.
                outcome["validators"] = Validators(
                    response.validators.etag or stored.source_etag,
                    response.validators.last_modified or stored.source_last_modified,
                )
            else:
                write_json(path, response.record)
                outcome["event"] = "source_fetched"
                outcome["validators"] = response.validators
            return path

        self.attempts.run(
            run_id, object_id, "source", object_id, SOURCE_SIGNATURE, refresh
        )
        version = self.version(object_id, path)
        validators = outcome["validators"]
        changed = self.store.set_source(
            object_id,
            version.fingerprint,
            version.selection.files,
            validators=validators,
            checked_at=now(),
            cache_sha256=file_sha256(path),
            inventory_signature=self.source.selection_signature,
        )
        log.write(
            run_id=run_id,
            object_id=object_id,
            stage="source",
            event=outcome["event"],
            etag=validators.etag,
            source_fingerprint=version.fingerprint,
            source_changed=changed,
        )
        self.store.set_stage_output_fingerprint(
            object_id, "source", version.fingerprint
        )
        return version

    def version(self, object_id: str, path: Path) -> SourceVersion:
        record = json.loads(path.read_text())
        files = self.source.list_files(object_id, record)
        selection = self.source.select_files(record, files)
        return SourceVersion(
            path, record, selection, source_fingerprint(record, selection)
        )

    def _use_cache(
        self,
        run_id: int,
        object_id: str,
        path: Path,
        stored: ObjectRecord,
        log: EventLog,
    ) -> SourceVersion:
        version = self.version(object_id, path)
        if (
            version.fingerprint != stored.source_fingerprint
            or stored.source_inventory_signature != self.source.selection_signature
        ):
            # The selection rules changed; the record itself was not rechecked.
            self.store.set_source(
                object_id,
                version.fingerprint,
                version.selection.files,
                validators=stored.validators,
                checked_at=stored.source_checked_at,
                cache_sha256=stored.source_cache_sha256,
                inventory_signature=self.source.selection_signature,
            )
            log.write(
                run_id=run_id,
                object_id=object_id,
                stage="source",
                event="source_inventory_changed",
                source_fingerprint=version.fingerprint,
            )
        self.store.adopt_stage(
            object_id, "source", object_id, version.fingerprint, SOURCE_SIGNATURE, path
        )
        log.write(
            run_id=run_id,
            object_id=object_id,
            stage="source",
            event="source_refresh_skipped",
            source_checked_at=stored.source_checked_at,
            max_age_days=RECHECK_AFTER.days,
        )
        return version
