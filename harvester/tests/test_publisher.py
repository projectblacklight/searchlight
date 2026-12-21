import json
from unittest.mock import Mock, patch

from searchlight_harvest.publisher import (
    COMMIT_WITHIN_MS,
    BatchPublishError,
    CorpusPublisher,
    PublicationItem,
    SolrPublisher,
)
from searchlight_harvest.source import Validators
from searchlight_harvest.state import StateStore
from tests.support import make_settings

OBJECT_IDS = ("obj-1", "obj-2")


def ready_store(state_dir, object_ids=OBJECT_IDS):
    """A store whose objects each have a built Solr document."""
    store = StateStore(state_dir / "state.sqlite3")
    store.reconcile_manifest(set(object_ids))
    for object_id in object_ids:
        store.set_source(
            object_id,
            f"source-{object_id}",
            (),
            validators=Validators(),
            checked_at=None,
            cache_sha256="sha",
            inventory_signature="fake",
        )
        version_dir = state_dir / "versions" / object_id / f"source-{object_id}"
        version_dir.mkdir(parents=True)
        document = version_dir / "solr.json"
        document.write_text(json.dumps({"id": object_id, "child_count_i": 0}))
        store.adopt_stage(object_id, "document", "in", "output", "sig", document)
    return store


def test_publish_batches_documents_without_a_hard_commit(tmp_path):
    items = []
    for object_id in OBJECT_IDS:
        version_dir = tmp_path / object_id
        version_dir.mkdir()
        (version_dir / "solr.json").write_text(
            json.dumps(
                {
                    "id": object_id,
                    "child_count_i": 1,
                    "_childDocuments_": [{"id": f"{object_id}-child"}],
                }
            )
        )
        items.append(
            PublicationItem(object_id, f"source-{object_id}", "document", version_dir)
        )
    http = Mock()
    publisher = SolrPublisher(make_settings(tmp_path, verify_tls=False), http)
    update = Mock(status_code=200)
    update.json.return_value = {"responseHeader": {"status": 0}}
    http.post.return_value = update

    receipts = publisher.publish_batch(items)

    assert http.verify is False
    request = http.post.call_args.kwargs
    payload = request["data"].decode()
    assert payload.count('"delete":') == 2
    assert payload.count('"add":') == 2
    assert '"commit":' not in payload
    assert request["params"]["commitWithin"] == COMMIT_WITHIN_MS
    assert set(receipts) == set(OBJECT_IDS)
    assert all(receipt.exists() for receipt in receipts.values())


def test_publication_is_tracked_independently_per_target(tmp_path):
    store = ready_store(tmp_path, ("obj-1",))
    manifest = tmp_path / "manifest.csv"
    receipt = tmp_path / "receipt.json"
    receipt.write_text("{}")

    def publish_items(items):
        return {item.object_id: receipt for item in items}

    def publish(target):
        settings = make_settings(tmp_path, solr_url=target)
        return CorpusPublisher(settings, store).publish(
            manifest, {"obj-1"}, publish_items, show_progress=False
        )

    first = publish("https://staging.example/solr/core")
    second = publish("https://staging.example/solr/core")
    document = store.stage("obj-1", "document")
    store.adopt_stage(
        "obj-1",
        "document",
        "in",
        "changed-output",
        "sig",
        store.resolve_path(document.artifact_path),
    )
    changed = publish("https://staging.example/solr/core")
    production = publish("https://production.example/solr/core")

    assert first["published"] == 1
    assert second["skipped"] == 1
    assert changed["published"] == 1
    assert production["published"] == 1
    store.close()


def test_objects_without_a_built_document_are_not_ready(tmp_path):
    store = ready_store(tmp_path, ("obj-1",))
    store.reconcile_manifest({"obj-1", "obj-2"})

    summary = CorpusPublisher(make_settings(tmp_path), store).publish(
        tmp_path / "manifest.csv",
        {"obj-1", "obj-2"},
        lambda items: {item.object_id: item.document_path for item in items},
        show_progress=False,
    )

    assert (summary["published"], summary["not_ready"]) == (1, 1)
    store.close()


def test_document_error_splits_the_batch_and_keeps_per_object_state(tmp_path):
    store = ready_store(tmp_path)
    batch_sizes = []

    def publish_items(items):
        batch_sizes.append(len(items))
        if len(items) > 1:
            raise BatchPublishError("bad document", splittable=True)
        receipt = items[0].version_dir / "receipt.json"
        receipt.write_text("{}")
        return {items[0].object_id: receipt}

    summary = CorpusPublisher(make_settings(tmp_path), store).publish(
        tmp_path / "manifest.csv", set(OBJECT_IDS), publish_items, show_progress=False
    )

    assert batch_sizes == [2, 1, 1]
    assert (summary["published"], summary["failed"]) == (2, 0)
    for object_id in OBJECT_IDS:
        publication = store.db.execute(
            "SELECT status,attempt_count FROM publications WHERE object_id=?",
            (object_id,),
        ).fetchone()
        assert tuple(publication) == ("succeeded", 2)
    store.close()


def test_delete_removes_each_whole_nested_block(tmp_path):
    http = Mock()
    http.post.return_value = Mock(
        status_code=200, json=Mock(return_value={"responseHeader": {"status": 0}})
    )

    with patch.object(SolrPublisher, "_check_response"):
        SolrPublisher(
            make_settings(tmp_path, solr_url="https://solr.example/core/"), http
        ).delete_objects(["obj-1"])

    assert http.post.call_args.args[0] == "https://solr.example/core/update"
    assert http.post.call_args.kwargs["data"].decode() == (
        '{"delete":{"query":"_root_:\\"obj-1\\""}}'
    )
