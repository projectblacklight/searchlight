from __future__ import annotations

import json
import sqlite3
import sys
import time
from array import array
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore, Lock

import pyarrow as pa
import pyarrow.parquet as pq
import requests

from .core import StageError, TransientStageError, previous_versions
from .llm import LlmSettings, http_error_message, retry_after_seconds
from .stages import embed_signature

EMBEDDING_BATCH_SIZE = 50
EMBEDDING_CONCURRENCY = 2
# A 429 pauses every embedding request until the API's quota window resets,
# instead of consuming the stage's retry attempts.
RATE_LIMIT_FALLBACK_WAIT = 60.0
RATE_LIMIT_RESET_BUFFER = 1.0
RATE_LIMIT_MAX_WAIT = 30 * 60.0
CHECKPOINT_FILENAME = "embeddings.checkpoint.sqlite3"
# Parquet schema metadata recording which embedding configuration made the vectors.
SIGNATURE_METADATA_KEY = b"searchlight_harvest_embed_signature"
_embedding_slots = BoundedSemaphore(EMBEDDING_CONCURRENCY)


class RateLimitGate:
    """Hold every embedding request until the shared quota window reopens.

    ``shared`` is an optional ``multiprocessing.Value("d")`` so worker processes
    honor a 429 seen by any of them. The monotonic clock is system-wide, so its
    readings are comparable across processes.
    """

    def __init__(self, shared=None) -> None:
        self._shared = shared
        self._lock = shared.get_lock() if shared is not None else Lock()
        self._local_open_at = 0.0

    @property
    def _open_at(self) -> float:
        return self._shared.value if self._shared is not None else self._local_open_at

    @_open_at.setter
    def _open_at(self, value: float) -> None:
        if self._shared is not None:
            self._shared.value = value
        else:
            self._local_open_at = value

    def close_for(self, seconds: float) -> None:
        with self._lock:
            self._open_at = max(self._open_at, time.monotonic() + seconds)

    def wait(self) -> None:
        while True:
            with self._lock:
                delay = self._open_at - time.monotonic()
            if delay <= 0:
                return
            time.sleep(delay)


_rate_limit = RateLimitGate()


def create_shared_limits(context) -> tuple:
    """Create embedding limits that worker processes share via ``install_shared_limits``."""
    return context.BoundedSemaphore(EMBEDDING_CONCURRENCY), context.Value("d", 0.0)


def install_shared_limits(slots, open_at) -> None:
    """Replace this process's embedding limits with ones shared across processes."""
    global _embedding_slots, _rate_limit
    _embedding_slots = slots
    _rate_limit = RateLimitGate(open_at)


def retrieval_title(metadata: dict) -> str:
    """Return the primary display title used to contextualize embeddings."""
    value = metadata.get("title_display_tesi")
    if isinstance(value, list):
        value = next(
            (
                str(item).strip()
                for item in value
                if item is not None and str(item).strip()
            ),
            None,
        )
    return str(value).strip() if value else "none"


def retrieval_document(title: str, text: str) -> str:
    """Format a chunk for asymmetric retrieval.

    Queries must be formatted as ``task: question answering | query: <text>``.
    """
    return f"title: {title} | text: {text}"


def embedding_input_fingerprint(llm: LlmSettings, texts: list[str]) -> str:
    """Identify the exact ordered inputs and embedding configuration."""
    digest = sha256()
    digest.update(f"{llm.embedding_model}\0{llm.embedding_dimensions}\0".encode())
    for text in texts:
        encoded = text.encode()
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def vector_bytes(vector: list[float]) -> bytes:
    values = array("f", vector)
    if sys.byteorder != "little":
        values.byteswap()
    return values.tobytes()


def vector_from_bytes(value: bytes) -> list[float]:
    values = array("f")
    values.frombytes(value)
    if sys.byteorder != "little":
        values.byteswap()
    return list(values)


class EmbeddingCheckpoint:
    """Persist completed vectors so a failed embedding stage can resume."""

    def __init__(self, path: Path, fingerprint: str, count: int) -> None:
        self.count = count
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS metadata "
            "(id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS embeddings "
            "(chunk_index INTEGER PRIMARY KEY, embedding BLOB NOT NULL)"
        )
        stored = self.db.execute(
            "SELECT fingerprint FROM metadata WHERE id=1"
        ).fetchone()
        if not stored or stored[0] != fingerprint:
            self.db.execute("DELETE FROM embeddings")
            self.db.execute(
                "INSERT INTO metadata(id,fingerprint) VALUES(1,?) "
                "ON CONFLICT(id) DO UPDATE SET fingerprint=excluded.fingerprint",
                (fingerprint,),
            )
        self.db.commit()

    def load(self) -> list[list[float] | None]:
        vectors: list[list[float] | None] = [None] * self.count
        for index, value in self.db.execute(
            "SELECT chunk_index,embedding FROM embeddings"
        ):
            vectors[index] = vector_from_bytes(value)
        return vectors

    def save(self, index: int, vector: list[float]) -> None:
        self.save_many([(index, vector)])

    def save_many(self, items: list[tuple[int, list[float]]]) -> None:
        self.db.executemany(
            "INSERT OR REPLACE INTO embeddings(chunk_index,embedding) VALUES(?,?)",
            [(index, sqlite3.Binary(vector_bytes(vector))) for index, vector in items],
        )
        self.db.commit()

    def close(self) -> None:
        self.db.close()


class Embedder:
    """Add embedding vectors to every chunk in an object."""

    def __init__(self, llm: LlmSettings) -> None:
        self.llm = llm
        self.signature = embed_signature(llm)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Request and validate one embedding batch under the global limit."""
        deadline = time.monotonic() + RATE_LIMIT_MAX_WAIT
        while True:
            with _embedding_slots:
                # Check the gate while holding a slot so queued requests see a
                # 429 that arrived while they were waiting for the semaphore.
                _rate_limit.wait()
                try:
                    response = requests.post(
                        self.llm.url("embeddings"),
                        headers=self.llm.headers(),
                        json={
                            "model": self.llm.embedding_model,
                            "input": texts,
                            "dimensions": self.llm.embedding_dimensions,
                        },
                        timeout=120,
                    )
                except (requests.Timeout, requests.ConnectionError) as exc:
                    raise TransientStageError(str(exc)) from exc

                if response.status_code == 429:
                    retry_after = retry_after_seconds(response)
                    if time.monotonic() >= deadline:
                        raise TransientStageError(
                            http_error_message(response), retry_after=retry_after
                        )
                    if retry_after is None:
                        retry_after = RATE_LIMIT_FALLBACK_WAIT
                    _rate_limit.close_for(retry_after + RATE_LIMIT_RESET_BUFFER)
                    continue
                if response.status_code >= 500:
                    raise TransientStageError(
                        http_error_message(response),
                        retry_after=retry_after_seconds(response),
                    )
                if response.status_code >= 400:
                    raise StageError(http_error_message(response))
            break

        try:
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            vectors = [list(map(float, item["embedding"])) for item in data]
        except (KeyError, TypeError, ValueError) as exc:
            raise StageError("Embedding response was invalid") from exc
        if len(vectors) != len(texts):
            raise StageError(
                f"Embedding API returned {len(vectors)} embeddings "
                f"for {len(texts)} inputs"
            )
        for index, vector in enumerate(vectors):
            if len(vector) != self.llm.embedding_dimensions:
                raise StageError(
                    f"Embedding {index} had {len(vector)} dimensions; "
                    f"expected {self.llm.embedding_dimensions}"
                )
        return vectors

    def previous_vectors(self, version_dir: Path) -> dict[str, list[float]]:
        """Map exact retrieval inputs to vectors embedded for earlier versions."""
        reusable: dict[str, list[float]] = {}
        for previous in previous_versions(version_dir):
            path = previous / "embeddings.parquet"
            if not path.exists():
                continue
            stored = (pq.read_schema(path).metadata or {}).get(SIGNATURE_METADATA_KEY)
            if stored is None or stored.decode() != self.signature:
                continue
            title = retrieval_title(
                json.loads((previous / "metadata.json").read_text())
            )
            table = pq.read_table(path, columns=["text", "embedding"])
            for text, vector in zip(
                table.column("text").to_pylist(),
                table.column("embedding").to_pylist(),
                strict=True,
            ):
                reusable.setdefault(retrieval_document(title, text), vector)
        return reusable

    def run(self, version_dir: Path) -> Path:
        table = pq.read_table(version_dir / "chunks.parquet")
        title = retrieval_title(json.loads((version_dir / "metadata.json").read_text()))
        texts = [
            retrieval_document(title, text) for text in table.column("text").to_pylist()
        ]
        checkpoint = EmbeddingCheckpoint(
            version_dir / CHECKPOINT_FILENAME,
            embedding_input_fingerprint(self.llm, texts),
            len(texts),
        )
        try:
            vectors = checkpoint.load()
            missing = [index for index, vector in enumerate(vectors) if vector is None]
            if missing:
                previous = self.previous_vectors(version_dir)
                reused = [
                    (index, previous[texts[index]])
                    for index in missing
                    if texts[index] in previous
                ]
                checkpoint.save_many(reused)
                for index, vector in reused:
                    vectors[index] = vector
                missing = [index for index in missing if vectors[index] is None]
            batches = [
                missing[start : start + EMBEDDING_BATCH_SIZE]
                for start in range(0, len(missing), EMBEDDING_BATCH_SIZE)
            ]
            executor = ThreadPoolExecutor(max_workers=EMBEDDING_CONCURRENCY)
            futures = {
                executor.submit(
                    self.embed_batch, [texts[index] for index in indices]
                ): indices
                for indices in batches
            }
            try:
                for future in as_completed(futures):
                    indices = futures[future]
                    for index, vector in zip(indices, future.result(), strict=True):
                        checkpoint.save(index, vector)
                        vectors[index] = vector
            finally:
                for future in futures:
                    future.cancel()
                executor.shutdown(wait=True, cancel_futures=True)
        finally:
            checkpoint.close()

        output = version_dir / "embeddings.parquet"
        output_table = table.append_column(
            "embedding",
            pa.array(
                vectors,
                type=pa.list_(pa.float32(), self.llm.embedding_dimensions),
            ),
        )
        output_table = output_table.replace_schema_metadata(
            {SIGNATURE_METADATA_KEY: self.signature.encode()}
        )
        pq.write_table(output_table, output, compression="zstd")
        return output
