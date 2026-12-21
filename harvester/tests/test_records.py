import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from searchlight_harvest.attempts import StageAttempts
from searchlight_harvest.core import TransientStageError, file_sha256
from searchlight_harvest.pipeline import Pipeline
from searchlight_harvest.records import RECORD_FILENAME, RecordFetcher
from searchlight_harvest.source import MetadataResponse, Validators
from searchlight_harvest.state import StateStore
from tests.fake_source import RECORDS, FakeSource
from tests.support import OBJECT_ID, make_settings

RECORD = RECORDS[OBJECT_ID]


@pytest.fixture
def store(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    store.reconcile_manifest({OBJECT_ID})
    yield store
    store.close()


@pytest.fixture
def source():
    source = FakeSource()
    source.fetch_metadata = Mock(
        return_value=MetadataResponse(RECORD, Validators('W/"new"', None))
    )
    return source


@pytest.fixture
def fetcher(tmp_path, store, source):
    settings = make_settings(tmp_path)
    return RecordFetcher(settings, store, source, StageAttempts(settings, store))


@pytest.fixture
def cache(tmp_path):
    path = tmp_path / "sources" / OBJECT_ID / RECORD_FILENAME
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(RECORD, sort_keys=True))
    return path


def seed(
    store, fetcher, cache, *, fresh=False, etag='W/"old"', inventory="fake-selection-v1"
):
    version = fetcher.version(OBJECT_ID, cache)
    checked_at = datetime.now(UTC) - timedelta(days=1 if fresh else 8)
    store.set_source(
        OBJECT_ID,
        version.fingerprint,
        version.selection.files,
        validators=Validators(etag, "Wed, 29 Jul 2026 19:04:31 GMT"),
        checked_at=checked_at.isoformat(),
        cache_sha256=file_sha256(cache),
        inventory_signature=inventory,
    )
    return version


def test_recent_valid_cache_is_used_without_asking_the_source(
    tmp_path, store, source, fetcher, cache
):
    seeded = seed(store, fetcher, cache, fresh=True)
    checked_at = store.object(OBJECT_ID).source_checked_at

    version = fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)

    assert version.fingerprint == seeded.fingerprint
    assert version.record_path == cache
    source.fetch_metadata.assert_not_called()
    # The freshness window does not slide without a real check.
    assert store.object(OBJECT_ID).source_checked_at == checked_at
    attempts = store.db.execute(
        "SELECT count(*) FROM attempts WHERE stage='source'"
    ).fetchone()[0]
    assert attempts == 0
    estimate, _ = Pipeline(make_settings(tmp_path), store)._plan_work(
        [OBJECT_ID], show_progress=False
    )
    assert estimate["source"] == 0


def test_stale_cache_is_revalidated_with_its_validators(store, source, fetcher, cache):
    seeded = seed(store, fetcher, cache)
    source.fetch_metadata.return_value = MetadataResponse(None, Validators())

    version = fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)

    source.fetch_metadata.assert_called_once_with(
        OBJECT_ID, Validators('W/"old"', "Wed, 29 Jul 2026 19:04:31 GMT")
    )
    assert version.fingerprint == seeded.fingerprint
    stored = store.object(OBJECT_ID)
    # Validators the response omitted are kept.
    assert stored.source_etag == 'W/"old"'
    assert datetime.fromisoformat(stored.source_checked_at) > datetime.now(
        UTC
    ) - timedelta(minutes=1)


def test_changed_record_replaces_the_cache_and_its_validators(
    store, source, fetcher, cache
):
    seeded = seed(store, fetcher, cache)
    changed = {**RECORD, "title": "Changed"}
    source.fetch_metadata.return_value = MetadataResponse(
        changed, Validators('W/"new"', None)
    )

    version = fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)

    assert version.fingerprint != seeded.fingerprint
    assert json.loads(cache.read_text()) == changed
    assert store.object(OBJECT_ID).source_etag == 'W/"new"'
    assert store.stage(OBJECT_ID, "source").output_fingerprint == version.fingerprint


def test_corrupt_cache_is_fetched_without_validators(store, source, fetcher, cache):
    seed(store, fetcher, cache, fresh=True)
    cache.write_text("corrupt")

    fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)

    source.fetch_metadata.assert_called_once_with(OBJECT_ID, None)
    assert json.loads(cache.read_text()) == RECORD


def test_unchanged_response_without_a_cache_fails(store, source, fetcher):
    source.fetch_metadata.return_value = MetadataResponse(None, Validators())

    with pytest.raises(Exception, match="no valid cached record"):
        fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)


def test_changed_selection_rules_rerecord_the_cache_without_a_fetch(
    store, source, fetcher, cache
):
    seed(store, fetcher, cache, fresh=True, inventory="old-rules")

    fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)

    source.fetch_metadata.assert_not_called()
    assert store.object(OBJECT_ID).source_inventory_signature == "fake-selection-v1"


def test_transient_source_failure_is_retried(store, source, fetcher, monkeypatch):
    monkeypatch.setattr("searchlight_harvest.attempts.time.sleep", Mock())
    source.fetch_metadata.side_effect = [
        TransientStageError("HTTP 503"),
        MetadataResponse(RECORD, Validators()),
    ]

    fetcher.fetch(store.start_run("manifest.csv"), OBJECT_ID)

    assert source.fetch_metadata.call_count == 2
    assert store.stage(OBJECT_ID, "source").attempt_count == 2
