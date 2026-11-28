"""Validate supplied assignment bytes against a schema-checked Workload pin."""

import csv
import io
from collections.abc import Mapping

from hypotrail.core.canonical import sha256_hex
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK


def _development_fold(text: str, total: int) -> int:
    try:
        fold = int(text)
    except ValueError:
        raise ValueError("A development fold is invalid.") from None
    if not 1 <= fold <= total or str(fold) != text:
        raise ValueError("A development fold is invalid.")
    return fold


def validate_memberships(raw: bytes, pin: Mapping) -> None:
    """Check the pinned CSV without returning any row information.

    The caller supplies both the bytes and validated declaration metadata. No
    paths, identifiers, or fields from the assignment enter a refusal.
    """
    if sha256_hex(raw) != pin["sha256"]:
        raise ValueError("The assignment does not match its pinned SHA-256.")

    counts = {DEV: 0, PUBLIC_CHECK: 0}
    seen = set()
    folds = set()
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
        if next(rows, None) != ["row_id", "partition", "fold"]:
            raise ValueError("The assignment header is invalid.")
        for row in rows:
            if len(row) != 3:
                raise ValueError("An assignment row is malformed.")
            row_id, partition, fold = row
            if not row_id or row_id != row_id.strip():
                raise ValueError("An assignment row is malformed.")
            if row_id in seen:
                raise ValueError("An assignment row is listed more than once.")
            seen.add(row_id)

            if partition not in counts:
                raise ValueError("An assignment Partition role is invalid.")
            counts[partition] += 1
            if partition == DEV:
                folds.add(_development_fold(fold, pin["folds"]))
            elif fold:
                raise ValueError("A public_check row has a fold.")
    except (UnicodeDecodeError, csv.Error):
        raise ValueError("The assignment is not valid UTF-8 CSV.") from None

    if any(count != pin[role] for role, count in counts.items()):
        raise ValueError("The assignment does not match its pinned Partition counts.")
    if len(folds) != pin["folds"]:
        raise ValueError("The assignment does not cover every development fold.")
