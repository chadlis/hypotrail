"""Artifacts of a Study: ArtifactRef, safe paths, atomic publication, integrity on read-back.

An ArtifactRef is `{path, sha256, size_bytes, media_type, role}`: the path is relative to the
Study, the digest is of the bytes (SPEC §5, ID-02). A path that leaves the Study (`..`, an absolute
path) or that goes through a symlink pointing outside it is refused (`ARTIFACT_PATH_OUTSIDE_STUDY`),
for writing and for reading. A referenced artifact whose bytes no longer match its digest is an
integrity refusal, `ARTIFACT_INTEGRITY` (exit 3), raised before the bytes are used.

Publication is atomic: the bytes are written to a temporary file in the destination's directory
(so inside the Study and on the same filesystem), flushed and fsynced, then renamed onto the final
path with `os.replace`; the directory is fsynced. Nothing appears under the final path before the
rename. `replace_atomically` is that write for any path whose folder exists; its path is
not checked against the Study, and a caller that publishes into a Study uses `publish_bytes`. A published artifact is immutable: publishing other bytes under the same path is refused
(`ARTIFACT_IMMUTABLE`); the same bytes are accepted as already published.

An Attempt's folder (`attempts/<attempt_id>/`) is closed once its manifest is no longer `running`
(completed, failed or interrupted): a write that would change a file there, or add one, is refused
with `ATTEMPT_TERMINAL` (exit 3); republishing the same bytes changes nothing and is accepted.
While it runs, its manifest is replaced atomically (chadlis/hypotrail#65, SPEC §5).

The write helpers (`_fsync_dir`, the temporary-file-then-replace sequence of `publish_bytes`) are
adapted from `atomic_write` in `framework/mlkit/study/store.py` of `hypotrail/hypotrail` at commit
`4ef4925`, copied and owned here (chadlis/hypotrail#64, Tightened D); the Windows retry of that
source is not copied.
"""

import ctypes
import errno
import json
import os
import sys
import uuid
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from hypotrail.core import canonical
from hypotrail.core.errors import IntegrityError

TEMP_SUFFIX = ".tmp"


def _outside(path, study, reason):
    return IntegrityError(
        "ARTIFACT_PATH_OUTSIDE_STUDY",
        f"artifact path {path!r} {reason}",
        stage="artifact",
        details={"path": str(path), "study": str(study), "reason": reason},
    )


def resolve(study, relative) -> Path:
    """The absolute location of `relative` inside `study`; a path that escapes the Study is refused."""
    study = Path(study)
    text = str(relative)
    posix = PurePosixPath(text)
    if text == "" or posix.is_absolute() or "\\" in text or ".." in posix.parts or posix.parts in ((), (".",)):
        raise _outside(text, study, "is empty, absolute or leaves the Study")
    root = study.resolve()
    target = (root / posix).resolve()  # follows every symlink on the way
    if not target.is_relative_to(root):
        raise _outside(text, study, "goes through a symlink pointing outside the Study")
    return root / posix


def terminal_attempt(attempt_id, status, path) -> IntegrityError:
    return IntegrityError(
        "ATTEMPT_TERMINAL",
        f"Attempt {attempt_id} is {status}: its manifest and outputs can no longer change",
        stage="attempt",
        details={"attempt_id": attempt_id, "technical_status": status, "path": str(path)},
    )


def _refuse_if_terminal(study, relative) -> None:
    """Refuse a write into the folder of an Attempt whose manifest is not `running`."""
    parts = PurePosixPath(str(relative)).parts
    if len(parts) < 3 or parts[0] != "attempts":
        return
    manifest = resolve(study, "/".join(parts[:2]) + "/attempt.json")
    if not manifest.is_file():
        return
    status = json.loads(manifest.read_text(encoding="utf-8")).get("technical_status")
    if status != "running":
        raise terminal_attempt(parts[1], status, relative)


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def ref_of_bytes(relative, data: bytes, *, media_type: str, role: str) -> dict:
    """Describe bytes at their planned Study path before publishing them."""
    return {
        "path": PurePosixPath(str(relative)).as_posix(),
        "sha256": canonical.sha256_hex(data),
        "size_bytes": len(data),
        "media_type": media_type,
        "role": role,
    }


def _immutable(target: Path, relative, data: bytes) -> bool:
    """True when `target` already holds exactly `data`; other existing bytes are refused."""
    if not target.exists():
        return False
    if target.read_bytes() == data:
        return True
    raise IntegrityError(
        "ARTIFACT_IMMUTABLE",
        f"{relative} is published and cannot be replaced with other bytes",
        stage="artifact",
        details={"path": str(relative)},
    )


def replace_atomically(target: Path, data: bytes) -> None:
    """Write `data` to a temporary file beside `target`, flush and fsync it, rename it onto `target` (an existing file is replaced), then fsync the folder.

    The path is not checked against the Study: nothing here refuses a path outside it, or a file that exists. No folder is created: when the folder of `target` is
    missing the call fails and creates none.
    """
    target = Path(target)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}{TEMP_SUFFIX}")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    _fsync_dir(target.parent)


def replace_holding(target: Path, data: bytes, holding) -> Path | None:
    """Replace `target` by `data` through a temporary file and a rename, after giving the file there a second name: the first
    free `holding(n)`, n = 1, 2, … Return that name, or None when no file was there. The caller fsyncs the folder
    (`sync_folder`) once it has read the replaced file.

    The second name is a hard link made before the rename, so an edit written in place to `target` until the rename is in
    it, and no byte is written twice. A folder that holds no hard link gets a copy instead, which misses an edit written
    between the copy and the rename. A failure before the rename removes the second name, `target` being as it was. Once the
    rename is called, the second name is removed only when `target` still holds the same bytes: an interrupt that lands
    after the rename took effect leaves it, as the only name of the replaced file."""
    target = Path(target)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}{TEMP_SUFFIX}")
    held = None
    try:
        number = 1
        while held is None and target.is_file() and not target.is_symlink():
            candidate = Path(holding(number))
            try:
                try:
                    os.link(target, candidate, follow_symlinks=False)
                except (FileExistsError, FileNotFoundError):
                    raise
                except (OSError, NotImplementedError):
                    create_exclusively(candidate, target.read_bytes())
                held = candidate
            except FileExistsError:
                number += 1
            except FileNotFoundError:
                continue  # `target` went away meanwhile: the loop looks again
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        if held is not None:
            held.unlink(missing_ok=True)
        raise
    try:
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        if held is not None and _same_bytes(target, held):
            held.unlink(missing_ok=True)
        raise
    return held


def _same_bytes(one: Path, other: Path) -> bool:
    try:
        return one.read_bytes() == other.read_bytes()
    except OSError:
        return False


def sync_folder(path: Path) -> None:
    """Fsync the folder `path`, so that a rename in it is durable."""
    _fsync_dir(Path(path))


def create_exclusively(target: Path, data: bytes) -> None:
    """Write `data` to `target` only when no file is there (`FileExistsError` otherwise), flush and fsync it, then fsync the folder.

    The path is not checked against the Study. It keeps a person's copy of a file that `report` is about to replace (#590)."""
    target = Path(target)
    with open(target, "xb") as handle:
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            target.unlink(missing_ok=True)  # a part of `data` is never left under the name
            raise
    _fsync_dir(target.parent)


def _rename_new_directory(source: Path, target: Path) -> None:
    """Rename a directory without replacing a destination created by another process."""
    native = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "linux":
        rename = getattr(native, "renameat2", None)
        directory = -100  # AT_FDCWD
        args = (directory, os.fsencode(source), directory, os.fsencode(target), 1)  # RENAME_NOREPLACE
    elif sys.platform == "darwin":
        rename = getattr(native, "renamex_np", None)
        args = (os.fsencode(source), os.fsencode(target), 4)  # RENAME_EXCL
    else:
        rename = None
    if rename is None:
        raise OSError(errno.ENOTSUP, "exclusive directory rename unavailable", target)
    if rename(*args) != 0:
        error = ctypes.get_errno()
        if error in (errno.EEXIST, errno.ENOTEMPTY):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
        raise OSError(error, os.strerror(error), target)


def publish_directory(target: Path, files: dict[str, bytes]) -> None:
    """Stage a set of files beside a fresh output directory and publish them by one rename."""
    with TemporaryDirectory(prefix=".hypotrail-", dir=target.parent) as stage:
        contents = Path(stage) / "pack"
        contents.mkdir()
        for name, data in files.items():
            if PurePosixPath(name).name != name or name in ("", ".", ".."):
                raise ValueError(f"invalid output name: {name!r}")
            replace_atomically(contents / name, data)
        _rename_new_directory(contents, target)
        _fsync_dir(target.parent)


def _write_atomically(target: Path, data: bytes) -> None:
    """Temporary file beside `target` (inside the Study), flushed, fsynced, then renamed onto it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    replace_atomically(target, data)


def publish_bytes(study, relative, data: bytes, *, media_type: str, role: str) -> dict:
    """Publish `data` at `relative` atomically; return its ArtifactRef."""
    target = resolve(study, relative)
    if not (target.exists() and target.read_bytes() == data):
        _refuse_if_terminal(study, relative)
    if not _immutable(target, relative, data):
        target.parent.mkdir(parents=True, exist_ok=True)
        resolve(study, relative)  # the directories just created are checked again
        _write_atomically(target, data)
    return ref_of_bytes(relative, data, media_type=media_type, role=role)


def replace_bytes(study, relative, data: bytes) -> None:
    """Replace a file that is allowed to change (a running manifest) atomically; no ArtifactRef."""
    _refuse_if_terminal(study, relative)
    _write_atomically(resolve(study, relative), data)


def publish_file(study, source: Path, relative, *, media_type: str, role: str) -> dict:
    """Publish a file already written inside the Study (a scratch file of a library writer)."""
    return publish_bytes(study, relative, Path(source).read_bytes(), media_type=media_type, role=role)


def publish_record(study, relative, record, *, role: str) -> dict:
    """Publish `record` as canonical JSON; a value that is not canonical writes nothing."""
    return publish_bytes(study, relative, canonical.dumps(record), media_type="application/json", role=role)


def read_verified(study, ref: dict) -> bytes:
    """The bytes of a referenced artifact, once their digest and size match the reference."""
    path = resolve(study, ref["path"])
    details = {"path": ref["path"], "expected_sha256": ref["sha256"]}
    if not path.is_file():
        raise IntegrityError(
            "ARTIFACT_MISSING", f"referenced artifact missing: {ref['path']}", stage="artifact", details=details
        )
    data = path.read_bytes()
    actual = canonical.sha256_hex(data)
    if actual != ref["sha256"] or len(data) != ref["size_bytes"]:
        raise IntegrityError(
            "ARTIFACT_INTEGRITY",
            f"{ref['path']} does not match its reference",
            stage="artifact",
            details={**details, "actual_sha256": actual, "expected_size_bytes": ref["size_bytes"], "actual_size_bytes": len(data)},
        )
    return data


def ref_of_existing(study, relative, *, media_type: str, role: str) -> dict:
    """The ArtifactRef of a file already inside the Study, from its bytes."""
    return ref_of_bytes(relative, resolve(study, relative).read_bytes(), media_type=media_type, role=role)
