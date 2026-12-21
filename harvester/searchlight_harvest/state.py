from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .source import FileDescriptor, Validators
from .stages import BUILD_STAGES, STAGES


def now() -> str:
    return datetime.now(UTC).isoformat()


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  manifest TEXT NOT NULL,
  status TEXT NOT NULL,
  summary_json TEXT
);
CREATE TABLE IF NOT EXISTS objects (
  object_id TEXT PRIMARY KEY,
  manifest_present INTEGER NOT NULL DEFAULT 1,
  source_fingerprint TEXT,
  source_etag TEXT,
  source_last_modified TEXT,
  source_checked_at TEXT,
  source_cache_sha256 TEXT,
  source_inventory_signature TEXT,
  current_artifact_dir TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_files (
  object_id TEXT NOT NULL REFERENCES objects(object_id) ON DELETE CASCADE,
  file_id TEXT NOT NULL,
  filename TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  access TEXT NOT NULL,
  size INTEGER,
  checksums_json TEXT NOT NULL,
  version TEXT,
  PRIMARY KEY (object_id, file_id)
);
CREATE TABLE IF NOT EXISTS stage_state (
  object_id TEXT NOT NULL REFERENCES objects(object_id) ON DELETE CASCADE,
  stage TEXT NOT NULL,
  status TEXT NOT NULL,
  input_fingerprint TEXT,
  output_fingerprint TEXT,
  stage_signature TEXT,
  artifact_path TEXT,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  started_at TEXT,
  finished_at TEXT,
  error_category TEXT,
  error_message TEXT,
  PRIMARY KEY (object_id, stage)
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY,
  run_id INTEGER REFERENCES runs(id),
  object_id TEXT NOT NULL,
  stage TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  transient INTEGER,
  error_category TEXT,
  error_message TEXT,
  log_path TEXT
);
CREATE TABLE IF NOT EXISTS publications (
  object_id TEXT NOT NULL REFERENCES objects(object_id) ON DELETE CASCADE,
  target_url TEXT NOT NULL,
  source_fingerprint TEXT NOT NULL,
  document_fingerprint TEXT,
  status TEXT NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  started_at TEXT,
  finished_at TEXT,
  error_category TEXT,
  error_message TEXT,
  receipt_path TEXT,
  PRIMARY KEY (object_id, target_url)
);
CREATE INDEX IF NOT EXISTS idx_stage_status ON stage_state(status, stage);
CREATE INDEX IF NOT EXISTS idx_attempt_object ON attempts(object_id, stage);
CREATE INDEX IF NOT EXISTS idx_publication_status ON publications(target_url, status);
"""


@dataclass(frozen=True)
class StageRecord:
    object_id: str
    stage: str
    status: str
    input_fingerprint: str | None
    output_fingerprint: str | None
    stage_signature: str | None
    artifact_path: str | None
    attempt_count: int
    error_category: str | None
    error_message: str | None


@dataclass(frozen=True)
class ObjectRecord:
    object_id: str
    source_fingerprint: str | None
    source_etag: str | None
    source_last_modified: str | None
    source_checked_at: str | None
    source_cache_sha256: str | None
    source_inventory_signature: str | None
    current_artifact_dir: str | None

    @property
    def validators(self) -> Validators:
        return Validators(self.source_etag, self.source_last_modified)


class StateStore:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.state_dir = self.path.parent
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def _portable_path(self, value: str | Path | None) -> str | None:
        """Store managed paths relative to the state directory, so it can move."""
        if value is None:
            return None
        path = Path(value)
        if not path.is_absolute():
            return str(path)
        return str(path.resolve().relative_to(self.state_dir))

    def resolve_path(self, value: str | Path) -> Path:
        """Resolve a stored path against the current state directory."""
        return self.state_dir / value

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            self.db.execute("BEGIN IMMEDIATE")
            yield self.db
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def start_run(self, manifest: str) -> int:
        cur = self.db.execute(
            "INSERT INTO runs(started_at, manifest, status) VALUES(?, ?, 'running')",
            (now(), manifest),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, summary: dict) -> None:
        self.db.execute(
            "UPDATE runs SET finished_at=?, status=?, summary_json=? WHERE id=?",
            (now(), status, json.dumps(summary, sort_keys=True), run_id),
        )
        self.db.commit()

    def reconcile_manifest(self, object_ids: set[str]) -> tuple[set[str], set[str]]:
        timestamp = now()
        known = {r[0] for r in self.db.execute("SELECT object_id FROM objects")}
        with self.transaction():
            self.db.execute(
                "UPDATE objects SET manifest_present=0, updated_at=?", (timestamp,)
            )
            for object_id in sorted(object_ids):
                self.db.execute(
                    """INSERT INTO objects(object_id, manifest_present, created_at, updated_at)
                       VALUES(?, 1, ?, ?)
                       ON CONFLICT(object_id) DO UPDATE SET manifest_present=1, updated_at=excluded.updated_at""",
                    (object_id, timestamp, timestamp),
                )
        return object_ids - known, known - object_ids

    def object(self, object_id: str) -> ObjectRecord | None:
        row = self.db.execute(
            "SELECT * FROM objects WHERE object_id=?", (object_id,)
        ).fetchone()
        return _object_record(row) if row else None

    def planning_snapshot(
        self, object_ids: set[str]
    ) -> tuple[
        dict[str, ObjectRecord],
        dict[tuple[str, str], StageRecord],
    ]:
        """Load the object and stage state needed to make a work plan."""
        objects = {
            row["object_id"]: _object_record(row)
            for row in self.db.execute("SELECT * FROM objects WHERE manifest_present=1")
            if row["object_id"] in object_ids
        }
        stages = {
            (row["object_id"], row["stage"]): StageRecord(
                **{key: row[key] for key in StageRecord.__dataclass_fields__}
            )
            for row in self.db.execute(
                """SELECT s.* FROM stage_state AS s
                   JOIN objects AS o ON o.object_id=s.object_id
                   WHERE o.manifest_present=1"""
            )
            if row["object_id"] in object_ids and row["stage"] in BUILD_STAGES
        }
        return objects, stages

    def set_source(
        self,
        object_id: str,
        fingerprint: str,
        files: tuple[FileDescriptor, ...],
        *,
        validators: Validators,
        checked_at: str | None,
        cache_sha256: str,
        inventory_signature: str,
    ) -> bool:
        """Record an object's current source version; return whether it changed.

        A changed version resets every build stage to pending.
        """
        old = self.object(object_id)
        changed = not old or old.source_fingerprint != fingerprint
        with self.transaction():
            self.db.execute(
                """UPDATE objects SET source_fingerprint=?, source_etag=?,
                   source_last_modified=?, source_checked_at=?, source_cache_sha256=?,
                   source_inventory_signature=?, updated_at=?
                   WHERE object_id=?""",
                (
                    fingerprint,
                    validators.etag,
                    validators.last_modified,
                    checked_at,
                    cache_sha256,
                    inventory_signature,
                    now(),
                    object_id,
                ),
            )
            self.db.execute("DELETE FROM source_files WHERE object_id=?", (object_id,))
            self.db.executemany(
                """INSERT INTO source_files(object_id,file_id,filename,mime_type,access,
                                            size,checksums_json,version)
                   VALUES(?,?,?,?,?,?,?,?)""",
                [
                    (
                        object_id,
                        file.file_id,
                        file.filename,
                        file.mime_type,
                        file.access.value,
                        file.size,
                        json.dumps(dict(file.checksums), sort_keys=True),
                        file.version,
                    )
                    for file in files
                ],
            )
            if changed:
                self.db.execute(
                    """UPDATE stage_state SET status='pending', error_category=NULL, error_message=NULL
                       WHERE object_id=? AND stage != 'source'""",
                    (object_id,),
                )
        return changed

    def stage(self, object_id: str, stage: str) -> StageRecord | None:
        row = self.db.execute(
            "SELECT * FROM stage_state WHERE object_id=? AND stage=?",
            (object_id, stage),
        ).fetchone()
        return (
            StageRecord(**{k: row[k] for k in StageRecord.__dataclass_fields__})
            if row
            else None
        )

    def set_stage_output_fingerprint(
        self, object_id: str, stage: str, output_fingerprint: str
    ) -> None:
        self.db.execute(
            "UPDATE stage_state SET output_fingerprint=? WHERE object_id=? AND stage=?",
            (output_fingerprint, object_id, stage),
        )
        self.db.commit()

    def begin_attempt(
        self,
        run_id: int,
        object_id: str,
        stage: str,
        input_fp: str,
        signature: str,
        log_path: str,
    ) -> tuple[int, int]:
        with self.transaction():
            row = self.db.execute(
                "SELECT attempt_count FROM stage_state WHERE object_id=? AND stage=?",
                (object_id, stage),
            ).fetchone()
            attempt = (row[0] if row else 0) + 1
            self.db.execute(
                """INSERT INTO stage_state(object_id,stage,status,input_fingerprint,stage_signature,attempt_count,started_at)
                   VALUES(?,?,'running',?,?,?,?)
                   ON CONFLICT(object_id,stage) DO UPDATE SET status='running',input_fingerprint=excluded.input_fingerprint,
                   stage_signature=excluded.stage_signature,attempt_count=excluded.attempt_count,started_at=excluded.started_at,
                   error_category=NULL,error_message=NULL""",
                (object_id, stage, input_fp, signature, attempt, now()),
            )
            cur = self.db.execute(
                """INSERT INTO attempts(run_id,object_id,stage,attempt,status,started_at,log_path)
                   VALUES(?,?,?,?, 'running', ?, ?)""",
                (
                    run_id,
                    object_id,
                    stage,
                    attempt,
                    now(),
                    self._portable_path(log_path),
                ),
            )
        return int(cur.lastrowid), attempt

    def finish_attempt(
        self,
        attempt_id: int,
        object_id: str,
        stage: str,
        status: str,
        *,
        output_fp: str | None = None,
        artifact_path: str | None = None,
        transient: bool | None = None,
        category: str | None = None,
        message: str | None = None,
    ) -> None:
        with self.transaction():
            self.db.execute(
                """UPDATE attempts SET status=?,finished_at=?,transient=?,error_category=?,error_message=? WHERE id=?""",
                (status, now(), transient, category, message, attempt_id),
            )
            self.db.execute(
                """UPDATE stage_state SET status=?,finished_at=?,output_fingerprint=?,artifact_path=?,
                   error_category=?,error_message=? WHERE object_id=? AND stage=?""",
                (
                    status,
                    now(),
                    output_fp,
                    self._portable_path(artifact_path),
                    category,
                    message,
                    object_id,
                    stage,
                ),
            )

    def invalidate(self, object_id: str, from_stage: str) -> None:
        idx = STAGES.index(from_stage)
        marks = STAGES[idx:]
        placeholders = ",".join("?" for _ in marks)
        self.db.execute(
            f"UPDATE stage_state SET status='pending',error_category=NULL,error_message=NULL WHERE object_id=? AND stage IN ({placeholders})",
            (object_id, *marks),
        )
        self.db.commit()

    def forget(self, object_id: str) -> bool:
        """Delete every row recorded for an object; return whether any existed."""
        removed = 0
        with self.transaction():
            for table in (
                "attempts",
                "publications",
                "stage_state",
                "source_files",
                "objects",
            ):
                removed += self.db.execute(
                    f"DELETE FROM {table} WHERE object_id=?", (object_id,)
                ).rowcount
        return removed > 0

    def block_downstream(self, object_id: str, failed_stage: str) -> None:
        """Expose stages that cannot run, without hiding an older successful version."""
        for stage in STAGES[STAGES.index(failed_stage) + 1 :]:
            self.db.execute(
                """INSERT INTO stage_state(object_id,stage,status,attempt_count)
                   VALUES(?,?,'blocked',0)
                   ON CONFLICT(object_id,stage) DO UPDATE SET status='blocked'
                   WHERE stage_state.status IN ('pending','blocked')""",
                (object_id, stage),
            )
        self.db.commit()

    def mark_built(self, object_id: str, artifact_dir: str) -> None:
        self.db.execute(
            "UPDATE objects SET current_artifact_dir=?,updated_at=? WHERE object_id=?",
            (self._portable_path(artifact_dir), now(), object_id),
        )
        self.db.commit()

    def publication_is_current(
        self, object_id: str, target_url: str, document_fingerprint: str
    ) -> bool:
        row = self.db.execute(
            """SELECT status,document_fingerprint FROM publications
               WHERE object_id=? AND target_url=?""",
            (object_id, target_url),
        ).fetchone()
        return bool(
            row
            and row["status"] == "succeeded"
            and row["document_fingerprint"] == document_fingerprint
        )

    def begin_publication(
        self,
        object_id: str,
        target_url: str,
        source_fingerprint: str,
        document_fingerprint: str,
    ) -> int:
        with self.transaction():
            row = self.db.execute(
                "SELECT attempt_count FROM publications WHERE object_id=? AND target_url=?",
                (object_id, target_url),
            ).fetchone()
            attempt = (row[0] if row else 0) + 1
            self.db.execute(
                """INSERT INTO publications(
                     object_id,target_url,source_fingerprint,document_fingerprint,
                     status,attempt_count,started_at
                   ) VALUES(?,?,?,?,'running',?,?)
                   ON CONFLICT(object_id,target_url) DO UPDATE SET
                     source_fingerprint=excluded.source_fingerprint,
                     document_fingerprint=excluded.document_fingerprint,status='running',
                     attempt_count=excluded.attempt_count,started_at=excluded.started_at,
                     finished_at=NULL,error_category=NULL,error_message=NULL,receipt_path=NULL""",
                (
                    object_id,
                    target_url,
                    source_fingerprint,
                    document_fingerprint,
                    attempt,
                    now(),
                ),
            )
        return attempt

    def finish_publication(
        self,
        object_id: str,
        target_url: str,
        status: str,
        *,
        receipt_path: str | None = None,
        category: str | None = None,
        message: str | None = None,
    ) -> None:
        self.db.execute(
            """UPDATE publications SET status=?,finished_at=?,receipt_path=?,
               error_category=?,error_message=? WHERE object_id=? AND target_url=?""",
            (
                status,
                now(),
                self._portable_path(receipt_path),
                category,
                message,
                object_id,
                target_url,
            ),
        )
        self.db.commit()

    def latest_manifest(self) -> str | None:
        row = self.db.execute(
            "SELECT manifest FROM runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None

    def failed_object_ids(self) -> set[str]:
        """Failed objects still in the manifest; absent objects are not retried."""
        return {
            r[0]
            for r in self.db.execute(
                """SELECT DISTINCT s.object_id FROM stage_state s JOIN objects o ON o.object_id=s.object_id
                   WHERE s.status='failed' AND o.manifest_present=1"""
            )
        }

    def rows_for_status(
        self,
        *,
        failed_only: bool = False,
        object_id: str | None = None,
        stage: str | None = None,
    ):
        conditions, values = [], []
        if failed_only:
            conditions.append("s.status='failed'")
        if object_id:
            conditions.append("o.object_id=?")
            values.append(object_id)
        if stage:
            conditions.append("s.stage=?")
            values.append(stage)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        return self.db.execute(
            """SELECT o.object_id,o.manifest_present,s.stage,s.status,s.attempt_count,s.finished_at,
                      s.error_category,s.error_message
               FROM objects o LEFT JOIN stage_state s ON o.object_id=s.object_id"""
            + where
            + " ORDER BY o.object_id, CASE s.stage "
            + " ".join(f"WHEN '{name}' THEN {i}" for i, name in enumerate(STAGES))
            + " ELSE 99 END",
            values,
        ).fetchall()

    def adopt_stage(
        self,
        object_id: str,
        stage: str,
        input_fp: str,
        output_fp: str,
        signature: str,
        artifact: Path,
    ) -> None:
        self.db.execute(
            """INSERT INTO stage_state(object_id,stage,status,input_fingerprint,output_fingerprint,stage_signature,
                                        artifact_path,attempt_count,started_at,finished_at)
               VALUES(?,?,'succeeded',?,?,?,?,0,?,?)
               ON CONFLICT(object_id,stage) DO UPDATE SET status='succeeded',input_fingerprint=excluded.input_fingerprint,
                 output_fingerprint=excluded.output_fingerprint,stage_signature=excluded.stage_signature,
                 artifact_path=excluded.artifact_path,finished_at=excluded.finished_at,error_category=NULL,error_message=NULL""",
            (
                object_id,
                stage,
                input_fp,
                output_fp,
                signature,
                self._portable_path(artifact),
                now(),
                now(),
            ),
        )
        self.db.commit()


def _object_record(row: sqlite3.Row) -> ObjectRecord:
    return ObjectRecord(**{key: row[key] for key in ObjectRecord.__dataclass_fields__})
