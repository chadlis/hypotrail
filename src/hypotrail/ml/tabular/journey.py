"""Named text bindings for the tabular Study journey."""

from collections.abc import Mapping


def duplicate_counts(out: Mapping[str, int]) -> dict[str, int]:
    """Bind the duplicate row and group counts from a quality result."""
    return {"rows": out["n_rows"], "groups": out["n_groups"]}


def development_row_count(value: object) -> int | None:
    """Choose the data-card count branch when the Study supplies an integer."""
    return value if isinstance(value, int) else None


def metric_claim_fields(
    statement: Mapping[str, str], metric: str, shown: str,
) -> dict[str, str]:
    """Bind the metric identifier, population wording, and formatted evidence."""
    return {
        "metric": metric,
        "population": statement.get("population", "the stated population"),
        "shown": shown,
    }


def comparison_claim_fields(
    statement: Mapping[str, str], shown: str,
) -> dict[str, str | None]:
    """Bind the reference model and formatted paired difference."""
    return {"reference_model": statement.get("reference_model"), "shown": shown}


def criterion_claim_fields(
    statement: Mapping[str, str], shown: str,
) -> dict[str, str]:
    """Bind the assessment status and formatted criterion evidence."""
    return {"status": statement.get("status", "undetermined"), "shown": shown}


def folds_aria_variant(sealed: str) -> str:
    return "with_sealed" if sealed else "without_sealed"


def summary_axis_variant(target: str, unit: str) -> str:
    return "with_unit" if unit and unit != target else "without_unit"


def trend_axis_variant(k: str) -> str:
    return "with_bins" if k else "without_bins"
