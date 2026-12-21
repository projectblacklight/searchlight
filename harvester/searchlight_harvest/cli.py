from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sys
import warnings
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from urllib3.exceptions import InsecureRequestWarning

from .core import Settings, StageError, exclusive_state
from .llm import LlmSettings
from .manifests import (
    merge_manifests,
    parse_manifest,
    read_object_ids,
    remove_from_manifest,
)
from .pipeline import Pipeline
from .publisher import CorpusPublisher, SolrPublisher
from .source import Source, load_source
from .sources import DEFAULT_SOURCE
from .stages import STAGES
from .state import StateStore
from .suppressed import (
    normalize_object_id,
    purge_local_state,
    read_suppressed,
    record_suppressed,
)

RESOURCE_TRACKER_WARNING_FILTER = (
    "ignore:resource_tracker:UserWarning:multiprocessing.resource_tracker"
)


def _configure_child_warning_filters() -> None:
    """Hide the harmless semaphore cleanup warning after an immediate exit."""
    existing = os.environ.get("PYTHONWARNINGS", "")
    filters = [item for item in existing.split(",") if item]
    if RESOURCE_TRACKER_WARNING_FILTER not in filters:
        filters.append(RESOURCE_TRACKER_WARNING_FILTER)
        os.environ["PYTHONWARNINGS"] = ",".join(filters)


def _add_build_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--workers", type=int, default=4)
    command.add_argument(
        "--keep-failed-downloads",
        action="store_true",
        help="retain downloads that fail integrity checks as .invalid files",
    )
    command.add_argument(
        "--no-progress", action="store_true", help="disable progress bars"
    )


def _add_insecure_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--insecure",
        action="store_true",
        help="disable TLS certificate verification (only for a trusted local tunnel)",
    )


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        prog="searchlight-harvest",
        description="Resumable repository-to-Solr pipeline for Searchlight",
    )
    result.add_argument("--state-dir", type=Path, default=Path(".searchlight-harvest"))
    result.add_argument(
        "--source",
        default=os.environ.get("SEARCHLIGHT_HARVEST_SOURCE", DEFAULT_SOURCE),
        help="source implementation as module.path:ClassName "
        "(default: $SEARCHLIGHT_HARVEST_SOURCE or %(default)s)",
    )
    result.add_argument(
        "--suppressed",
        type=Path,
        default=Path("suppressed.csv"),
        help="CSV of suppressed object ids that are never built and are "
        "deleted from Solr",
    )
    commands = result.add_subparsers(dest="command", required=True)

    merge = commands.add_parser(
        "merge-manifests", help="merge and deduplicate object id manifests"
    )
    merge.set_defaults(handler=_command_merge_manifests)
    merge.add_argument("inputs", type=Path, nargs="+")
    merge.add_argument("--output", type=Path, default=Path("manifest.csv"))

    publish = commands.add_parser(
        "publish", help="publish all ready Solr JSON documents to one target"
    )
    publish.set_defaults(handler=_command_publish)
    publish.add_argument("--manifest", type=Path, required=True)
    solr_url = os.environ.get("SOLR_URL")
    publish.add_argument(
        "--target",
        default=solr_url,
        required=solr_url is None,
        help="full Solr collection URL (default: $SOLR_URL)",
    )
    publish.add_argument("--workers", type=int, default=4)
    publish.add_argument(
        "--batch-size", type=int, default=25, help="maximum objects per Solr update"
    )
    publish.add_argument(
        "--max-batch-mb",
        type=float,
        default=25,
        help="maximum uncompressed Solr JSON per update",
    )
    publish.add_argument(
        "--force",
        action="store_true",
        help="republish documents already current on this target",
    )
    publish.add_argument(
        "--no-progress",
        action="store_true",
        help="disable the publication progress bar",
    )
    _add_insecure_option(publish)

    run = commands.add_parser("run", help="build Solr documents for a manifest")
    run.set_defaults(handler=_command_run)
    run.add_argument("--manifest", type=Path, required=True)
    run.add_argument("--object-id", action="append", default=[])
    _add_build_options(run)

    plan = commands.add_parser("plan", help="preview manifest changes and failures")
    plan.set_defaults(handler=_command_plan)
    plan.add_argument("--manifest", type=Path, required=True)

    status = commands.add_parser("status", help="show stage state")
    status.set_defaults(handler=_command_status)
    status.add_argument("--failed", action="store_true")
    status.add_argument("--object-id")
    status.add_argument("--stage", choices=STAGES)

    retry = commands.add_parser("retry", help="rebuild failed objects")
    retry.set_defaults(handler=_command_retry)
    retry.add_argument("--failed", action="store_true")
    retry.add_argument("--object-id", action="append", default=[])
    retry.add_argument("--manifest", type=Path)
    _add_build_options(retry)

    rebuild = commands.add_parser("rebuild", help="rebuild one object from a stage")
    rebuild.set_defaults(handler=_command_rebuild)
    rebuild.add_argument("--object-id", required=True)
    rebuild.add_argument("--from", dest="from_stage", choices=STAGES, default="source")
    rebuild.add_argument("--manifest", type=Path)
    _add_build_options(rebuild)

    suppress = commands.add_parser(
        "suppress",
        help="record objects as suppressed, purge local state, and delete them "
        "from Solr",
    )
    suppress.set_defaults(handler=_command_suppress)
    suppress.add_argument(
        "--object-id",
        action="append",
        default=[],
        help="object id to add to the suppressed list; repeatable",
    )
    suppress.add_argument("--manifest", type=Path, default=Path("manifest.csv"))
    suppress.add_argument(
        "--target",
        dest="targets",
        metavar="URL",
        action="append",
        default=[],
        help="Solr collection URL to delete every suppressed object from; repeatable",
    )
    _add_insecure_option(suppress)

    forget = commands.add_parser(
        "forget",
        help="remove objects from the manifest and purge their local state, "
        "without suppressing them",
    )
    forget.set_defaults(handler=_command_forget)
    forget.add_argument(
        "--object-id",
        action="append",
        default=[],
        help="object id to forget; repeatable",
    )
    forget.add_argument(
        "--from-file",
        type=Path,
        help="CSV or text file whose rows each name an object id to forget",
    )
    forget.add_argument("--manifest", type=Path, default=Path("manifest.csv"))
    forget.add_argument(
        "--target",
        dest="targets",
        metavar="URL",
        action="append",
        default=[],
        help="Solr collection URL to delete the forgotten objects from; repeatable",
    )
    _add_insecure_option(forget)

    prune = commands.add_parser("prune", help="remove old non-current versions")
    prune.set_defaults(handler=_command_prune)
    prune.add_argument(
        "--failed-before",
        required=True,
        help="ISO date; removes old non-current version directories",
    )
    return result


def _manifest(args, store: StateStore) -> Path:
    value = args.manifest or store.latest_manifest()
    if not value:
        raise SystemExit(
            "No manifest supplied and no previous run manifest is recorded"
        )
    path = Path(value)
    if not path.exists():
        raise SystemExit(f"Manifest does not exist: {path}")
    return path


def _settings(args) -> Settings:
    return Settings(
        state_dir=args.state_dir,
        source=args.source,
        llm=LlmSettings.from_env(os.environ),
        solr_url=getattr(args, "target", None) or Settings.solr_url,
        verify_tls=not getattr(args, "insecure", False),
        workers=max(1, getattr(args, "workers", 4)),
        keep_failed_downloads=getattr(args, "keep_failed_downloads", False),
        publish_batch_size=max(1, getattr(args, "batch_size", 25)),
        publish_max_batch_bytes=max(
            1, int(getattr(args, "max_batch_mb", 25) * 1024 * 1024)
        ),
    )


def _manifest_objects(args, source: Source, manifest: Path) -> set[str]:
    """The manifest's object ids, less suppressed ones."""
    return parse_manifest(manifest, source) - read_suppressed(args.suppressed, source)


def _warn_if_insecure(settings: Settings) -> None:
    if settings.verify_tls:
        return
    warnings.filterwarnings("ignore", category=InsecureRequestWarning)
    print(
        f"Warning: TLS certificate verification is disabled for {settings.solr_url}",
        file=sys.stderr,
        flush=True,
    )


def _suppress(args, store: StateStore, source: Source) -> dict:
    """Record new suppressed objects, then make state and targets agree with the list.

    Every step is idempotent, so running without --object-id applies the
    committed suppressed list to another machine or Solr environment.
    """
    settings = _settings(args)
    object_ids = [normalize_object_id(value, source) for value in args.object_id]
    with exclusive_state(settings.state_dir):
        added = record_suppressed(
            args.suppressed, object_ids, date.today().isoformat(), source
        )
        suppressed = read_suppressed(args.suppressed, source)
        summary = {
            "suppressed_list": str(args.suppressed),
            "suppressed_objects": len(suppressed),
            "added": added,
            "manifest_rows_removed": 0,
            "local_state_purged": [],
            "solr_targets": [],
        }
        if not suppressed:
            return summary
        if args.manifest.exists():
            summary["manifest_rows_removed"] = remove_from_manifest(
                args.manifest, suppressed, source
            )
        summary["local_state_purged"] = [
            object_id
            for object_id in sorted(suppressed)
            if purge_local_state(store, settings.state_dir, object_id)
        ]
    summary["solr_targets"] = _delete_from_targets(
        settings, args.targets, sorted(suppressed)
    )
    return summary


def _delete_from_targets(
    settings: Settings, targets: list[str], object_ids: list[str]
) -> list[str]:
    deleted = []
    for target in targets:
        target_settings = replace(settings, solr_url=target)
        _warn_if_insecure(target_settings)
        with requests.Session() as http:
            SolrPublisher(target_settings, http).delete_objects(object_ids)
        deleted.append(target.rstrip("/"))
    return deleted


def _forget(args, store: StateStore, source: Source) -> dict:
    """Drop objects from the manifest and local state, leaving the suppressed list.

    Unlike suppress, a forgotten object may be harvested again once it is
    added back to a manifest.
    """
    settings = _settings(args)
    object_ids = {normalize_object_id(value, source) for value in args.object_id}
    if args.from_file:
        if not args.from_file.exists():
            raise StageError(f"File does not exist: {args.from_file}")
        object_ids |= read_object_ids(args.from_file, source)
    if not object_ids:
        raise StageError("Specify --object-id or --from-file")
    forgotten = sorted(object_ids)
    with exclusive_state(settings.state_dir):
        summary = {
            "requested": len(forgotten),
            "manifest_rows_removed": (
                remove_from_manifest(args.manifest, object_ids, source)
                if args.manifest.exists()
                else 0
            ),
            "local_state_purged": [
                object_id
                for object_id in forgotten
                if purge_local_state(store, settings.state_dir, object_id)
            ],
        }
    summary["solr_targets"] = _delete_from_targets(settings, args.targets, forgotten)
    return summary


def _build(
    args, store: StateStore, source: Source, manifest: Path, only: set[str] | None
) -> None:
    summary = Pipeline(_settings(args), store).run(
        manifest,
        _manifest_objects(args, source, manifest),
        only=only,
        show_progress=not args.no_progress,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    if summary["failed"]:
        raise SystemExit(1)


def _command_merge_manifests(args, store: StateStore, source: Source) -> None:
    try:
        summary = merge_manifests(
            args.inputs, args.output, source, read_suppressed(args.suppressed, source)
        )
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(summary, indent=2, sort_keys=True))


def _command_plan(args, store: StateStore, source: Source) -> None:
    wanted = _manifest_objects(args, source, args.manifest)
    known = {
        row[0]
        for row in store.db.execute(
            "SELECT object_id FROM objects WHERE manifest_present=1"
        )
    }
    failed = store.failed_object_ids()
    print(
        json.dumps(
            {
                "manifest_objects": len(wanted),
                "new": sorted(wanted - known),
                "absent": sorted(known - wanted),
                "known_failures": sorted(wanted & failed),
            },
            indent=2,
        )
    )


def _command_run(args, store: StateStore, source: Source) -> None:
    _build(args, store, source, args.manifest, set(args.object_id) or None)


def _command_publish(args, store: StateStore, source: Source) -> None:
    settings = _settings(args)
    _warn_if_insecure(settings)
    suppressed = sorted(read_suppressed(args.suppressed, source))
    with requests.Session() as http:
        SolrPublisher(settings, http).delete_objects(suppressed)

    def publish_batch(items):
        with requests.Session() as http:
            return SolrPublisher(settings, http).publish_batch(items)

    summary = CorpusPublisher(settings, store).publish(
        args.manifest,
        _manifest_objects(args, source, args.manifest),
        publish_batch,
        force=args.force,
        show_progress=not args.no_progress,
    )
    summary["suppressed_deleted"] = len(suppressed)
    print(json.dumps(summary, indent=2, sort_keys=True))
    if summary["failed"] or summary["not_ready"]:
        raise SystemExit(1)


def _command_status(args, store: StateStore, source: Source) -> None:
    rows = store.rows_for_status(
        failed_only=args.failed, object_id=args.object_id, stage=args.stage
    )
    for row in rows:
        error = (
            f" {row['error_category']}: {row['error_message']}"
            if row["error_message"]
            else ""
        )
        stage = row["stage"] or "-"
        state = (
            "absent"
            if not row["manifest_present"]
            else (row["status"] or "unprocessed")
        )
        print(
            f"{row['object_id']}\t{stage}\t{state}\t"
            f"attempts={row['attempt_count'] or 0}{error}"
        )


def _command_retry(args, store: StateStore, source: Source) -> None:
    selected = set(args.object_id)
    if args.failed:
        selected |= store.failed_object_ids()
    if not selected:
        raise SystemExit("Specify --failed or at least one --object-id")
    _build(args, store, source, _manifest(args, store), selected)


def _command_rebuild(args, store: StateStore, source: Source) -> None:
    if not store.object(args.object_id):
        raise SystemExit(f"Unknown object id: {args.object_id}")
    store.invalidate(args.object_id, args.from_stage)
    _build(args, store, source, _manifest(args, store), {args.object_id})


def _command_suppress(args, store: StateStore, source: Source) -> None:
    print(json.dumps(_suppress(args, store, source), indent=2, sort_keys=True))


def _command_forget(args, store: StateStore, source: Source) -> None:
    print(json.dumps(_forget(args, store, source), indent=2, sort_keys=True))


def _command_prune(args, store: StateStore, source: Source) -> None:
    cutoff = datetime.fromisoformat(args.failed_before).replace(tzinfo=UTC)
    removed = 0
    versions = args.state_dir / "versions"
    for object_dir in versions.glob("*") if versions.exists() else []:
        current = store.object(object_dir.name)
        keep = (
            store.resolve_path(current.current_artifact_dir).resolve()
            if current and current.current_artifact_dir
            else None
        )
        for version in object_dir.glob("*"):
            if keep and version.resolve() == keep:
                continue
            modified = datetime.fromtimestamp(version.stat().st_mtime, UTC)
            if modified < cutoff:
                shutil.rmtree(version)
                removed += 1
    print(f"Removed {removed} old non-current artifact directories.")


def _interrupt_on_sigterm(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> None:
    # PyMuPDF may start multiprocessing's resource tracker during extraction.
    # It inherits this targeted filter before any worker creates a semaphore.
    _configure_child_warning_filters()
    # `kill` stops a run like Ctrl-C, so its state is marked interrupted and
    # its workers are terminated instead of orphaned.
    signal.signal(signal.SIGTERM, _interrupt_on_sigterm)
    args = parser().parse_args(argv)
    args.state_dir = args.state_dir.resolve()
    args.suppressed = args.suppressed.resolve()
    store = StateStore(args.state_dir / "state.sqlite3")
    source = load_source(args.source)
    try:
        args.handler(args, store, source)
    except StageError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        # ThreadPoolExecutor registers an interpreter-exit hook that otherwise
        # waits for active workers. State has already been marked interrupted by
        # Pipeline; close the coordinator connection and terminate immediately.
        store.close()
        print("\nInterrupted; queued work was cancelled.", file=sys.stderr, flush=True)
        os._exit(130)
    finally:
        source.close()
        store.close()


if __name__ == "__main__":
    main()
