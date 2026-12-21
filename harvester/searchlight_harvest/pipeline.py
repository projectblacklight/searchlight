from __future__ import annotations

import concurrent.futures
import multiprocessing
import queue
import shutil
import signal
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from tqdm import tqdm

from .core import (
    EventLog,
    Settings,
    StageError,
    exclusive_state,
    interruptible_process_pool,
    write_json,
)
from .embed import create_shared_limits, install_shared_limits
from .planner import PipelinePlanner, artifact_belongs_to_version
from .records import RECORD_FILENAME
from .services import (
    DefaultPipelineServiceFactory,
    PipelineServiceFactory,
    PipelineServices,
)
from .source import FILES_FILENAME
from .stages import BUILD_STAGES, stage_is_current
from .state import StateStore

_worker_events = None


def _init_object_worker(events, embedding_slots, rate_limit_open_at) -> None:
    """Prepare a worker process to build objects for the coordinator."""
    # The coordinator handles Ctrl-C and terminates workers itself.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    global _worker_events
    _worker_events = events
    install_shared_limits(embedding_slots, rate_limit_open_at)


def _build_object(
    settings: Settings,
    store_path: Path,
    run_id: int,
    object_id: str,
    service_factory: PipelineServiceFactory,
) -> tuple[str, str | None]:
    """Build one object in a worker process; errors return as text to pickle safely."""
    store = StateStore(store_path)
    try:
        Pipeline(
            settings,
            store,
            progress_callback=lambda item, stage, event: _worker_events.put(
                (item, stage, event)
            ),
            service_factory=service_factory,
        ).run_object(run_id, object_id)
        return object_id, None
    except Exception as exc:
        return object_id, str(exc) or type(exc).__name__
    finally:
        store.close()


class Pipeline:
    """Coordinate resumable object builds without contacting Solr."""

    def __init__(
        self,
        settings: Settings,
        store: StateStore,
        progress_callback: Callable[[str, str, str], None] | None = None,
        service_factory: PipelineServiceFactory | None = None,
    ):
        self.settings = settings
        self.store = store
        self.progress_callback = progress_callback
        self.service_factory = service_factory or DefaultPipelineServiceFactory()

    def _progress(self, object_id: str, stage: str, event: str) -> None:
        if self.progress_callback:
            self.progress_callback(object_id, stage, event)

    def run(
        self,
        manifest: Path,
        object_ids: set[str],
        *,
        only: set[str] | None = None,
        show_progress: bool = True,
    ) -> dict:
        """Build the manifest's objects, or those in ``only``, without Solr.

        ``object_ids`` are the manifest's objects, less any suppressed ones.
        """
        with exclusive_state(self.settings.state_dir):
            return self._run_locked(
                manifest, object_ids, only=only, show_progress=show_progress
            )

    def _plan_work(
        self, object_ids: list[str], *, show_progress: bool = True
    ) -> tuple[dict[str, int], list[str]]:
        """Estimate stage work and select objects that need to enter the pool."""
        with self.service_factory.create(self.settings, self.store) as services:
            plan = PipelinePlanner(
                self.settings, self.store, services.source, services.signatures
            ).plan(object_ids, show_progress=show_progress)
        return plan.counts, plan.pending_object_ids

    def _run_locked(
        self,
        manifest: Path,
        object_ids: set[str],
        *,
        only: set[str] | None = None,
        show_progress: bool = True,
    ) -> dict:
        new, absent = self.store.reconcile_manifest(object_ids)
        selected = sorted(object_ids if only is None else object_ids & only)
        run_id = self.store.start_run(str(manifest.resolve()))
        summary = {
            "total": len(selected),
            "succeeded": 0,
            "failed": 0,
            "new": len(new),
            "absent": len(absent),
        }
        try:
            estimate, pending_object_ids = self._plan_work(
                selected, show_progress=show_progress
            )
            already_current = len(selected) - len(pending_object_ids)
            summary["already_current"] = already_current
            summary["succeeded"] = already_current
            print(
                "Estimated work if source records are unchanged: "
                + ", ".join(f"{stage}={count:,}" for stage, count in estimate.items()),
                flush=True,
            )
            print(
                "Changed source records may increase downstream work during the run.",
                flush=True,
            )
            # Each object builds in its own process so CPU-bound stages
            # (chunking, embedding reuse, Solr JSON) are not serialized by the GIL.
            context = multiprocessing.get_context("spawn")
            progress_events = context.Queue()
            workers = max(1, min(self.settings.workers, len(pending_object_ids)))
            if pending_object_ids:
                print(f"Object build worker processes: {workers}", flush=True)
            with interruptible_process_pool(
                workers,
                mp_context=context,
                initializer=_init_object_worker,
                initargs=(progress_events, *create_shared_limits(context)),
            ) as executor:
                pending = {
                    executor.submit(
                        _build_object,
                        self.settings,
                        self.store.path,
                        run_id,
                        object_id,
                        self.service_factory,
                    )
                    for object_id in pending_object_ids
                }
                active: dict[str, str] = {}
                # Progress events travel separately from results, so a late
                # event must not mark a finished object active again.
                finished: set[str] = set()
                last_refresh = 0.0
                with tqdm(
                    total=len(selected),
                    initial=already_current,
                    desc="Processing pipeline objects",
                    unit="object",
                    disable=not show_progress,
                ) as progress:
                    while pending:
                        done, pending = concurrent.futures.wait(
                            pending,
                            timeout=0.25,
                            return_when=concurrent.futures.FIRST_COMPLETED,
                        )
                        while True:
                            try:
                                object_id, stage, event = progress_events.get_nowait()
                            except queue.Empty:
                                break
                            if object_id in finished:
                                continue
                            if event == "started":
                                active[object_id] = stage
                            elif active.get(object_id) == stage:
                                active.pop(object_id, None)
                        for future in done:
                            try:
                                object_id, error = future.result()
                            except concurrent.futures.process.BrokenProcessPool as exc:
                                raise StageError(
                                    "An object build worker process exited "
                                    "unexpectedly; rerun to resume"
                                ) from exc
                            finished.add(object_id)
                            active.pop(object_id, None)
                            if error is None:
                                summary["succeeded"] += 1
                            else:
                                summary["failed"] += 1
                                tqdm.write(f"FAIL {object_id}: {error}")
                            progress.update(1)
                        active_counts = Counter(active.values())
                        activity = (
                            ",".join(
                                f"{stage}:{count}"
                                for stage, count in sorted(active_counts.items())
                            )
                            or "waiting"
                        )
                        progress.set_postfix_str(
                            f"remaining={len(pending):,} active={activity} "
                            f"ok={summary['succeeded']:,} failed={summary['failed']:,}",
                            refresh=False,
                        )
                        now = time.monotonic()
                        if done or now - last_refresh >= 1:
                            progress.refresh()
                            last_refresh = now
            self.store.finish_run(
                run_id, "failed" if summary["failed"] else "succeeded", summary
            )
        except BaseException:
            self.store.finish_run(run_id, "interrupted", summary)
            raise
        return summary

    def run_object(self, run_id: int, object_id: str) -> None:
        """Run one object through every non-current build stage in order."""
        with self.service_factory.create(self.settings, self.store) as services:
            self._run_object(run_id, object_id, services)

    def _run_object(
        self, run_id: int, object_id: str, services: PipelineServices
    ) -> None:
        self._progress(object_id, "source", "started")
        try:
            version = services.records.fetch(run_id, object_id)
        except Exception:
            self._progress(object_id, "source", "failed")
            raise
        self._progress(object_id, "source", "succeeded")
        source_fp = version.fingerprint
        version_dir = self.settings.state_dir / "versions" / object_id / source_fp
        version_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(version.record_path, version_dir / RECORD_FILENAME)
        write_json(version_dir / FILES_FILENAME, version.selection.to_dict())

        input_fp = source_fp
        outputs: dict[str, str] = {}
        reuse_extract: Path | None = None
        operations: dict[str, Callable[[], Path]] = {
            "download": lambda: services.downloader.run(
                object_id, version.selection, version_dir
            ),
            "metadata": lambda: services.metadata.run(object_id, version_dir),
            "extract": lambda: services.extractor.run(
                version_dir, outputs["download"], reuse_from=reuse_extract
            ),
            "chunk": lambda: services.chunker.run(object_id, version_dir),
            "embed": lambda: services.embedder.run(version_dir),
            "document": lambda: services.document_builder.run(
                object_id, source_fp, version_dir
            ),
        }
        for stage in BUILD_STAGES:
            signature = services.signatures(stage, version_dir)
            record = self.store.stage(object_id, stage)
            if stage_is_current(
                record,
                input_fp,
                signature,
                artifact_is_current=bool(
                    record
                    and artifact_belongs_to_version(
                        self.store, record.artifact_path, version_dir
                    )
                ),
            ):
                input_fp = record.output_fingerprint or input_fp
                outputs[stage] = input_fp
                self._progress(object_id, stage, "skipped")
                continue
            if stage == "extract":
                reuse_extract = services.extractor.reusable_output(
                    version_dir, outputs["download"]
                )
                if reuse_extract is not None:
                    EventLog(
                        self.settings.state_dir
                        / "logs"
                        / str(run_id)
                        / object_id
                        / "extract.jsonl"
                    ).write(
                        run_id=run_id,
                        object_id=object_id,
                        stage="extract",
                        event="reusing_previous_extraction",
                        reuse_from=str(reuse_extract),
                    )
            self._progress(object_id, stage, "started")
            try:
                _, output_fp = services.attempts.run(
                    run_id, object_id, stage, input_fp, signature, operations[stage]
                )
            except Exception:
                self._progress(object_id, stage, "failed")
                raise
            self._progress(object_id, stage, "succeeded")
            input_fp = output_fp
            outputs[stage] = input_fp
        self.store.mark_built(object_id, str(version_dir))
