"""Project development looks from the Study's completed exploration Writes."""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from hypotrail.core import artifacts, study_write, write_journal
from hypotrail.core.errors import IntegrityError


_LEGACY_ANALYSES = {b"data_card", b"split", b"quality", b"distribution", b"correlation"}


def record_path(identifier: str) -> str:
    if re.fullmatch(r"exploration-[0-9a-f]{64}", identifier) is None:
        raise IntegrityError("ARTIFACT_INTEGRITY", "The journal names an invalid exploration ID.", stage="artifact")
    return f"{study_write.EXPLORATIONS_DIR}/{identifier}.json"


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
