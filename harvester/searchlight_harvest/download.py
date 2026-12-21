from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .core import StageError, file_digest, previous_versions, write_json
from .source import FileDescriptor, Selection, Source

FILES_DIRNAME = "files"
# Records which original file and parameters produced each derivative.
DERIVATIVES_FILENAME = "derivatives.json"


@dataclass(frozen=True)
class SourceFile:
    """A downloaded file and the descriptor it was downloaded from."""

    path: Path
    file: FileDescriptor


def downloaded_files(version_dir: Path, selection: Selection) -> list[SourceFile]:
    directory = version_dir / FILES_DIRNAME
    return sorted(
        (SourceFile(directory / file.local_name, file) for file in selection.files),
        key=lambda source: source.path.name,
    )


def derivative_record(file: FileDescriptor) -> dict:
    return {
        "source_file": file.filename,
        "checksums": dict(file.checksums),
        "spec": file.derivative.spec,
    }


def read_derivatives(directory: Path) -> dict[str, dict]:
    path = directory / DERIVATIVES_FILENAME
    return json.loads(path.read_text()) if path.exists() else {}


def link_or_copy(source: Path, target: Path) -> None:
    target.unlink(missing_ok=True)
    try:
        # Downloads always replace files by rename, so sharing an inode is safe.
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


class FileDownloader:
    """Download the selected files of an object and validate their checksums."""

    def __init__(self, source: Source, *, keep_failed_downloads: bool = False) -> None:
        self.source = source
        self.keep_failed_downloads = keep_failed_downloads

    @staticmethod
    def _matches(path: Path, file: FileDescriptor) -> bool:
        return (
            path.exists()
            and (file.size is None or path.stat().st_size == file.size)
            and all(
                file_digest(path, algorithm) == digest
                for algorithm, digest in file.checksums.items()
            )
        )

    def run(self, object_id: str, selection: Selection, version_dir: Path) -> Path:
        output = version_dir / FILES_DIRNAME
        output.mkdir(parents=True, exist_ok=True)
        names = [file.local_name for file in selection.files]
        if len(names) != len(set(names)):
            raise StageError("The object has duplicate source filenames")
        current_derivatives = read_derivatives(output)
        derivatives: dict[str, dict] = {}
        for file in selection.files:
            if file.derivative:
                self._fetch_derivative(
                    object_id, file, output, version_dir, current_derivatives
                )
                derivatives[file.local_name] = derivative_record(file)
            else:
                self._fetch_file(object_id, file, output, version_dir)
        expected = set(names)
        if derivatives:
            # Written last so it only describes derivatives that finished.
            write_json(output / DERIVATIVES_FILENAME, derivatives)
            expected.add(DERIVATIVES_FILENAME)
        for stale in output.iterdir():
            if stale.is_file() and stale.name not in expected:
                stale.unlink()
        return output

    def _fetch_derivative(
        self,
        object_id: str,
        file: FileDescriptor,
        output: Path,
        version_dir: Path,
        current: dict[str, dict],
    ) -> None:
        """Fetch a derivative; the descriptor's checksums describe the original."""
        name = file.local_name
        record = derivative_record(file)
        target = output / name
        if target.exists() and current.get(name) == record:
            return
        temporary = target.with_name(f"{name}.tmp")
        for previous in previous_versions(version_dir):
            candidate = previous / FILES_DIRNAME / name
            if (
                candidate.exists()
                and read_derivatives(candidate.parent).get(name) == record
            ):
                link_or_copy(candidate, temporary)
                temporary.replace(target)
                return
        try:
            with temporary.open("wb") as stream:
                for block in self.source.stream_file(object_id, file):
                    stream.write(block)
            temporary.replace(target)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    def _fetch_file(
        self, object_id: str, file: FileDescriptor, output: Path, version_dir: Path
    ) -> None:
        target = output / file.local_name
        if self._matches(target, file):
            return
        temporary = target.with_name(f"{target.name}.tmp")
        if file.checksums:
            for previous in previous_versions(version_dir):
                candidate = previous / FILES_DIRNAME / file.local_name
                if self._matches(candidate, file):
                    link_or_copy(candidate, temporary)
                    temporary.replace(target)
                    return
        try:
            digests = {
                algorithm: hashlib.new(algorithm) for algorithm in file.checksums
            }
            actual_size = 0
            with temporary.open("wb") as stream:
                for block in self.source.stream_file(object_id, file):
                    stream.write(block)
                    for digest in digests.values():
                        digest.update(block)
                    actual_size += len(block)
            actual = {
                algorithm: digest.hexdigest() for algorithm, digest in digests.items()
            }
            if (file.size is not None and actual_size != file.size) or any(
                actual[algorithm] != expected
                for algorithm, expected in file.checksums.items()
            ):
                self._reject(target, temporary, file, actual_size, actual)
            temporary.replace(target)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    def _reject(
        self,
        target: Path,
        temporary: Path,
        file: FileDescriptor,
        actual_size: int,
        actual: dict[str, str],
    ) -> None:
        retained = "deleted"
        if self.keep_failed_downloads:
            invalid = target.with_name(f"{target.name}.invalid")
            temporary.replace(invalid)
            retained = str(invalid)
        details = [f"size expected={file.size} actual={actual_size}"] + [
            f"{algorithm} expected={expected} actual={actual[algorithm]}"
            for algorithm, expected in file.checksums.items()
        ]
        raise StageError(
            f"Download integrity mismatch for {file.filename}; "
            + "; ".join(details)
            + f"; invalid_file={retained}"
        )
