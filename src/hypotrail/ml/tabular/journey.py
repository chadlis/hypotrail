"""Named text bindings for the tabular Study journey."""

from collections.abc import Mapping


def duplicate_counts(out: Mapping[str, int]) -> dict[str, int]:
    """Bind the duplicate row and group counts from a quality result."""
    return {"rows": out["n_rows"], "groups": out["n_groups"]}
