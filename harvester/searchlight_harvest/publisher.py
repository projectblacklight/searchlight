from __future__ import annotations

import concurrent.futures
import hashlib
import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests
from tqdm import tqdm

from .core import (
    EventLog,
    Settings,
    StageError,
    TransientStageError,
    classify_exception,
    exclusive_state,
    interruptible_thread_pool,
)
from .state import StateStore

COMMIT_WITHIN_MS = 60_000


@dataclass(frozen=True)
class PublicationItem:
    object_id: str
    source_fp: str
    document_fp: str
    version_dir: Path

    @property
    def document_path(self) -> Path:
        return self.version_dir / "solr.json"


class BatchPublishError(StageError):
    """A Solr rejection that may be isolated by dividing the batch."""

    def __init__(self, message: str, *, splittable: bool = False) -> None:
        super().__init__(message)
        self.splittable = splittable


PublishBatch = Callable[[list[PublicationItem]], dict[str, Path]]
PublicationResult = tuple[str, str, Exception | None]


class SolrPublisher:
    """Send a batch of root/child document blocks to Solr."""

    def __init__(self, settings: Settings, http: requests.Session) -> None:
        self.settings = settings
        self.http = http
        self.http.verify = settings.verify_tls

    def publish_batch(self, items: list[PublicationItem]) -> dict[str, Path]:
        if not items:
            return {}

        documents: dict[str, dict] = {}
        commands: list[str] = []
        for item in items:
            document = json.loads(item.document_path.read_text())
            documents[item.object_id] = document
            commands.append(
                '"delete":' + json.dumps({"id": item.object_id}, separators=(",", ":"))
            )
            commands.append(
                '"add":' + json.dumps({"doc": document}, separators=(",", ":"))
            )
        payload = "{" + ",".join(commands) + "}"

        target_url = self.settings.solr_url.rstrip("/")
        response = self.http.post(
            f"{target_url}/update",
            data=payload.encode(),
            headers={"Content-Type": "application/json"},
            params={"wt": "json", "commitWithin": COMMIT_WITHIN_MS},
            allow_redirects=False,
            timeout=300,
        )
        self._check_response(response, "update", splittable_statuses={400, 413})

        target_key = hashlib.sha256(target_url.encode()).hexdigest()[:12]
        published_at = datetime.now(UTC).isoformat()
        receipts: dict[str, Path] = {}
        for item in items:
            receipt = item.version_dir / f"published-{target_key}.json"
            receipt.write_text(
                json.dumps(
                    {
                        "object_id": item.object_id,
                        "target": target_url,
                        "source_fingerprint": item.source_fp,
                        "document_fingerprint": item.document_fp,
                        "child_count": documents[item.object_id]["child_count_i"],
                        "published_at": published_at,
                        "commit_within_ms": COMMIT_WITHIN_MS,
                    }
                ),
                encoding="utf-8",
            )
            receipts[item.object_id] = receipt
        return receipts

    def delete_objects(self, object_ids: list[str]) -> None:
        """Delete each object's whole nested block; absent objects are a no-op."""
        if not object_ids:
            return
        payload = (
            "{"
            + ",".join(
                '"delete":'
                + json.dumps({"query": f'_root_:"{object_id}"'}, separators=(",", ":"))
                for object_id in sorted(object_ids)
            )
            + "}"
        )
        response = self.http.post(
            f"{self.settings.solr_url.rstrip('/')}/update",
            data=payload.encode(),
            headers={"Content-Type": "application/json"},
            params={"wt": "json", "commitWithin": COMMIT_WITHIN_MS},
            allow_redirects=False,
            timeout=300,
        )
        self._check_response(response, "delete")

    @staticmethod
    def _check_response(
        response: requests.Response,
        operation: str,
        *,
        splittable_statuses: set[int] | None = None,
    ) -> dict:
        if 300 <= response.status_code < 400:
            location = response.headers.get("Location", "an authentication page")
            raise StageError(f"Solr {operation} redirected to {location}")
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientStageError(
                f"Solr {operation} HTTP {response.status_code}: {response.text[:500]}"
            )
        if response.status_code != 200:
            raise BatchPublishError(
                f"Solr {operation} HTTP {response.status_code}: {response.text[:500]}",
                splittable=response.status_code in (splittable_statuses or set()),
            )
        try:
            data = response.json()
        except requests.exceptions.JSONDecodeError as exc:
            raise StageError(
                f"Solr {operation} returned non-JSON: {response.text[:500]}"
            ) from exc
        if data.get("responseHeader", {}).get("status", 0) != 0:
            raise BatchPublishError(
                f"Solr {operation} failed: {response.text[:500]}",
                splittable=True,
            )
        return data


class CorpusPublisher:
    """Select, batch, publish, and track ready manifest documents."""

    def __init__(self, settings: Settings, store: StateStore) -> None:
        self.settings = settings
        self.store = store

    def publish(
        self,
        manifest: Path,
        object_ids: set[str],
        publish_batch: PublishBatch,
        *,
        force: bool = False,
        show_progress: bool = True,
    ) -> dict:
        """Publish the ready documents of ``object_ids``, the manifest's objects."""
        with exclusive_state(self.settings.state_dir):
            return self._publish_locked(
                manifest, sorted(object_ids), publish_batch, force, show_progress
            )

    def _publish_locked(
        self,
        manifest: Path,
        object_ids: list[str],
        publish_batch: PublishBatch,
        force: bool,
        show_progress: bool,
    ) -> dict:
        target_url = self.settings.solr_url.rstrip("/")
        run_id = self.store.start_run(str(manifest.resolve()))
        summary = {
            "target": target_url,
            "total": len(object_ids),
            "published": 0,
            "skipped": 0,
            "not_ready": 0,
            "failed": 0,
            "planned_batches": 0,
        }

        try:
            ready = self._ready_items(object_ids, target_url, force, summary)
            batches = self._batches(ready)
            summary["planned_batches"] = len(batches)

            def process(items: list[PublicationItem]) -> list[PublicationResult]:
                worker_store = StateStore(self.store.path)
                try:
                    return self._publish_with_retries(
                        run_id,
                        target_url,
                        items,
                        publish_batch,
                        worker_store,
                    )
                finally:
                    worker_store.close()

            already_done = summary["skipped"] + summary["not_ready"]
            with interruptible_thread_pool(self.settings.workers) as executor:
                futures = [executor.submit(process, batch) for batch in batches]
                with tqdm(
                    total=len(object_ids),
                    initial=already_done,
                    desc=f"Publishing to {target_url}",
                    unit="object",
                    disable=not show_progress,
                ) as progress:
                    for future in concurrent.futures.as_completed(futures):
                        for object_id, status, error in future.result():
                            summary[status] += 1
                            if error:
                                tqdm.write(f"FAIL {object_id}: {error}")
                            progress.update(1)
            result_status = (
                "failed" if summary["failed"] or summary["not_ready"] else "succeeded"
            )
            self.store.finish_run(run_id, result_status, summary)
            return summary
        except BaseException:
            self.store.finish_run(run_id, "interrupted", summary)
            raise

    def _ready_items(
        self,
        object_ids: list[str],
        target_url: str,
        force: bool,
        summary: dict,
    ) -> list[PublicationItem]:
        ready: list[PublicationItem] = []
        for object_id in object_ids:
            obj = self.store.object(object_id)
            document = self.store.stage(object_id, "document")
            ready_document = bool(
                obj
                and obj.source_fingerprint
                and document
                and document.status == "succeeded"
                and document.output_fingerprint
                and self.store.resolve_path(document.artifact_path).exists()
            )
            if not ready_document:
                summary["not_ready"] += 1
                continue
            if not force and self.store.publication_is_current(
                object_id, target_url, document.output_fingerprint
            ):
                summary["skipped"] += 1
                continue
            ready.append(
                PublicationItem(
                    object_id,
                    obj.source_fingerprint,
                    document.output_fingerprint,
                    self.store.resolve_path(document.artifact_path).parent,
                )
            )
        return ready

    def _batches(self, items: list[PublicationItem]) -> list[list[PublicationItem]]:
        batches: list[list[PublicationItem]] = []
        batch: list[PublicationItem] = []
        batch_bytes = 0
        for item in items:
            item_bytes = item.document_path.stat().st_size
            if batch and (
                len(batch) >= self.settings.publish_batch_size
                or batch_bytes + item_bytes > self.settings.publish_max_batch_bytes
            ):
                batches.append(batch)
                batch = []
                batch_bytes = 0
            batch.append(item)
            batch_bytes += item_bytes
        if batch:
            batches.append(batch)
        return batches

    def _publish_with_retries(
        self,
        run_id: int,
        target_url: str,
        items: list[PublicationItem],
        publish_batch: PublishBatch,
        store: StateStore,
    ) -> list[PublicationResult]:
        target_key = hashlib.sha256(target_url.encode()).hexdigest()[:12]
        logs = {
            item.object_id: EventLog(
                self.settings.state_dir
                / "logs"
                / "publish"
                / target_key
                / f"{item.object_id}.jsonl"
            )
            for item in items
        }
        last_error: Exception | None = None
        for retry in range(self.settings.max_retries):
            attempts: dict[str, int] = {}
            for item in items:
                attempt = store.begin_publication(
                    item.object_id,
                    target_url,
                    item.source_fp,
                    item.document_fp,
                )
                attempts[item.object_id] = attempt
                logs[item.object_id].write(
                    run_id=run_id,
                    object_id=item.object_id,
                    stage="publish",
                    target=target_url,
                    attempt=attempt,
                    batch_size=len(items),
                    event="started",
                )
            try:
                receipts = publish_batch(items)
                missing = [
                    item.object_id for item in items if item.object_id not in receipts
                ]
                if missing:
                    raise StageError(
                        "Publisher returned no receipt for: " + ", ".join(missing)
                    )
            except Exception as exc:
                last_error = exc
                transient, category = classify_exception(exc)
                for item in items:
                    store.finish_publication(
                        item.object_id,
                        target_url,
                        "failed",
                        category=category,
                        message=str(exc),
                    )
                    logs[item.object_id].write(
                        run_id=run_id,
                        object_id=item.object_id,
                        stage="publish",
                        target=target_url,
                        attempt=attempts[item.object_id],
                        batch_size=len(items),
                        event="failed",
                        transient=transient,
                        error_category=category,
                        error_message=str(exc),
                    )
                if transient and retry + 1 < self.settings.max_retries:
                    time.sleep(min(60.0, 2**retry + random.random()))
                    continue
                if (
                    isinstance(exc, BatchPublishError)
                    and exc.splittable
                    and len(items) > 1
                ):
                    midpoint = len(items) // 2
                    return self._publish_with_retries(
                        run_id,
                        target_url,
                        items[:midpoint],
                        publish_batch,
                        store,
                    ) + self._publish_with_retries(
                        run_id,
                        target_url,
                        items[midpoint:],
                        publish_batch,
                        store,
                    )
                return [(item.object_id, "failed", exc) for item in items]

            for item in items:
                receipt = receipts[item.object_id]
                store.finish_publication(
                    item.object_id,
                    target_url,
                    "succeeded",
                    receipt_path=str(receipt),
                )
                logs[item.object_id].write(
                    run_id=run_id,
                    object_id=item.object_id,
                    stage="publish",
                    target=target_url,
                    attempt=attempts[item.object_id],
                    batch_size=len(items),
                    event="succeeded",
                )
            return [(item.object_id, "published", None) for item in items]
        return [(item.object_id, "failed", last_error) for item in items]
