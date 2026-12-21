import fcntl
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from searchlight_harvest.cli import main
from searchlight_harvest.manifests import merge_manifests, parse_manifest
from searchlight_harvest.publisher import COMMIT_WITHIN_MS, CorpusPublisher
from searchlight_harvest.source import Validators
from searchlight_harvest.state import StateStore
from searchlight_harvest.suppressed import read_suppressed
from tests.fake_source import FAKE_SOURCE, FakeSource

OBJECT_ID = "obj-1"
SOURCE = FakeSource()


class ManifestTest(unittest.TestCase):
    def test_reads_the_id_the_source_recognizes_in_each_row(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            path.write_text(f"title,identifier\nExample, {OBJECT_ID} \n")
            self.assertEqual({OBJECT_ID}, parse_manifest(path, SOURCE))

    def test_rejects_manifest_without_object_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            path.write_text("identifier\nnot-an-id\n")
            with self.assertRaises(ValueError):
                parse_manifest(path, SOURCE)

    def test_merges_sorts_and_deduplicates_manifests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.csv"
            second = root / "second.csv"
            output = root / "manifest.csv"
            first.write_text(f"Id\n{OBJECT_ID}\nobj-2\n")
            second.write_text(f"identifier\n{OBJECT_ID}\nobj-3\n")
            summary = merge_manifests([first, second], output, SOURCE)
            self.assertEqual(3, summary["unique_records"])
            self.assertEqual(1, summary["duplicates_removed"])
            self.assertEqual(
                ["id", OBJECT_ID, "obj-2", "obj-3"],
                output.read_text().splitlines(),
            )

    def test_merge_refuses_to_overwrite_an_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.csv"
            second = root / "second.csv"
            first.write_text(f"Id\n{OBJECT_ID}\n")
            second.write_text("Id\nobj-2\n")
            with self.assertRaises(ValueError):
                merge_manifests([first, second], first, SOURCE)


class SuppressedTest(unittest.TestCase):
    OTHER = "obj-2"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state_dir = self.root / "state"
        self.manifest = self.root / "manifest.csv"
        self.manifest.write_text(f"identifier\n{OBJECT_ID}\n{self.OTHER}\n")
        self.suppressed = self.root / "suppressed.csv"
        store = StateStore(self.state_dir / "state.sqlite3")
        store.reconcile_manifest({OBJECT_ID, self.OTHER})
        for object_id in (OBJECT_ID, self.OTHER):
            store.set_source(
                object_id,
                "source",
                (),
                validators=Validators(),
                checked_at=None,
                cache_sha256="sha",
                inventory_signature="fake",
            )
            store.adopt_stage(
                object_id,
                "document",
                "in",
                "out",
                "signature",
                self.state_dir / "versions" / object_id / "source" / "solr.json",
            )
            run_id = store.start_run(str(self.manifest))
            store.begin_attempt(run_id, object_id, "source", "in", "sig", "log")
            store.begin_publication(
                object_id, "https://solr.example/core", "source", "out"
            )
            for path in (
                self.state_dir / "sources" / object_id / "record.json",
                self.state_dir / "versions" / object_id / "source" / "solr.json",
                self.state_dir / "logs" / "1" / object_id / "source.jsonl",
                self.state_dir / "logs" / "publish" / "abc" / f"{object_id}.jsonl",
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}")
        store.close()

    def tearDown(self):
        self.temp.cleanup()

    def _suppress(self, *arguments):
        http = Mock()
        http.post.return_value = Mock(
            status_code=200, json=Mock(return_value={"responseHeader": {"status": 0}})
        )
        session = Mock()
        session.__enter__ = Mock(return_value=http)
        session.__exit__ = Mock(return_value=False)
        stdout = io.StringIO()
        with (
            patch("searchlight_harvest.cli.requests.Session", return_value=session),
            redirect_stdout(stdout),
        ):
            main(
                [
                    "--state-dir",
                    str(self.state_dir),
                    "--source",
                    FAKE_SOURCE,
                    "--suppressed",
                    str(self.suppressed),
                    "suppress",
                    "--manifest",
                    str(self.manifest),
                    *arguments,
                ]
            )
        return json.loads(stdout.getvalue()), http

    def test_suppress_records_object_and_purges_manifest_state_and_solr(self):
        summary, http = self._suppress(
            "--object-id",
            f" {OBJECT_ID} ",
            "--target",
            "https://solr.example/core/",
        )

        self.assertEqual([OBJECT_ID], summary["added"])
        self.assertEqual(1, summary["manifest_rows_removed"])
        self.assertEqual([OBJECT_ID], summary["local_state_purged"])
        self.assertEqual(["https://solr.example/core"], summary["solr_targets"])
        self.assertEqual(
            ["id,suppressed_on", f"{OBJECT_ID},{datetime.now().date().isoformat()}"],
            self.suppressed.read_text().splitlines(),
        )
        self.assertEqual(
            ["identifier", self.OTHER], self.manifest.read_text().splitlines()
        )
        self.assertEqual([], list(self.state_dir.rglob(f"*{OBJECT_ID}*")))
        db = sqlite3.connect(self.state_dir / "state.sqlite3")
        for table in (
            "objects",
            "source_files",
            "stage_state",
            "attempts",
            "publications",
        ):
            self.assertEqual(
                0,
                db.execute(
                    f"SELECT count(*) FROM {table} WHERE object_id=?", (OBJECT_ID,)
                ).fetchone()[0],
                table,
            )
        self.assertEqual(
            1,
            db.execute(
                "SELECT count(*) FROM objects WHERE object_id=?", (self.OTHER,)
            ).fetchone()[0],
        )
        self.assertEqual(
            1,
            db.execute(
                "SELECT count(*) FROM attempts WHERE object_id=?", (self.OTHER,)
            ).fetchone()[0],
        )
        db.close()
        self.assertTrue((self.state_dir / "versions" / self.OTHER).exists())
        request = http.post.call_args
        self.assertEqual("https://solr.example/core/update", request.args[0])
        self.assertEqual(
            f'{{"delete":{{"query":"_root_:\\"{OBJECT_ID}\\""}}}}',
            request.kwargs["data"].decode(),
        )
        self.assertEqual(COMMIT_WITHIN_MS, request.kwargs["params"]["commitWithin"])

    def test_suppress_without_object_id_reapplies_list_and_keeps_original_date(self):
        self.suppressed.write_text(f"id,suppressed_on\n{OBJECT_ID},2026-01-01\n")

        summary, http = self._suppress("--target", "https://other.example/core")
        again, _ = self._suppress()

        self.assertEqual([], summary["added"])
        self.assertEqual([OBJECT_ID], summary["local_state_purged"])
        self.assertEqual(1, http.post.call_count)
        self.assertEqual(0, again["manifest_rows_removed"])
        self.assertEqual([], again["local_state_purged"])
        self.assertEqual(
            f"id,suppressed_on\n{OBJECT_ID},2026-01-01\n", self.suppressed.read_text()
        )

    def test_suppress_changes_nothing_while_a_run_holds_the_lock(self):
        with (self.state_dir / "run.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            stderr = io.StringIO()
            with redirect_stderr(stderr), self.assertRaises(SystemExit):
                self._suppress("--object-id", OBJECT_ID)

        self.assertIn("already active", stderr.getvalue())
        self.assertFalse(self.suppressed.exists())
        self.assertIn(OBJECT_ID, self.manifest.read_text())

    def test_suppress_rejects_an_invalid_id(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            main(
                [
                    "--state-dir",
                    str(self.state_dir),
                    "--source",
                    FAKE_SOURCE,
                    "--suppressed",
                    str(self.suppressed),
                    "suppress",
                    "--object-id",
                    "not-an-id",
                ]
            )
        self.assertIn("Invalid object id", stderr.getvalue())
        self.assertFalse(self.suppressed.exists())

    def _forget(self, *arguments):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            main(
                [
                    "--state-dir",
                    str(self.state_dir),
                    "--source",
                    FAKE_SOURCE,
                    "--suppressed",
                    str(self.suppressed),
                    "forget",
                    "--manifest",
                    str(self.manifest),
                    *arguments,
                ]
            )
        return json.loads(stdout.getvalue())

    def test_forget_purges_manifest_and_state_without_suppressing(self):
        object_ids = self.root / "not-ready.csv"
        object_ids.write_text(f"object_id\n{OBJECT_ID}\n")

        summary = self._forget("--from-file", str(object_ids))

        self.assertEqual(1, summary["manifest_rows_removed"])
        self.assertEqual([OBJECT_ID], summary["local_state_purged"])
        self.assertEqual([], summary["solr_targets"])
        self.assertFalse(self.suppressed.exists())
        self.assertEqual(
            ["identifier", self.OTHER], self.manifest.read_text().splitlines()
        )
        self.assertEqual([], list(self.state_dir.rglob(f"*{OBJECT_ID}*")))
        store = StateStore(self.state_dir / "state.sqlite3")
        self.assertIsNone(store.object(OBJECT_ID))
        self.assertIsNotNone(store.object(self.OTHER))
        store.close()
        self.assertEqual(
            [], self._forget("--object-id", OBJECT_ID)["local_state_purged"]
        )

    def test_forget_requires_ids(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            self._forget()
        self.assertIn("--object-id or --from-file", stderr.getvalue())

    def test_failed_object_ids_ignores_objects_absent_from_manifest(self):
        store = StateStore(self.state_dir / "state.sqlite3")
        for object_id in (OBJECT_ID, self.OTHER):
            store.db.execute(
                "UPDATE stage_state SET status='failed' WHERE object_id=?", (object_id,)
            )
        store.db.commit()
        store.reconcile_manifest({self.OTHER})
        self.assertEqual({self.OTHER}, store.failed_object_ids())
        store.close()

    def test_missing_list_means_nothing_is_suppressed(self):
        self.assertEqual(set(), read_suppressed(self.suppressed, SOURCE))

    def test_merge_excludes_suppressed_objects(self):
        second = self.root / "second.csv"
        second.write_text(f"identifier\n{OBJECT_ID}\nobj-3\n")
        output = self.root / "merged.csv"

        summary = merge_manifests([self.manifest, second], output, SOURCE, {OBJECT_ID})

        self.assertEqual(["id", self.OTHER, "obj-3"], output.read_text().splitlines())
        self.assertEqual(1, summary["suppressed_excluded"])
        self.assertEqual(1, summary["duplicates_removed"])

    def test_publish_deletes_suppressed_objects_from_its_target(self):
        self.suppressed.write_text(f"id,suppressed_on\n{OBJECT_ID},2026-01-01\n")
        http = Mock()
        http.post.return_value = Mock(
            status_code=200, json=Mock(return_value={"responseHeader": {"status": 0}})
        )
        session = Mock()
        session.__enter__ = Mock(return_value=http)
        session.__exit__ = Mock(return_value=False)
        stdout = io.StringIO()
        with (
            patch("searchlight_harvest.cli.requests.Session", return_value=session),
            patch.object(
                CorpusPublisher, "publish", return_value={"failed": 0, "not_ready": 0}
            ),
            redirect_stdout(stdout),
        ):
            main(
                [
                    "--state-dir",
                    str(self.state_dir),
                    "--source",
                    FAKE_SOURCE,
                    "--suppressed",
                    str(self.suppressed),
                    "publish",
                    "--manifest",
                    str(self.manifest),
                    "--target",
                    "https://solr.example/core",
                    "--no-progress",
                ]
            )

        self.assertEqual(1, json.loads(stdout.getvalue())["suppressed_deleted"])
        self.assertIn(
            f'_root_:\\"{OBJECT_ID}\\"', http.post.call_args.kwargs["data"].decode()
        )
