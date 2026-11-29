"""Cite early tabular journey slots from supplied exploration records."""

from collections.abc import Mapping
import json
from math import isfinite
from pathlib import Path

from hypotrail.core import canonical
from hypotrail.core.cite import CitedValue, ReferenceKind, Resolver, Unavailable, parse_path
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.partitions import DEV


_SLOTS = Path(__file__).with_name("journey") / "slots.json"


def _invalid_exploration() -> IntegrityError:
    return IntegrityError("ARTIFACT_INTEGRITY", "The selected exploration does not match its citation.", stage="artifact")


def exploration_resolver(revision: str, records: Mapping[str, tuple[Mapping, Mapping]]) -> Resolver:
    """Bind receipt/record pairs selected and verified by the caller for a captured revision."""
    slots = json.loads(_SLOTS.read_bytes())

    def resolve(kind: ReferenceKind, legacy: str, path: str) -> CitedValue | Unavailable:
        selector = slots.get(legacy)
        if kind != "slot" or selector is None or selector["read"] != "explore" or legacy not in records:
            return Unavailable.MISSING
        actual = selector["paths"].get(path)
        if actual is None:
            return Unavailable.MISSING
        try:
            keys = parse_path(actual)
        except ValueError:
            return Unavailable.MISSING
        if len(keys) != 2 or keys[0] != "values":
            return Unavailable.MISSING

        receipt, record = records[legacy]
        if record.get("partition") != DEV:
            return Unavailable.MISSING
        recorded_revision = record.get("study_revision")
        if not isinstance(recorded_revision, str) or not recorded_revision:
            raise _invalid_exploration()
        if recorded_revision != revision:
            return Unavailable.STALE
        values = record.get("values")
        if isinstance(values, Mapping) and values.get("partition", DEV) != DEV:
            return Unavailable.MISSING
        record_id = receipt.get(selector["record_id"])
        if record.get("analysis") != selector["analysis"] or record.get("column", ...) != selector["column"]:
            raise _invalid_exploration()
        try:
            expected_id = f"exploration-{canonical.digest(record)}"
        except InvalidInputError:
            raise _invalid_exploration() from None
        if record_id != expected_id:
            raise _invalid_exploration()

        value = values.get(keys[1]) if isinstance(values, Mapping) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or (
            isinstance(value, float) and not isfinite(value)
        ):
            return Unavailable.MISSING
        return CitedValue(value, actual, record_id)

    return resolve
