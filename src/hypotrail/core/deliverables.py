"""Read delivery receipts from completed report Writes without opening the generated files."""

from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
import re

from . import artifacts, canonical, study_write, write_journal
from .errors import HypotrailError

KINDS = ("lesson", "handoff")
DIRECTORY = "deliverables"
_SHA256 = re.compile(r"[0-9a-f]{64}")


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
    return {"name": record["kind"], "write_sequence": source_sequence, "files": files}


def states(study: Path, journal: Sequence[Mapping]) -> list[dict]:
    """Project the latest verified receipt of each kind at the captured Write sequence."""
    current = {}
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
                    current[found["name"]] = {
                        **found, "completed_sequence": completed,
                        "status": "current" if completed == len(journal) else "stale",
                    }
    return [current[kind] for kind in KINDS if kind in current]
