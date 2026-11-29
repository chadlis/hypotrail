"""Named text bindings for the tabular Study journey."""

from collections.abc import Mapping, Sequence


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


def sample_note_fields(sample_rows_in_words: str, discover_step: int) -> dict[str, str | int]:
    """Bind the displayed sample count and the position of its journey step."""
    return {"sample_rows_in_words": sample_rows_in_words, "discover_step": discover_step}


def automatic_review_fields(what: str, words: str) -> dict[str, str]:
    """Bind the decision label and recorded value wording."""
    return {"decision": what, "value": words}


def automatic_named_fields(named: str) -> dict[str, str]:
    """Bind a reviewed phrase naming the findings."""
    return {"names": named}


def automatic_listed_fields(listed: Sequence[str]) -> dict[str, str]:
    """Bind the ordered descriptions of the compared configurations."""
    return {"comparisons": "; ".join(listed)}


def automatic_advice_fields(advice: str) -> dict[str, str]:
    """Bind the derived comparison advice."""
    return {"advice": advice}


def automatic_programme_fields(titles: Sequence[str]) -> dict[str, str]:
    """Bind the ordered titles of the automatic steps."""
    return {"steps": "; ".join(titles)}


def automatic_model_fields(name: str, rule: str) -> dict[str, str]:
    """Bind the model label and optional rule suffix."""
    return {"model": name, "rule": rule}


def automatic_reference_fields(base: tuple[str, str]) -> dict[str, str]:
    """Bind the formatted reference figure."""
    return {"reference_figure": base[1]}


def automatic_next_review_fields(first: str) -> dict[str, str]:
    """Bind the first decision waiting for review."""
    return {"first_decision": first}


def automatic_next_fields(message: str) -> dict[str, str]:
    """Bind the next action's own wording."""
    return {"message": message}


def automatic_run_context_fields(payload: Mapping[str, object]) -> dict[str, object]:
    """Bind the recorded revision and selected Study label."""
    return {"revision": payload.get("revision"), "study": payload.get("study")}


def _k_folds(action: Mapping[str, object]) -> int | None:
    recommended = action.get("recommended")
    for value in (action.get("default_value"), recommended.get("value") if isinstance(recommended, Mapping) else None):
        folds = value.get("folds") if isinstance(value, Mapping) else None
        if isinstance(folds, int) and not isinstance(folds, bool) and folds > 1:
            return folds
    return None


def split_question_fields(action: Mapping[str, object]) -> dict[str, int | None]:
    """Bind the fold count in the proposed cross-validation question."""
    return {"folds": _k_folds(action)}


def question_follow_up_fields(junior_message: str) -> dict[str, str]:
    """Bind the original question that follows a run."""
    return {"question": junior_message}


def dropped_group_fields(variant: Mapping[str, str]) -> dict[str, str | None]:
    """Bind the group named in the variant's recorded options."""
    return {"group": variant.get("group")}


def eda_rare_category_variant(displayed_count: str) -> str:
    """Use the singular wording when the displayed count is one."""
    return "one" if displayed_count == "1" else "several"


def eda_request_question_variant(activity: str) -> str:
    """Choose the wording for a distribution or target mean request."""
    return "distribution" if activity == "eda.distribution" else "mean_by"
