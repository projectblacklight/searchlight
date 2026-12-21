import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

import searchlight_harvest
from searchlight_harvest.core import StageError
from searchlight_harvest.pipeline import Pipeline
from searchlight_harvest.services import create_services
from searchlight_harvest.source import (
    Access,
    Derivative,
    Selection,
    Strategy,
    load_source,
    source_fingerprint,
)
from searchlight_harvest.sources import DEFAULT_SOURCE
from searchlight_harvest.sources.stanford import StanfordSource
from searchlight_harvest.state import StateStore
from tests.fake_source import FAKE_SOURCE, RECORDS, FakeSource
from tests.support import descriptor, make_settings

HARVESTER = Path(__file__).resolve().parents[1]
PACKAGE = Path(searchlight_harvest.__file__).parent


def test_load_source_constructs_the_named_class():
    assert isinstance(load_source(FAKE_SOURCE), FakeSource)


def test_default_source_is_stanford():
    source = load_source(DEFAULT_SOURCE)
    assert isinstance(source, StanfordSource)
    source.close()


def test_descriptors_round_trip_through_their_stored_form():
    selection = Selection(
        Strategy.IMAGE_DESCRIPTION,
        (
            descriptor(
                "image.jp2",
                access=Access.RESTRICTED,
                checksums={"md5": "abc"},
                page=2,
                derivative=Derivative("image.jpg", "full"),
            ),
        ),
    )

    stored = json.loads(json.dumps(selection.to_dict()))

    assert Selection.from_dict(stored) == selection


def test_local_name_is_the_derivative_name_and_must_be_safe():
    assert descriptor("a.jp2", derivative=Derivative("a.jpg", "full")).local_name == (
        "a.jpg"
    )
    with pytest.raises(StageError, match="Unsafe filename"):
        _ = descriptor("../a.pdf").local_name


def test_source_fingerprint_covers_the_record_and_the_selection():
    selection = Selection(Strategy.PDF, (descriptor("a.pdf"),))
    other = Selection(Strategy.PDF, (descriptor("b.pdf"),))
    fingerprint = source_fingerprint({"title": "A"}, selection)

    assert fingerprint == source_fingerprint({"title": "A"}, selection)
    assert fingerprint != source_fingerprint({"title": "B"}, selection)
    assert fingerprint != source_fingerprint({"title": "A"}, other)


def test_only_the_stanford_module_names_stanford_concepts():
    forbidden = re.compile(r"druid|cocina|purl|stacks|stanford", re.IGNORECASE)
    offenders = [
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob("*.py")
        if path.parent.name != "sources" and forbidden.search(path.read_text())
    ]
    assert offenders == []


def embedding_response(request_json):
    response = Mock(status_code=200)
    response.json.return_value = {
        "data": [
            {"index": index, "embedding": [0.5] * 768}
            for index in range(len(request_json["input"]))
        ]
    }
    return response


def test_pipeline_builds_documents_from_the_fake_source(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    settings = make_settings(tmp_path)
    store.reconcile_manifest({"obj-1", "obj-2"})
    factory = Mock()
    factory.create.side_effect = lambda settings, store: create_services(
        FakeSource(), settings, store
    )

    with patch(
        "searchlight_harvest.embed.requests.post",
        side_effect=lambda url, **kwargs: embedding_response(kwargs["json"]),
    ) as post:
        for object_id in ("obj-1", "obj-2"):
            Pipeline(settings, store, service_factory=factory).run_object(
                store.start_run("manifest.csv"), object_id
            )

    assert post.call_args.args[0] == "https://llm.example/v1/embeddings"
    documents = {
        object_id: json.loads(
            (
                store.resolve_path(store.object(object_id).current_artifact_dir)
                / "solr.json"
            ).read_text()
        )
        for object_id in ("obj-1", "obj-2")
    }
    interview = documents["obj-1"]
    assert interview["title_display_tesi"] == ["Harbor oral history"]
    caption = interview["_childDocuments_"][1]
    assert caption["filename_ss"] == "interview.mp4"
    assert caption["caption_file_ss"] == "interview.vtt"
    assert (caption["start_seconds_i"], caption["end_seconds_i"]) == (1, 10)
    assert caption["public_bsi"] is True
    assert caption["chunk_text_tesi"].startswith("Ada: Welcome")

    log = documents["obj-2"]["_childDocuments_"]
    # Public pages 1 and 2 are chunked together; restricted page 3 is apart.
    assert [(child["filename_ss"], child.get("pages_ism")) for child in log] == [
        ("_metadata_", None),
        ("page-1.xml", [1, 2]),
        ("page-3.xml", [3]),
    ]
    assert [child["public_bsi"] for child in log] == [True, True, False]
    store.close()


def test_pipeline_rebuilds_only_what_a_changed_record_affects(tmp_path):
    records = json.loads(json.dumps(RECORDS))
    store = StateStore(tmp_path / "state.sqlite3")
    settings = make_settings(tmp_path)
    store.reconcile_manifest({"obj-1"})
    factory = Mock()
    factory.create.side_effect = lambda settings, store: create_services(
        FakeSource(records), settings, store
    )
    pipeline = Pipeline(settings, store, service_factory=factory)
    with patch(
        "searchlight_harvest.embed.requests.post",
        side_effect=lambda url, **kwargs: embedding_response(kwargs["json"]),
    ) as post:
        pipeline.run_object(store.start_run("manifest.csv"), "obj-1")
        first_calls = post.call_count
        # A recent cached record is not fetched again, so mark it stale.
        store.db.execute("UPDATE objects SET source_checked_at=NULL")
        store.db.commit()
        records["obj-1"]["subjects"] = ["Lighthouses"]
        pipeline.run_object(store.start_run("manifest.csv"), "obj-1")

    versions = list((tmp_path / "versions" / "obj-1").iterdir())
    assert len(versions) == 2
    # The caption file is linked from the first version, not downloaded again.
    inodes = {
        (version / "files" / "interview.vtt").stat().st_ino for version in versions
    }
    assert len(inodes) == 1
    events = [
        json.loads(line)["event"]
        for log in (tmp_path / "logs").glob("*/obj-1/extract.jsonl")
        for line in log.read_text().splitlines()
    ]
    assert "reusing_previous_extraction" in events
    # Only the metadata chunk's text changed; caption vectors were reused.
    assert post.call_count == first_calls + 1
    assert len(post.call_args.kwargs["json"]["input"]) == 1
    store.close()


class EmbeddingServer(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps(
            {
                "data": [
                    {"index": index, "embedding": [0.25] * request["dimensions"]}
                    for index in range(len(request["input"]))
                ]
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_cli_runs_the_whole_pipeline_without_the_stanford_source(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), EmbeddingServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("id\nobj-1\nobj-2\n")
    script = (
        "import sys\n"
        "from searchlight_harvest.cli import main\n"
        "try:\n"
        "    main(sys.argv[1:])\n"
        "finally:\n"
        "    assert 'searchlight_harvest.sources.stanford' not in sys.modules\n"
    )
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                "--state-dir",
                str(tmp_path / "state"),
                "--source",
                FAKE_SOURCE,
                "run",
                "--manifest",
                str(manifest),
                "--workers",
                "2",
                "--no-progress",
            ],
            cwd=HARVESTER,
            env={
                **os.environ,
                "SEARCHLIGHT_LLM_API_BASE": f"http://127.0.0.1:{server.server_port}",
                "SEARCHLIGHT_LLM_API_KEY": "secret",
            },
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        server.shutdown()

    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout[result.stdout.index("{") :])
    assert (summary["succeeded"], summary["failed"]) == (2, 0)
    assert len(list((tmp_path / "state" / "versions").glob("*/*/solr.json"))) == 2
