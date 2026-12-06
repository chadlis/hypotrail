"""Project completed delivery receipts and open one verified file on request."""

from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
import os
import re
import stat

from . import artifacts, canonical, study_write, write_journal
from . import study as layout
from .errors import HypotrailError, InvalidInputError

KINDS = ("lesson", "handoff", "notebook", "workbench")
# The Marimo files a person may edit: `report` keeps an edited one beside the new file before it writes (#590).
MARIMO_KINDS = ("notebook", "workbench")
DIRECTORY = "deliverables"
_SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_PREVIEW_BYTES = 2 * 1024 * 1024


def receipt_path(digest: str) -> str:
    """The Study-relative path identified by a deliverable Write."""
    return f"{DIRECTORY}/{digest}.json"


def _receipt(study: Path, digest: str, source_sequence: int) -> dict | None:
    if _SHA256.fullmatch(digest) is None:
        return None
    try:
        data = artifacts.resolve(study, receipt_path(digest)).read_bytes()
        if canonical.sha256_hex(data) != digest:
            return None
        record = canonical.loads(data)
    except (OSError, ValueError, HypotrailError):
        return None
    if (
        not isinstance(record, dict) or record.get("kind") not in KINDS
        or type(record.get("write_sequence")) is not int or record["write_sequence"] != source_sequence
        or not isinstance(record.get("files"), list) or not record["files"]
    ):
        return None
    files = []
    for item in record["files"]:
        if not isinstance(item, dict):
            return None
        name, sha256 = item.get("name"), item.get("sha256")
        if (
            not isinstance(name, str) or name in ("", ".", "..") or PurePosixPath(name).name != name or "\\" in name
            or not isinstance(sha256, str) or _SHA256.fullmatch(sha256) is None
        ):
            return None
        files.append({"name": name, "sha256": sha256})
    directory = record.get("directory")
    return {"name": record["kind"], "write_sequence": source_sequence, "files": files,
            "directory": directory if isinstance(directory, str) and Path(directory).is_absolute() else None}


def _completed_receipts(study: Path, journal: Sequence[Mapping]):
    for completed, (begin, end) in enumerate(zip(journal, journal[1:]), 2):
        if (
            begin["phase"] != write_journal.BEGIN or end["phase"] != write_journal.END
            or begin["command"] != study_write.REPORT or end["command"] != study_write.REPORT
            or begin["request_id"] != end["request_id"] or end["outcome"] != write_journal.COMPLETED
        ):
            continue
        for item in end["written"]:
            if item["kind"] == study_write.DELIVERABLE:
                found = _receipt(study, item["id"], completed - 2)
                if found is not None:
                    yield completed, item["id"], found


def published_digests(study: Path) -> set[str]:
    """The SHA-256 of every file a delivery receipt in the Study names, and of each Marimo file's content it names: the files
    Hypotrail wrote. Every receipt whose name is its digest counts, whatever the journal says: `report` records a Marimo
    file's receipt before it replaces the file, so a Write that did not end (an `end` entry failed, missing, or never
    appended) still names its file as Hypotrail's. Only completed Writes are listed as delivered (`states`)."""
    found = set()
    for name in layout.record_names(study, DIRECTORY):
        digest = name.removesuffix(".json")
        try:
            data = artifacts.resolve(study, receipt_path(digest)).read_bytes()
            record = canonical.loads(data) if canonical.sha256_hex(data) == digest else None
        except (OSError, ValueError, HypotrailError):
            continue
        for item in (record.get("files") if isinstance(record, dict) else None) or ():
            for key in ("sha256", "content_sha256"):
                value = item.get(key) if isinstance(item, dict) else None
                if isinstance(value, str) and _SHA256.fullmatch(value):
                    found.add(value)
    return found


def states(study: Path, journal: Sequence[Mapping]) -> list[dict]:
    """Project the latest verified receipt of each kind at the captured Write sequence."""
    current = {}
    for completed, identifier, found in _completed_receipts(study, journal):
        directory = found.pop("directory")
        stale_since = completed + 1 if completed < len(journal) else None
        current[found["name"]] = {
            **found, "completed_sequence": completed, "status": "current" if stale_since is None else "stale",
            **({"stale_since_sequence": stale_since} if stale_since is not None else {}),
            **({"locator": identifier} if directory is not None else {}),
        }
    return [current[kind] for kind in KINDS if kind in current]


def _open_directory(path: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


def open_file(study: Path, digest: str, name: str) -> dict:
    """Return verified text for one file named in a completed delivery receipt."""
    unavailable = InvalidInputError("DELIVERY_FILE_UNAVAILABLE", "The verified delivery file is unavailable.", stage="journey")
    if _SHA256.fullmatch(digest) is None:
        raise unavailable
    journal = write_journal.entries(study)
    receipt = next((item for _, identifier, item in _completed_receipts(study, journal) if identifier == digest), None)
    if receipt is None or receipt["directory"] is None:
        raise unavailable
    file = next((item for item in receipt["files"] if item["name"] == name), None)
    directory = Path(receipt["directory"])
    if file is None or ".." in directory.parts or directory.is_relative_to(study.resolve()):
        raise unavailable
    try:
        parent = _open_directory(directory)
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(descriptor, "rb") as stream:
                metadata = os.fstat(stream.fileno())
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_PREVIEW_BYTES:
                    raise unavailable
                data = stream.read(MAX_PREVIEW_BYTES + 1)
        finally:
            os.close(parent)
        if len(data) > MAX_PREVIEW_BYTES or canonical.sha256_hex(data) != file["sha256"]:
            raise unavailable
        content = data.decode("utf-8")
    except (OSError, UnicodeError):
        raise unavailable from None
    language = ("html" if receipt["name"] == "lesson" else "python" if receipt["name"] in MARIMO_KINDS
                else "markdown" if name == "handoff.md" else "json")
    return {"name": name, "language": language, "content": content}
