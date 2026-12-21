import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from searchlight_harvest.attempts import StageAttempts
from searchlight_harvest.core import TransientStageError, file_sha256
from searchlight_harvest.pipeline import Pipeline
from searchlight_harvest.records import RECORD_FILENAME, RecordFetcher
from searchlight_harvest.services import create_services
from searchlight_harvest.source import Validators
from searchlight_harvest.stages import (
    ALTO_EXTRACT_SIGNATURE,
    BUILD_STAGES,
    STAGES,
    StageSignatures,
)
from searchlight_harvest.state import StateStore
from tests.fake_source import RECORDS, FakeSource
from tests.support import OBJECT_ID, descriptor, make_settings, write_selection


@pytest.fixture
def store(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    store.reconcile_manifest({OBJECT_ID})
    yield store
    store.close()


def set_source(store, fingerprint):
    return store.set_source(
        OBJECT_ID,
        fingerprint,
        (descriptor("example.pdf"),),
        validators=Validators(),
        checked_at=None,
        cache_sha256="sha",
        inventory_signature=FakeSource.selection_signature,
    )


def test_source_change_invalidates_downstream_success(tmp_path, store):
    set_source(store, "old")
    for stage in BUILD_STAGES:
        artifact = tmp_path / stage
        artifact.write_text(stage)
        store.adopt_stage(OBJECT_ID, stage, "in", "out", "sig", artifact)

    assert set_source(store, "new")
    assert all(
        store.stage(OBJECT_ID, stage).status == "pending" for stage in BUILD_STAGES
    )


def test_same_source_does_not_invalidate(tmp_path, store):
    set_source(store, "same")
    artifact = tmp_path / "download"
    artifact.write_text("ok")
    store.adopt_stage(OBJECT_ID, "download", "in", "out", "sig", artifact)

    assert not set_source(store, "same")
    assert store.stage(OBJECT_ID, "download").status == "succeeded"


def test_set_source_records_the_selected_inventory(store):
    set_source(store, "fp")

    row = store.db.execute("SELECT * FROM source_files").fetchone()
    assert (row["object_id"], row["filename"], row["access"]) == (
        OBJECT_ID,
        "example.pdf",
        "public",
    )


def test_managed_paths_are_stored_relative_to_the_state_directory(tmp_path, store):
    artifact = tmp_path / "versions" / OBJECT_ID / "source" / "solr.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}")
    store.adopt_stage(OBJECT_ID, "document", "in", "out", "sig", artifact)
    store.mark_built(OBJECT_ID, str(artifact.parent))

    stored = store.stage(OBJECT_ID, "document").artifact_path

    assert stored == str(Path("versions") / OBJECT_ID / "source" / "solr.json")
    assert store.object(OBJECT_ID).current_artifact_dir == str(
        Path("versions") / OBJECT_ID / "source"
    )
    assert store.resolve_path(stored) == artifact.resolve()


def test_relative_artifact_path_survives_a_state_directory_move(tmp_path):
    original, moved = tmp_path / "original", tmp_path / "moved"
    store = StateStore(original / "state.sqlite3")
    store.reconcile_manifest({OBJECT_ID})
    artifact = original / "versions" / OBJECT_ID / "source" / "solr.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}")
    store.adopt_stage(OBJECT_ID, "document", "in", "out", "sig", artifact)
    store.close()

    original.rename(moved)
    store = StateStore(moved / "state.sqlite3")

    path = store.resolve_path(store.stage(OBJECT_ID, "document").artifact_path)
    assert path == (moved / "versions" / OBJECT_ID / "source" / "solr.json").resolve()
    assert path.exists()
    store.close()


def test_invalidate_marks_the_selected_stage_and_following_stages(tmp_path, store):
    for stage in STAGES:
        artifact = tmp_path / stage
        artifact.write_text(stage)
        store.adopt_stage(OBJECT_ID, stage, "in", "out", "sig", artifact)

    store.invalidate(OBJECT_ID, "chunk")

    assert store.stage(OBJECT_ID, "extract").status == "succeeded"
    assert store.stage(OBJECT_ID, "chunk").status == "pending"
    assert store.stage(OBJECT_ID, "document").status == "pending"


def test_transient_failure_is_retried_and_logged(tmp_path, store):
    run_id = store.start_run("manifest.csv")
    attempts = StageAttempts(make_settings(tmp_path, max_retries=2), store)
    artifact = tmp_path / "result"
    artifact.write_text("ok")
    operation = Mock(side_effect=[TransientStageError("later"), artifact])

    with patch("searchlight_harvest.attempts.time.sleep"):
        result, _ = attempts.run(
            run_id, OBJECT_ID, "download", "input", "signature", operation
        )

    assert result == artifact
    assert operation.call_count == 2
    assert store.stage(OBJECT_ID, "download").status == "succeeded"
    rows = store.db.execute("SELECT status,transient FROM attempts ORDER BY id")
    assert [tuple(row) for row in rows] == [("failed", 1), ("succeeded", None)]


def test_retry_after_overrides_exponential_delay(tmp_path, store):
    run_id = store.start_run("manifest.csv")
    attempts = StageAttempts(make_settings(tmp_path, max_retries=2), store)
    artifact = tmp_path / "result"
    artifact.write_text("ok")
    operation = Mock(
        side_effect=[TransientStageError("rate limited", retry_after=30), artifact]
    )

    with (
        patch("searchlight_harvest.attempts.random.random", return_value=0),
        patch("searchlight_harvest.attempts.time.sleep") as sleep,
    ):
        attempts.run(run_id, OBJECT_ID, "download", "input", "signature", operation)

    sleep.assert_called_once_with(30)
    log = tmp_path / "logs" / str(run_id) / OBJECT_ID / "download.jsonl"
    events = [json.loads(line) for line in log.read_text().splitlines()]
    retrying = next(event for event in events if event["event"] == "retrying")
    assert (retrying["retry_after_seconds"], retrying["delay_seconds"]) == (30, 30)


def test_deterministic_failure_is_not_retried(tmp_path, store):
    attempts = StageAttempts(make_settings(tmp_path, max_retries=5), store)
    operation = Mock(side_effect=ValueError("bad data"))

    with pytest.raises(ValueError):
        attempts.run(
            store.start_run("manifest.csv"),
            OBJECT_ID,
            "download",
            "input",
            "signature",
            operation,
        )

    assert operation.call_count == 1
    assert store.stage(OBJECT_ID, "download").status == "failed"
    assert store.stage(OBJECT_ID, "metadata").status == "blocked"


def seed_current_object(root, store, filename=None, *, fresh=True):
    """Record every stage of the fake source's object as current.

    ``filename`` replaces the selected files, to choose another strategy.
    """
    settings = make_settings(root)
    source = FakeSource()
    cache = root / "sources" / OBJECT_ID / RECORD_FILENAME
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps(RECORDS[OBJECT_ID]))
    version = RecordFetcher(settings, store, source, Mock()).version(OBJECT_ID, cache)
    store.set_source(
        OBJECT_ID,
        version.fingerprint,
        version.selection.files,
        validators=Validators(),
        checked_at=datetime.now(UTC).isoformat() if fresh else None,
        cache_sha256=file_sha256(cache),
        inventory_signature=source.selection_signature,
    )
    version_dir = root / "versions" / OBJECT_ID / version.fingerprint
    version_dir.mkdir(parents=True)
    (version_dir / "files.json").write_text(json.dumps(version.selection.to_dict()))
    if filename:
        write_selection(version_dir, descriptor(filename))
    (version_dir / RECORD_FILENAME).write_text(cache.read_text())
    signatures = StageSignatures(source, settings.llm)
    input_fp = version.fingerprint
    for stage in BUILD_STAGES:
        artifact = version_dir / f"{stage}.artifact"
        artifact.write_text(stage)
        output_fp = f"output-{stage}"
        store.adopt_stage(
            OBJECT_ID,
            stage,
            input_fp,
            output_fp,
            signatures(stage, version_dir),
            artifact,
        )
        input_fp = output_fp
    store.mark_built(OBJECT_ID, str(version_dir))
    return settings, version_dir


def plan(settings, store):
    return Pipeline(settings, store)._plan_work([OBJECT_ID], show_progress=False)


def test_fully_current_objects_are_not_queued(tmp_path, store):
    settings, _ = seed_current_object(tmp_path, store)

    estimate, pending = plan(settings, store)

    assert pending == []
    assert all(count == 0 for count in estimate.values())


def test_pdf_signature_change_does_not_queue_alto_extraction(tmp_path, store):
    settings, _ = seed_current_object(tmp_path, store, "page.xml")
    with patch("searchlight_harvest.stages.PDF_EXTRACT_SIGNATURE", "pymupdf4llm-next"):
        _, pending = plan(settings, store)

    assert pending == []


def test_extract_signature_mismatch_queues_extraction_and_later_stages(tmp_path, store):
    settings, _ = seed_current_object(tmp_path, store, "document.pdf")
    store.db.execute(
        "UPDATE stage_state SET stage_signature=? WHERE stage='extract'",
        (ALTO_EXTRACT_SIGNATURE,),
    )
    store.db.commit()

    estimate, pending = plan(settings, store)

    assert pending == [OBJECT_ID]
    assert (estimate["download"], estimate["metadata"]) == (0, 0)
    assert estimate["extract"] == estimate["document"] == 1


def test_changed_selection_rules_queue_the_source_stage_only(tmp_path, store):
    settings, _ = seed_current_object(tmp_path, store)
    store.db.execute("UPDATE objects SET source_inventory_signature='old-rules'")
    store.db.commit()

    estimate, pending = plan(settings, store)

    assert pending == [OBJECT_ID]
    assert estimate["source"] == 1
    assert all(estimate[stage] == 0 for stage in BUILD_STAGES)


def test_stale_source_check_queues_the_source_stage_only(tmp_path, store):
    settings, _ = seed_current_object(tmp_path, store, fresh=False)

    estimate, pending = plan(settings, store)

    assert pending == [OBJECT_ID]
    assert estimate["source"] == 1
    assert all(estimate[stage] == 0 for stage in BUILD_STAGES)


def test_current_artifacts_are_skipped_when_building(tmp_path, store):
    settings, version_dir = seed_current_object(tmp_path, store)
    progress = []
    services = create_services(FakeSource(), settings, store)
    services.attempts = Mock()
    factory = Mock()
    factory.create.return_value = services

    Pipeline(
        settings,
        store,
        progress_callback=lambda *event: progress.append(event),
        service_factory=factory,
    ).run_object(store.start_run("manifest.csv"), OBJECT_ID)

    services.attempts.run.assert_not_called()
    assert (OBJECT_ID, "source", "succeeded") in progress
    assert (OBJECT_ID, "document", "skipped") in progress
    assert store.resolve_path(store.object(OBJECT_ID).current_artifact_dir) == (
        version_dir.resolve()
    )

    store.invalidate(OBJECT_ID, "chunk")
    estimate, _ = plan(settings, store)
    assert estimate["extract"] == 0
    assert estimate["chunk"] == estimate["embed"] == estimate["document"] == 1
