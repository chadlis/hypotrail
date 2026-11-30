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


PIN_ENV = "HYPOTRAIL_TABULAR_DEV_SHA256"


@dataclass(frozen=True)
class Development:
    ids: tuple[str, ...]
    folds: tuple[int, ...]
    rows: tuple[dict, ...]
    digest: str
    population: dict


@dataclass(frozen=True)
class ProjectedDevelopment:
    ids: tuple[str, ...]
    folds: tuple[int, ...]
    digest: str
    population: dict
    _packed: dict[str, dict[str, str]]
    _columns: dict
    _target: str

    def cells(self, ids: tuple[str, ...], columns: tuple[str, ...]) -> tuple[dict, ...]:
        """Decode and convert only the requested values from the verified CSV."""
        try:
            return tuple({
                name: _value(_utf8(self._packed[row][name]), self._columns[name]["type"], target=name == self._target)
                for name in columns
            } for row in ids)
        except (KeyError, ValueError):
            raise _invalid_export() from None


def _read_file(*, expected_digest: str | None = None) -> tuple[bytes, str]:
    origin = os.environ.get("HYPOTRAIL_TABULAR_DEV_FILE")
    pin = os.environ.get(PIN_ENV)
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


def assignments(study: Path, spec: dict, *, read_verified=None) -> tuple[dict[str, str], dict]:
    """Read the verified assignment and return only development IDs and fold labels."""
    population = next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships")
    memberships = (read_verified or artifacts.read_verified)(study, population)
    assignments = csv.DictReader(io.StringIO(memberships.decode("utf-8"), newline=""))
    return {row["row_id"]: row["fold"] for row in assignments if row["partition"] == DEV}, population


def _utf8(carrier: str) -> str:
    return carrier.encode("latin-1").decode("utf-8")


def _invalid_export() -> IntegrityError:
    return IntegrityError("DATA_INTEGRITY", "The export does not match the declared development rows and folds.", stage="integrity")


def project(study: Path, spec: dict, declaration: dict, *, expected_digest: str | None = None, read_verified=None) -> ProjectedDevelopment:
    """Verify the complete file and membership before making any value available."""
    expected, population = assignments(study, spec, read_verified=read_verified)
    raw, digest = _read_file(expected_digest=expected_digest)
    columns = declaration["columns"]
    try:
        # CSV delimiters and quoting are ASCII. Keep every value's bytes reversible until selected.
        reader = csv.DictReader(io.StringIO(raw.decode("latin-1"), newline=""), strict=True)
        fields = [_utf8(field) for field in reader.fieldnames or []]
        if fields[:2] != ["row_id", "fold"] or len(set(fields)) != len(fields) or set(fields[2:]) != columns.keys():
            raise ValueError
        reader.fieldnames = fields
        rows = list(reader)
        packed = {_utf8(row["row_id"]): row for row in rows if row["row_id"] is not None}
        if len(rows) != len(expected) or {key: row["fold"] for key, row in packed.items()} != expected:
            raise ValueError
        if any(None in row or any(cell is None for cell in row.values()) for row in rows):
            raise ValueError
    except (ValueError, csv.Error):
        raise _invalid_export() from None
    return ProjectedDevelopment(tuple(packed), tuple(int(expected[key]) for key in packed), digest, population, packed, columns, declaration["target_column"])


def read(study: Path, spec: dict, declaration: dict, *, expected_digest: str | None = None, read_verified=None) -> Development:
    """Read every field for fitting and Assessment of development results."""
    export = project(study, spec, declaration, expected_digest=expected_digest, read_verified=read_verified)
    return Development(export.ids, export.folds, export.cells(export.ids, tuple(declaration["columns"])), export.digest, export.population)
