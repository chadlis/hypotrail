"""Project development looks from the Study's completed exploration Writes."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from hypotrail.core import artifacts, canonical, decisions, evaluator, explorations, revisions, study_write, write_journal
from hypotrail.core.cite import Unavailable
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.core.explorations import record_path
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK


_LEGACY_ANALYSES = {b"data_card", b"split", b"quality", b"distribution", b"correlation"}
TARGET_LOOK_COUNT = "target_looks_after"
TRAIN_EXPLORATIONS = (
    ("target_summary", None), ("special_values", None),
    ("mean_by", "cylinders"), ("mean_by", "displacement"), ("mean_by", "horsepower"),
    ("mean_by", "weight"), ("mean_by", "origin"), ("correlation", None),
    ("distribution", "cylinders"), ("distribution", "displacement"),
    ("distribution", "weight"), ("distribution", "origin"),
)
_TRAIN_REQUEST_PREFIX = "journey-train-eda-"


class TrainingProgress(NamedTuple):
    requests: tuple[str, ...]
    results: tuple[str, ...]
    target_summary: tuple[str, dict] | None


class TargetLookEvidence(NamedTuple):
    latest_id: str
    activities: tuple[str, ...]


def training_requests(revision: str, decision: str) -> tuple[str, ...]:
    """Derive the child request IDs for an adopted training exploration."""
    identity = canonical.digest([revision, decision])
    return tuple(f"{_TRAIN_REQUEST_PREFIX}{identity}-{index}" for index in range(1, len(TRAIN_EXPLORATIONS) + 1))


def _training_headers(
    study: Path, spec: Mapping, entries: Sequence[Mapping], preparation: Mapping, *, development_sha256: str | None,
) -> tuple[tuple[str, ...], list[tuple[str, explorations.ExplorationHeader]]]:
    from .explore import TARGET_ANALYSES

    evaluator.refuse_protected(spec, stage="artifact")
    problem = IntegrityError("ARTIFACT_INTEGRITY", "The development exploration could not be verified.", stage="artifact")
    position = preparation["write_sequence"]
    decision = preparation["decision_id"]
    revision = spec["revision"]
    if (
        not development_sha256 or preparation["revision"] != revision
        or preparation["question_id"] != "journey:preprocessing" or preparation["option_id"] not in ("draft", "default")
        or not decisions.receipt_matches(entries, preparation)
    ):
        raise problem

    requests = training_requests(revision, decision)
    expected = set(requests)
    related = [(index, entry) for index, entry in enumerate(entries) if entry["request_id"] in expected]
    if len(related) % 2:
        raise problem
    accepted = []
    for (start, begin), (stop, end) in zip(related[::2], related[1::2]):
        index = len(accepted)
        if (
            index == len(requests) or start <= position or stop != start + 1
            or begin["phase"] != write_journal.BEGIN or end["phase"] != write_journal.END
            or begin["command"] != study_write.EXPLORE or end["command"] != study_write.EXPLORE
            or begin["request_id"] != requests[index] or end["request_id"] != requests[index]
        ):
            raise problem
        written = end["written"]
        if end["outcome"] in (write_journal.REFUSED, write_journal.FAILED) and not written:
            continue
        analysis, column = TRAIN_EXPLORATIONS[index]
        reads_target = analysis in TARGET_ANALYSES
        mark = study_write.TARGET_LOOK if reads_target else study_write.EXPLORATION_WITHOUT_TARGET
        if (
            end["outcome"] != write_journal.COMPLETED or len(written) != 2
            or written[0]["kind"] != study_write.EXPLORATION
            or written[1] != {"kind": mark, "id": written[0]["id"]}
        ):
            raise problem
        accepted.append((explorations.ExplorationWrite(written[0]["id"], requests[index], reads_target), analysis, column))

    headers = []
    for write, analysis, column in accepted:
        header = explorations.read_header(study, write, {revision: spec}, expected_target=write.reads_target)
        if header is None or (header.metadata["analysis"], header.metadata["column"], header.metadata["development_sha256"]) != (
            analysis, column, development_sha256,
        ):
            raise problem
        headers.append((write.identifier, header))
    return requests, headers


def _verify_training_bodies(headers: Sequence[tuple[str, explorations.ExplorationHeader]]) -> tuple[str, dict] | None:
    problem = IntegrityError("ARTIFACT_INTEGRITY", "The development exploration could not be verified.", stage="artifact")
    summary = None
    for identifier, header in headers:
        evidence = explorations.verify_body(header)
        if evidence is None:
            raise problem
        try:
            record = canonical.loads(evidence.data)
        except InvalidInputError:
            raise problem from None
        if not isinstance(record.get("values"), dict) or canonical.dumps(record) != evidence.data:
            raise problem
        if header.metadata["analysis"] == "target_summary":
            summary = identifier, record
    return summary


def training_progress(
    study: Path, spec: Mapping, entries: Sequence[Mapping], preparation: Mapping, *, development_sha256: str | None,
) -> TrainingProgress:
    """Authenticate the completed prefix owned by the current Preparation Decision."""
    requests, headers = _training_headers(study, spec, entries, preparation, development_sha256=development_sha256)
    summary = _verify_training_bodies(headers)
    return TrainingProgress(requests, tuple(identifier for identifier, _ in headers), summary)


def journal_before_training(
    study: Path, spec: Mapping, entries: Sequence[Mapping], *, development_sha256: str, recorded_decisions=None,
) -> Sequence[Mapping]:
    """Exclude only verified target-free plan evidence from prior framing scans."""
    known = {entry["request_id"] for entry in entries if (entry["request_id"] or "").startswith(_TRAIN_REQUEST_PREFIX)}
    if not known:
        return entries
    revision = spec["revision"]
    records = recorded_decisions if recorded_decisions is not None else decisions.records(study)
    candidates = (
        record for record in records
        if record.get("question_id") == "journey:preprocessing" and record.get("option_id") in ("draft", "default")
        and record["revision"] == revision and record["write_sequence"] < len(entries)
        and not known.isdisjoint(training_requests(revision, record["decision_id"]))
    )
    preparation = max(candidates, key=lambda record: record["write_sequence"], default=None)
    if preparation is None:
        return entries
    requests, headers = _training_headers(study, spec, entries, preparation, development_sha256=development_sha256)
    _verify_training_bodies([(identifier, header) for identifier, header in headers if not header.metadata["reads_target"]])
    ownership = set(requests)
    return [entry for entry in entries if entry["request_id"] not in ownership]


def _legacy_look(study: Path, identifier: str) -> bool:
    """Read only the analysis name of a completed exploration that predates journal marks."""
    path = artifacts.resolve(study, record_path(identifier))
    error = IntegrityError("ARTIFACT_INTEGRITY", "A recorded exploration has an invalid analysis header.", stage="artifact")
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise error
    prefix, following = b'{"analysis":"', b',"column":'
    try:
        with path.open("rb", buffering=0) as source:
            if source.read(len(prefix)) != prefix:
                raise error
            analysis = bytearray()
            for _ in range(max(map(len, _LEGACY_ANALYSES)) + 1):
                byte = source.read(1)
                if byte == b'"':
                    break
                analysis.extend(byte)
            if bytes(analysis) not in _LEGACY_ANALYSES or byte != b'"' or source.read(len(following)) != following:
                raise error
    except OSError:
        raise error from None
    return analysis == b"data_card"


def target_look_ids(study: Path, entries: Sequence[Mapping]) -> tuple[str, ...]:
    """Identify distinct target looks in the order first counted in one journal prefix."""
    observed: dict[str, bool] = {}
    for entry in entries:
        if entry["command"] != study_write.EXPLORE or entry.get("outcome") != write_journal.COMPLETED:
            continue
        written = entry["written"]
        target = {item["id"] for item in written if item["kind"] == study_write.TARGET_LOOK}
        structural = {item["id"] for item in written if item["kind"] == study_write.EXPLORATION_WITHOUT_TARGET}
        for item in written:
            if item["kind"] != study_write.EXPLORATION or item["id"] in observed:
                continue
            identifier = item["id"]
            if identifier in target and identifier in structural:
                raise IntegrityError("ARTIFACT_INTEGRITY", "A recorded exploration names conflicting access marks.", stage="artifact")
            if identifier not in target and identifier not in structural:
                observed[identifier] = _legacy_look(study, identifier)
            else:
                record_path(identifier)
                observed[identifier] = identifier in target
    return tuple(identifier for identifier, reads_target in observed.items() if reads_target)


def target_looks(study: Path, entries: Sequence[Mapping]) -> int:
    """Count distinct target looks from completed exploration Writes in one journal prefix."""
    return len(target_look_ids(study, entries))


def development_look_evidence(
    study: Path, entries: Sequence[Mapping], expected_ids: Sequence[str],
) -> TargetLookEvidence | Unavailable:
    """Authenticate all named aggregate looks and the latest recorded ledger count."""
    from .explore import TARGET_ANALYSES

    if not expected_ids:
        return Unavailable.MISSING
    latest_id = expected_ids[-1]
    expected = set(expected_ids)
    retained_specs = {
        spec["revision"]: spec for spec in revisions.revision_specs(study) if not evaluator.is_protected(spec)
    }
    activities = {}
    for write in explorations.completed_writes(entries, require_exact_marks=True):
        identifier = write.identifier
        if write.reads_target is not True or identifier not in expected:
            continue
        if identifier in activities:
            return Unavailable.MISSING
        header = explorations.read_header(study, write, retained_specs, expected_target=True)
        if header is None:
            return Unavailable.MISSING
        analysis, column = header.metadata["analysis"], header.metadata["column"]
        # A data card can include sampled rows. Do not open its body to name a look.
        expected_column = bool(column) if analysis == "mean_by" else column is None
        if analysis not in TARGET_ANALYSES or not expected_column:
            return Unavailable.MISSING
        evidence = explorations.verify_body(header)
        if evidence is None:
            return Unavailable.MISSING
        try:
            record = canonical.loads(evidence.data)
        except InvalidInputError:
            return Unavailable.MISSING
        if not isinstance(record.get("values"), dict) or canonical.dumps(record) != evidence.data:
            return Unavailable.MISSING
        if identifier == latest_id:
            count = record["values"].get(TARGET_LOOK_COUNT)
            if type(count) is not int or count < 1:
                return Unavailable.MISSING
            if count != len(expected_ids):
                return Unavailable.STALE
        activities[identifier] = f"eda.{analysis}:{column}" if column else f"eda.{analysis}"
    if activities.keys() != expected:
        return Unavailable.MISSING
    return TargetLookEvidence(latest_id, tuple(sorted(set(activities.values()))))


def preparation_receipts_match(
    entries: Sequence[Mapping], evidence: tuple[tuple[str, Mapping], Mapping[str, tuple[str, Mapping]]],
) -> bool:
    """Verify the selected target-free receipts in the journal before a Preparation Decision."""
    quality, distributions = evidence
    selected = (quality, *distributions.values())
    expected = {
        explorations.ExplorationWrite(identifier, record["request_id"], False) for identifier, record in selected
    }
    cited = {write.identifier for write in expected}
    requests = {write.request for write in expected}
    if len(cited) != len(selected) or len(requests) != len(selected):
        return False
    recorded = [
        write for write in explorations.completed_writes(entries, require_exact_marks=True)
        if write.identifier in cited or write.request in requests
    ]
    return len(recorded) == len(expected) and set(recorded) == expected


def preparation_evidence(
    study: Path, spec: dict, entries: Sequence[Mapping], *, development_sha256: str,
    distribution_columns: Sequence[str], marked_only: bool = False, allow_partial: bool = False,
    selected_only: bool = False,
) -> tuple[tuple[str, dict], dict[str, tuple[str, dict]]] | None:
    """Resolve current target-free analyses or retain a verified Quality prefix for resumption."""
    evaluator.refuse_protected(spec, stage="artifact")
    problem = IntegrityError("ARTIFACT_INTEGRITY", "The current preparation evidence could not be verified.", stage="artifact")
    retained_specs = {kept["revision"]: kept for kept in revisions.revision_specs(study)}
    quality = ("quality", None)
    required = {quality, *(("distribution", column) for column in distribution_columns)}
    selected = {}
    writes = explorations.completed_writes(entries, require_exact_marks=marked_only)
    for write in reversed(tuple(writes)):
        if write.reads_target is True:
            continue
        if marked_only and write.identifier is not None and write.reads_target is None:
            continue
        header = explorations.read_header(study, write, retained_specs)
        if header is None:
            raise problem
        metadata = header.metadata
        current = metadata["study_revision"] == spec["revision"]
        analysis, column = metadata["analysis"], metadata["column"]
        purpose = analysis, column
        if current and ((analysis == "quality" and column is not None) or (analysis == "distribution" and not column)):
            raise problem
        wanted = current and purpose in required
        if wanted and metadata["development_sha256"] != development_sha256:
            raise problem
        if selected_only and not wanted:
            continue
        evidence = explorations.verify_body(header)
        if evidence is None:
            raise problem
        if not wanted:
            continue
        record = explorations.structural_record(evidence)
        if record is None or record["values"].get("partition") != DEV or record["values"].get("target_read", False) is not False:
            raise problem
        selected[purpose] = (write.identifier, record)
        required.remove(purpose)
        if not required:
            break
    if quality not in selected or (required and not allow_partial):
        return None
    return selected[quality], {name: selected["distribution", name] for name in distribution_columns if ("distribution", name) in selected}


def current_split(
    study: Path, spec: Mapping, declaration: Mapping, entries: Sequence[Mapping], *, development_sha256: str,
    preparation_columns: Sequence[str] = (), selected_only: bool = False,
) -> str | None:
    """Resolve an authenticated target-free split of the active Development partition."""
    evaluator.refuse_protected(spec, stage="artifact")
    problem = IntegrityError("ARTIFACT_INTEGRITY", "The current split evidence could not be verified.", stage="artifact")
    retained_specs = {kept["revision"]: kept for kept in revisions.revision_specs(study)}
    membership = declaration["memberships"]
    # The split search crosses newer structural writes before the preparation read can check them.
    pending = {("quality", None), *(("distribution", column) for column in preparation_columns)} if preparation_columns else set()
    writes = explorations.completed_writes(entries, require_exact_marks=bool(preparation_columns))
    for write in reversed(tuple(writes)):
        if write.identifier is None:
            raise problem
        if write.reads_target is not False:
            continue
        header = explorations.read_header(study, write, retained_specs)
        if header is None:
            raise problem
        metadata = header.metadata
        current = metadata["study_revision"] == spec["revision"]
        analysis, column = metadata["analysis"], metadata["column"]
        wanted = current and analysis == "split"
        purpose = analysis, column
        preparing = current and purpose in pending
        if (wanted or preparing) and metadata["development_sha256"] != development_sha256:
            raise problem
        if current and ((wanted or preparation_columns and analysis == "quality") and column is not None):
            raise problem
        if selected_only and not (wanted or preparing):
            continue
        evidence = explorations.verify_body(header)
        if evidence is None:
            raise problem
        if preparing:
            pending.remove(purpose)
        if not wanted:
            continue
        record = explorations.structural_record(evidence)
        values = record["values"] if record is not None else {}
        facts = {
            "order_column": declaration["split_order_column"],
            "n_rows": membership[DEV], "folds": membership["folds"], "public_check_rows": membership[PUBLIC_CHECK],
        }
        if metadata["rows_read"] != membership[DEV] or any(values.get(key) != expected for key, expected in facts.items()):
            raise problem
        return write.identifier
    return None
