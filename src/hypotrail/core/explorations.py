"""Verify the target-free exploration records requested as Study citations."""

import re
from collections.abc import Collection, Sequence
from pathlib import Path

from hypotrail.core import artifacts, canonical, comparison, evaluator, study as layout, study_write, write_journal
from hypotrail.core.errors import IntegrityError, InvalidInputError


_DIGEST = re.compile(r"[0-9a-f]{64}")
_EXPLORATION_ID = re.compile(r"exploration-([0-9a-f]{64})")
_LEGACY_STRUCTURAL = {"split", "quality", "distribution", "correlation"}
_FIELDS = {
    "analysis", "column", "development_sha256", "membership_sha256", "partition",
    "reads_target", "request_id", "rows_read", "study_revision",
}


def record_path(identifier: str) -> str:
    """Derive the sole storage path of a content-addressed exploration record."""
    if _EXPLORATION_ID.fullmatch(identifier) is None:
        raise IntegrityError("ARTIFACT_INTEGRITY", "The journal names an invalid exploration ID.", stage="artifact")
    return f"{study_write.EXPLORATIONS_DIR}/{identifier}.json"


def _requests(entries: Sequence[dict], requested: set[str]) -> dict:
    requests = {}
    repeated = set()
    for begin, end in zip(entries, entries[1:]):
        if (
            begin["phase"] != write_journal.BEGIN or end["phase"] != write_journal.END
            or begin["command"] != study_write.EXPLORE or end["command"] != study_write.EXPLORE
            or end.get("outcome") != write_journal.COMPLETED
            or not end["request_id"] or begin["request_id"] != end["request_id"]
        ):
            continue
        written = end["written"]
        identifiers = [item["id"] for item in written if item["kind"] == study_write.EXPLORATION]
        if len(identifiers) != 1 or identifiers[0] not in requested:
            continue
        identifier = identifiers[0]
        if identifier in requests:
            repeated.add(identifier)
        marks = [item for item in written if item["kind"] in (study_write.TARGET_LOOK, study_write.EXPLORATION_WITHOUT_TARGET)]
        if marks and marks != [{"kind": study_write.EXPLORATION_WITHOUT_TARGET, "id": identifier}]:
            repeated.add(identifier)
        requests[identifier] = end["request_id"], bool(marks)
    return {identifier: proof for identifier, proof in requests.items() if identifier not in repeated}


def _record(study: Path, identifier: str, request: str, marked: bool, specs: dict) -> dict | None:
    try:
        location = artifacts.resolve(study, record_path(identifier))
        if location.resolve() != location or not location.is_file():
            return None
        data = location.read_bytes()
        if canonical.sha256_hex(data) != identifier.removeprefix("exploration-"):
            return None
        # The canonical writer stores "values" last. Check provenance before parsing its payload.
        prefix, separation, _ = data.partition(b',"values":')
        if not separation:
            return None
        metadata = canonical.loads(prefix + b"}")
        if not isinstance(metadata, dict) or metadata.keys() != _FIELDS:
            return None
        if canonical.dumps(metadata) != prefix + b"}":
            return None
        analysis, revision, digest = (metadata[key] for key in ("analysis", "study_revision", "development_sha256"))
        if (
            metadata["partition"] != comparison.DEV or metadata["reads_target"] is not False
            or metadata["request_id"] != request or type(metadata["rows_read"]) is not int or metadata["rows_read"] < 0
            or not isinstance(analysis, str) or not analysis or not isinstance(revision, str)
            or (metadata["column"] is not None and not isinstance(metadata["column"], str))
            or (not marked and analysis not in _LEGACY_STRUCTURAL)
            or not (isinstance(digest, str) and _DIGEST.fullmatch(digest) or digest is None and analysis == "split")
        ):
            return None
        spec = specs.get(revision)
        memberships = [
            entry["ref"]["sha256"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships"
        ] if spec is not None else []
        if memberships != [metadata["membership_sha256"]]:
            return None
        record = canonical.loads(data)
        if not isinstance(record.get("values"), dict) or canonical.dumps(record) != data:
            return None
        return record
    except (OSError, RuntimeError, InvalidInputError):
        return None


def citations(
    study: Path, identifiers: Collection[str], specs: Sequence[dict], *, entries: Sequence[dict] | None = None,
) -> dict[str, dict]:
    """Return only requested, completed and verified exploration records."""
    requested = {identifier for identifier in identifiers if _EXPLORATION_ID.fullmatch(identifier)}
    if not requested or not specs or evaluator.is_protected(specs[-1]) or layout.tabular_workload_ref(specs[-1]) is None:
        return {}
    journal = write_journal.entries(study) if entries is None else entries
    by_revision = {spec["revision"]: spec for spec in specs}
    return {
        identifier: record
        for identifier, (request, marked) in _requests(journal, requested).items()
        if (record := _record(study, identifier, request, marked, by_revision)) is not None
    }
