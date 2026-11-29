"""Read the pinned development-only export supplied to the tabular Track."""

import csv
import io
import math
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from hypotrail.core import artifacts, canonical
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.partitions import DEV


@dataclass(frozen=True)
class Development:
    ids: tuple[str, ...]
    folds: tuple[int, ...]
    rows: tuple[dict, ...]
    digest: str
    population: dict


def _read_file(*, expected_digest: str | None = None) -> tuple[bytes, str]:
    origin = os.environ.get("HYPOTRAIL_TABULAR_DEV_FILE")
    pin = os.environ.get("HYPOTRAIL_TABULAR_DEV_SHA256")
    if not origin or not pin:
        raise IntegrityError("DATA_MISSING", "The pinned development export was not supplied.", stage="integrity")
    if expected_digest is not None and pin != expected_digest:
        raise IntegrityError("DATA_INTEGRITY", "The development export pin differs from the recorded digest.", stage="integrity")
    file = Path(origin)
    try:
        resolved = file.resolve(strict=True)
        if not file.is_absolute() or any((folder / ".git").exists() for folder in resolved.parents):
            raise OSError
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(file, flags), "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise OSError
            raw = source.read()
    except (OSError, ValueError, RuntimeError):
        raise IntegrityError("DATA_MISSING", "The private development export is unreadable.", stage="integrity") from None
    if canonical.sha256_hex(raw) != pin:
        raise IntegrityError("DATA_INTEGRITY", "The development export does not match its SHA-256.", stage="integrity")
    return raw, pin


def _value(cell: str, kind: str, *, target: bool) -> float | str | None:
    if not cell and not target:
        return None
    if kind in ("numeric", "integer"):
        number = float(cell)
        if not math.isfinite(number) or (kind == "integer" and not number.is_integer()):
            raise ValueError
        return number
    if target:
        raise ValueError
    return cell


def read(study: Path, spec: dict, declaration: dict, *, expected_digest: str | None = None) -> Development:
    """Verify the export's identity and exact development membership before conversion."""
    population = next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships")
    memberships = artifacts.read_verified(study, population)
    assignments = csv.DictReader(io.StringIO(memberships.decode("utf-8"), newline=""))
    expected = {row["row_id"]: row["fold"] for row in assignments if row["partition"] == DEV}
    raw, digest = _read_file(expected_digest=expected_digest)
    columns = declaration["columns"]
    target = declaration["target_column"]
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
        fields = reader.fieldnames or []
        if fields[:2] != ["row_id", "fold"] or len(set(fields)) != len(fields) or set(fields[2:]) != columns.keys():
            raise ValueError
        rows = list(reader)
        if len(rows) != len(expected) or {row["row_id"]: row["fold"] for row in rows} != expected:
            raise ValueError
        if any(None in row or any(cell is None for cell in row.values()) for row in rows):
            raise ValueError
        cells = tuple({name: _value(row[name], column["type"], target=name == target) for name, column in columns.items()} for row in rows)
    except (ValueError, csv.Error):
        raise IntegrityError("DATA_INTEGRITY", "The export does not match the declared development rows and folds.", stage="integrity") from None
    return Development(tuple(row["row_id"] for row in rows), tuple(int(row["fold"]) for row in rows), cells, digest, population)
