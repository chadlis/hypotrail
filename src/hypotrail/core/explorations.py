"""Verify development exploration records for citations and replay."""

import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import NamedTuple

from hypotrail.core import artifacts, canonical, evaluator, study as layout, study_write, write_journal
from hypotrail.core.errors import IntegrityError, InvalidInputError


_DIGEST = re.compile(r"[0-9a-f]{64}")
_EXPLORATION_ID = re.compile(r"exploration-([0-9a-f]{64})")
_LEGACY_STRUCTURAL = {"split", "quality", "distribution", "correlation"}
_VALUES = b',"values":'
_HEADER_LIMIT = 1024 * 1024
_TEXT = rb'"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'
_FIELDS = {
    "analysis", "column", "development_sha256", "membership_sha256", "partition",
    "reads_target", "request_id", "rows_read", "study_revision",
}


class ExplorationWrite(NamedTuple):
    identifier: str | None
    request: str
    reads_target: bool | None


class ExplorationHeader(NamedTuple):
    metadata: dict
    location: Path
    prefix: bytes
    digest: str


class VerifiedExploration(NamedTuple):
    metadata: dict
    data: bytes


@cache
def _header_pattern(expected_target: bool) -> re.Pattern[bytes]:
    from hypotrail.core.comparison import DEV

    return re.compile(
        rb'\{"analysis":"(?P<analysis>[a-z_]+)","column":(?:null|' + _TEXT
        + rb'),"development_sha256":(?:null|"[0-9a-f]{64}"),"membership_sha256":(?P<membership>"[0-9a-f]{64}")'
        + rb',"partition":' + canonical.dumps(DEV)
        + rb',"reads_target":' + canonical.dumps(expected_target) + rb',"request_id":(?P<request>' + _TEXT
        + rb'),"rows_read":(?:0|[1-9][0-9]*),"study_revision":(?P<revision>' + _TEXT + rb')' + _VALUES,
    )


def record_path(identifier: str) -> str:
    """Derive the sole storage path of a content-addressed exploration record."""
    if _EXPLORATION_ID.fullmatch(identifier) is None:
        raise IntegrityError("ARTIFACT_INTEGRITY", "The journal names an invalid exploration ID.", stage="artifact")
    return f"{study_write.EXPLORATIONS_DIR}/{identifier}.json"


def completed_writes(entries: Sequence[Mapping], *, require_exact_marks: bool = False) -> Iterator[ExplorationWrite]:
    """Project completed exploration writes and their explicit access marks."""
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
        identifier = identifiers[0] if len(identifiers) == 1 else None
        marks = [item for item in written if item["kind"] in (study_write.TARGET_LOOK, study_write.EXPLORATION_WITHOUT_TARGET)]
        if not marks:
            yield ExplorationWrite(identifier, end["request_id"], None)
        elif (
            identifier is not None and len(marks) == 1 and marks[0]["id"] == identifier
            and (not require_exact_marks or written == [{"kind": study_write.EXPLORATION, "id": identifier}, marks[0]])
        ):
            yield ExplorationWrite(identifier, end["request_id"], marks[0]["kind"] == study_write.TARGET_LOOK)
        else:
            yield ExplorationWrite(None, end["request_id"], None)


def _read_header(location: Path, request: str, expected_target: bool) -> bytes | None:
    from hypotrail.core.comparison import DEV

    limit = _HEADER_LIMIT + len(canonical.dumps(request))
    prefix = bytearray()
    # Do not prefetch any payload bytes while deciding which records may be opened.
    with location.open("rb", buffering=0) as source:
        def take() -> int:
            if len(prefix) == limit:
                raise ValueError("Exploration metadata is too long.")
            byte = source.read(1)
            if not byte:
                raise ValueError("Exploration metadata ended early.")
            prefix.extend(byte)
            return byte[0]

        def expect(token: bytes) -> None:
            for byte in token:
                if take() != byte:
                    raise ValueError("Unexpected exploration metadata.")

        def text(*, nullable: bool = False) -> None:
            first = take()
            if nullable and first == ord("n"):
                expect(b"ull")
                return
            if first != ord('"'):
                raise ValueError("Expected a metadata string.")
            while (byte := take()) != ord('"'):
                if byte < 32:
                    raise ValueError("Invalid metadata string.")
                if byte == ord("\\"):
                    escape = take()
                    if escape == ord("u"):
                        for _ in range(4):
                            if take() not in b"0123456789abcdefABCDEF":
                                raise ValueError("Invalid metadata escape.")
                    elif escape not in b'"\\/bfnrt':
                        raise ValueError("Invalid metadata escape.")

        try:
            expect(b'{"analysis":')
            text()
            expect(b',"column":')
            text(nullable=True)
            expect(b',"development_sha256":')
            text(nullable=True)
            expect(b',"membership_sha256":')
            text()
            expect(b',"partition":' + canonical.dumps(DEV))
            expect(b',"reads_target":' + canonical.dumps(expected_target) + b',"request_id":' + canonical.dumps(request))
            expect(b',"rows_read":')
            digits = 0
            while (byte := take()) in b"0123456789":
                digits += 1
            if not digits or byte != ord(","):
                return None
            expect(b'"study_revision":')
            text()
            expect(_VALUES)
            return bytes(prefix)
        except ValueError:
            return None


def read_header(study: Path, write: ExplorationWrite, specs: Mapping, *, expected_target: bool = False) -> ExplorationHeader | None:
    """Check bounded metadata for the expected development access mark."""
    identifier, request, reads_target = write
    if identifier is None or _EXPLORATION_ID.fullmatch(identifier) is None:
        return None
    if reads_target is not None and reads_target != expected_target:
        return None
    try:
        location = artifacts.resolve(study, record_path(identifier))
        if location.resolve() != location or not location.is_file():
            return None
        prefix = _read_header(location, request, expected_target)
        header = _header_pattern(expected_target).fullmatch(prefix) if prefix is not None else None
        if header is None or header["request"] != canonical.dumps(request):
            return None
        if reads_target is None:
            analysis = header["analysis"].decode("ascii")
            legacy = analysis == "data_card" if expected_target else analysis in _LEGACY_STRUCTURAL
            if not legacy:
                return None
        spec = next((spec for revision, spec in specs.items() if canonical.dumps(revision) == header["revision"]), None)
        memberships = [
            canonical.dumps(entry["ref"]["sha256"]) for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships"
        ] if spec is not None else []
        if memberships != [header["membership"]]:
            return None
        metadata_bytes = prefix.removesuffix(_VALUES) + b"}"
        metadata = canonical.loads(metadata_bytes)
        if not isinstance(metadata, dict) or metadata.keys() != _FIELDS:
            return None
        digest = metadata["development_sha256"]
        if (
            canonical.dumps(metadata) != metadata_bytes
            or not (isinstance(digest, str) and _DIGEST.fullmatch(digest) or digest is None and metadata["analysis"] == "split")
        ):
            return None
        return ExplorationHeader(metadata, location, prefix, identifier.removeprefix("exploration-"))
    except (OSError, RuntimeError, IntegrityError, InvalidInputError):
        return None


def verify_body(header: ExplorationHeader) -> VerifiedExploration | None:
    """Authenticate the eligible artifact and confirm its metadata did not change."""
    try:
        if header.location.resolve() != header.location or not header.location.is_file():
            return None
        data = header.location.read_bytes()
    except (OSError, RuntimeError):
        return None
    if not data.startswith(header.prefix) or canonical.sha256_hex(data) != header.digest:
        return None
    return VerifiedExploration(header.metadata, data)


def structural_record(evidence: VerifiedExploration) -> dict | None:
    """Materialize the aggregate only after its development access has been verified."""
    if evidence.metadata["reads_target"]:
        return None
    try:
        record = canonical.loads(evidence.data)
        if isinstance(record.get("values"), dict) and canonical.dumps(record) == evidence.data:
            return record
    except InvalidInputError:
        pass
    return None


def citation_headers(
    study: Path, identifiers: Collection[str], specs: Sequence[dict], *, entries: Sequence[dict] | None = None,
) -> dict[str, ExplorationHeader]:
    """Read eligible headers of the requested journaled explorations."""
    requested = {identifier for identifier in identifiers if _EXPLORATION_ID.fullmatch(identifier)}
    if not requested or not specs or evaluator.is_protected(specs[-1]) or layout.tabular_workload_ref(specs[-1]) is None:
        return {}
    journal = write_journal.entries(study) if entries is None else entries
    by_revision = {spec["revision"]: spec for spec in specs}
    found, seen = {}, set()
    for write in completed_writes(journal):
        identifier = write.identifier
        if identifier not in requested:
            continue
        if identifier not in seen:
            if (header := read_header(study, write, by_revision)) is not None:
                found[identifier] = header
            seen.add(identifier)
        else:
            found.pop(identifier, None)
    return found


def citations(
    study: Path, identifiers: Collection[str], specs: Sequence[dict], *, entries: Sequence[dict] | None = None,
) -> dict[str, dict]:
    """Return only requested, completed and verified exploration records."""
    return {
        identifier: record for identifier, header in citation_headers(study, identifiers, specs, entries=entries).items()
        if (evidence := verify_body(header)) is not None and (record := structural_record(evidence)) is not None
    }
