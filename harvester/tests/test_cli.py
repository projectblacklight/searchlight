import concurrent.futures
import json
import multiprocessing
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest

from searchlight_harvest.cli import (
    RESOURCE_TRACKER_WARNING_FILTER,
    _configure_child_warning_filters,
    _interrupt_on_sigterm,
    _settings,
    main,
    parser,
)
from searchlight_harvest.core import (
    StageError,
    exit_with_parent,
    interruptible_process_pool,
    interruptible_thread_pool,
    worker_threads,
)
from searchlight_harvest.source import load_source
from searchlight_harvest.sources import DEFAULT_SOURCE
from searchlight_harvest.state import StateStore
from tests.fake_source import FAKE_SOURCE


@pytest.fixture
def manifest(tmp_path):
    path = tmp_path / "manifest.csv"
    path.write_text("id\nobj-1\n")
    return path


def run_args(tmp_path, manifest, *extra):
    return [
        "--state-dir",
        str(tmp_path / "state"),
        "--source",
        FAKE_SOURCE,
        "run",
        "--manifest",
        str(manifest),
        "--no-progress",
        *extra,
    ]


def test_resource_tracker_filter_is_targeted_preserved_and_idempotent():
    existing = "default::DeprecationWarning"
    with patch.dict(os.environ, {"PYTHONWARNINGS": existing}):
        _configure_child_warning_filters()
        _configure_child_warning_filters()
        filters = os.environ["PYTHONWARNINGS"].split(",")
    assert existing in filters
    assert filters.count(RESOURCE_TRACKER_WARNING_FILTER) == 1


def test_thread_pool_does_not_wait_after_keyboard_interrupt():
    executor = Mock(spec=ThreadPoolExecutor)
    with (
        patch(
            "searchlight_harvest.core.concurrent.futures.ThreadPoolExecutor",
            return_value=executor,
        ),
        pytest.raises(KeyboardInterrupt),
        interruptible_thread_pool(4),
    ):
        raise KeyboardInterrupt
    executor.shutdown.assert_called_once_with(wait=False, cancel_futures=True)


def test_process_pool_terminates_busy_workers_after_keyboard_interrupt():
    with pytest.raises(KeyboardInterrupt), interruptible_process_pool(1) as executor:
        future = executor.submit(time.sleep, 60)
        deadline = time.monotonic() + 30
        while not future.running() and time.monotonic() < deadline:
            time.sleep(0.05)
        processes = list(executor._processes.values())
        raise KeyboardInterrupt
    for process in processes:
        process.join(timeout=10)
        assert not process.is_alive()


def test_process_pool_failure_terminates_running_workers():
    with pytest.raises(RuntimeError), interruptible_process_pool(1) as executor:
        executor.submit(time.sleep, 60)
        processes = list(executor._processes.values())
        raise RuntimeError("run failed")
    for process in processes:
        process.join(timeout=10)
        assert not process.is_alive()


def test_pool_worker_exits_once_its_parent_is_gone():
    # A parent PID that is not the worker's parent stands in for a coordinator
    # that was killed without cleaning up its pool.
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=1,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=exit_with_parent,
        initargs=(-1, 0.05),
    ) as executor:
        future = executor.submit(time.sleep, 60)
        with pytest.raises(concurrent.futures.process.BrokenProcessPool):
            future.result(timeout=30)


def test_sigterm_interrupts_like_ctrl_c():
    previous = signal.signal(signal.SIGTERM, _interrupt_on_sigterm)
    try:
        with pytest.raises(KeyboardInterrupt):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_worker_threads_split_cores_among_processes():
    with patch("searchlight_harvest.core.os.cpu_count", return_value=12):
        assert worker_threads(10) == 1
        assert worker_threads(4) == 3
        assert worker_threads(1) == 12
    with patch("searchlight_harvest.core.os.cpu_count", return_value=None):
        assert worker_threads(4) == 1


def test_limit_worker_threads_caps_onnx_sessions():
    # Run in a fresh interpreter: the limit patches onnxruntime globally.
    script = (
        "import os, onnxruntime\n"
        "from searchlight_harvest.core import limit_worker_threads\n"
        "limit_worker_threads(2)\n"
        "limit_worker_threads(2)\n"
        "session = onnxruntime.InferenceSession\n"
        "print(session._searchlight_harvest_threads, os.environ['OMP_NUM_THREADS'],\n"
        "      session.__mro__[1].__name__)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "2 2 InferenceSession"


def test_cli_exits_immediately_with_status_130(tmp_path, manifest, capsys):
    with (
        patch("searchlight_harvest.cli.Pipeline.run", side_effect=KeyboardInterrupt),
        patch("searchlight_harvest.cli.os._exit", side_effect=SystemExit(130)) as exit_,
        pytest.raises(SystemExit) as raised,
    ):
        main(run_args(tmp_path, manifest))
    assert raised.value.code == 130
    exit_.assert_called_once_with(130)


def test_parser_handler_can_run_plan_without_main(tmp_path, manifest, capsys):
    state_dir = tmp_path / "state"
    args = parser().parse_args(
        [
            "--state-dir",
            str(state_dir),
            "--source",
            FAKE_SOURCE,
            "--suppressed",
            str(tmp_path / "suppressed.csv"),
            "plan",
            "--manifest",
            str(manifest),
        ]
    )
    store = StateStore(state_dir / "state.sqlite3")

    args.handler(args, store, load_source(args.source))

    assert args.handler.__name__ == "_command_plan"
    assert json.loads(capsys.readouterr().out)["manifest_objects"] == 1
    store.close()


def test_source_defaults_to_the_environment_then_the_built_in_default():
    with patch.dict(os.environ, {"SEARCHLIGHT_HARVEST_SOURCE": FAKE_SOURCE}):
        assert parser().parse_args(["status"]).source == FAKE_SOURCE
    with patch.dict(os.environ, clear=True):
        assert parser().parse_args(["status"]).source == DEFAULT_SOURCE


def test_build_can_retain_failed_downloads(tmp_path):
    args = parser().parse_args(
        ["run", "--manifest", "manifest.csv", "--keep-failed-downloads"]
    )
    args.state_dir = tmp_path / "state"

    assert _settings(args).keep_failed_downloads


def test_publish_insecure_disables_tls_verification(tmp_path):
    args = parser().parse_args(
        [
            "publish",
            "--manifest",
            "manifest.csv",
            "--target",
            "https://localhost:8983/solr/searchlight",
            "--insecure",
        ]
    )
    args.state_dir = tmp_path / "state"

    settings = _settings(args)

    assert not settings.verify_tls
    assert settings.solr_url == "https://localhost:8983/solr/searchlight"


def test_publish_target_defaults_to_solr_url():
    with patch.dict(os.environ, {"SOLR_URL": "http://solr.example/solr/core"}):
        args = parser().parse_args(["publish", "--manifest", "m.csv"])
    assert args.target == "http://solr.example/solr/core"


def test_stage_error_is_printed_without_an_exception_chain(tmp_path, manifest, capsys):
    message = "Another searchlight-harvest run or publish is already active"
    with (
        patch("searchlight_harvest.cli.Pipeline.run", side_effect=StageError(message)),
        pytest.raises(SystemExit) as raised,
    ):
        main(run_args(tmp_path, manifest))

    assert raised.value.code == 1
    assert capsys.readouterr().err == f"Error: {message}\n"
