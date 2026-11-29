"""Project development looks from the Study's completed exploration Writes."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from hypotrail.core import artifacts, evaluator, explorations, revisions, study_write, write_journal
from hypotrail.core.errors import IntegrityError
from hypotrail.core.explorations import record_path
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK


_LEGACY_ANALYSES = {b"data_card", b"split", b"quality", b"distribution", b"correlation"}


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


def target_looks(study: Path, entries: Sequence[Mapping]) -> int:
    """Count distinct target looks from completed exploration Writes in one journal prefix."""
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
    return sum(observed.values())


def preparation_evidence(
    study: Path, spec: dict, entries: Sequence[Mapping], *, development_sha256: str,
    distribution_columns: Sequence[str], marked_only: bool = False,
) -> tuple[tuple[str, dict], dict[str, tuple[str, dict]]] | None:
    """Resolve the current verified target-free analyses in a captured journal prefix."""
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
            return selected[quality], {name: selected["distribution", name] for name in distribution_columns}
    return None


def current_split(
    study: Path, spec: Mapping, declaration: Mapping, entries: Sequence[Mapping], *, development_sha256: str,
    preparation_columns: Sequence[str] = (),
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
