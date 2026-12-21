from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tqdm import tqdm

from .core import Settings
from .records import RECORD_FILENAME, checked_recently
from .source import FILES_FILENAME, Source
from .stages import BUILD_STAGES, STAGES, StageSignatures, stage_is_current
from .state import ObjectRecord, StateStore


@dataclass(frozen=True)
class WorkPlan:
    counts: dict[str, int]
    pending_object_ids: list[str]


def artifact_belongs_to_version(
    store: StateStore, artifact_path: str | None, version_dir: Path
) -> bool:
    """Return whether an existing recorded artifact belongs to a version."""
    if not artifact_path:
        return False
    path = store.resolve_path(artifact_path)
    return path.exists() and path.resolve().is_relative_to(version_dir.resolve())


class PipelinePlanner:
    """Build a conservative work plan from persisted pipeline state."""

    def __init__(
        self,
        settings: Settings,
        store: StateStore,
        source: Source,
        signatures: StageSignatures,
    ) -> None:
        self.settings = settings
        self.store = store
        self.source = source
        self.signatures = signatures

    def plan(self, object_ids: list[str], *, show_progress: bool = True) -> WorkPlan:
        counts = dict.fromkeys(STAGES, 0)
        pending: list[str] = []
        objects, stages = self.store.planning_snapshot(set(object_ids))

        for object_id in tqdm(
            object_ids,
            desc="Estimating remaining work",
            unit="object",
            disable=not show_progress,
        ):
            obj = objects.get(object_id)
            input_fp = obj.source_fingerprint if obj else None
            needs_source = self._needs_source(object_id, obj)
            needs_work = needs_source
            if needs_source:
                counts["source"] += 1

            version_dir = (
                self.settings.state_dir / "versions" / object_id / str(input_fp)
            )
            # Without its selection a version has no current artifacts.
            dirty = not input_fp or not (version_dir / FILES_FILENAME).exists()
            for stage in BUILD_STAGES:
                record = stages.get((object_id, stage))
                current = not dirty and stage_is_current(
                    record,
                    input_fp,
                    self.signatures(stage, version_dir),
                    artifact_is_current=bool(
                        record
                        and artifact_belongs_to_version(
                            self.store, record.artifact_path, version_dir
                        )
                    ),
                )
                if current:
                    input_fp = record.output_fingerprint or input_fp
                else:
                    counts[stage] += 1
                    dirty = True
                    needs_work = True
            if needs_work:
                pending.append(object_id)

        return WorkPlan(counts, pending)

    def _needs_source(self, object_id: str, obj: ObjectRecord | None) -> bool:
        cache_path = self.settings.state_dir / "sources" / object_id / RECORD_FILENAME
        return bool(
            not obj
            or not obj.source_cache_sha256
            or not cache_path.exists()
            or not checked_recently(obj.source_checked_at)
            or obj.source_inventory_signature != self.source.selection_signature
        )
