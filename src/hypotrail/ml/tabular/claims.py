"""Defensibility and claims of a tabular Study (T19c), derived at read from its records.

`defensible` is the journey read's `pills.defensible`: the old engine's limits of `not_yet_defensible`, in the
summary's order, each with its severity, the pill's state and count, and the five ordered points of its checklist.
It is ported from the pinned old engine (`4ef4925`): `state.not_yet_defensible` and `view._governance_limits` for the
limits, `view.SUMMARY_PRIORITY` for their order, `audience.LIMIT_SEVERITY` and `panel_digest.defensibility` /
`checklist` for the severities, the state, the count and the points. The texts are the old junior texts, ported into
`journey/texts.json` (`python.defensibility.limits`, `python.audience.guide_status`).

Ported limits: `unconfirmed_decisions`, `validation_is_not_independent`, `public_data_already_explored`,
`grouped_split_unsupported`, `conclusion_outdated`, `stale_results`, `no_causality`, `workbench_not_tracked` and
`final_test_sealed`. Not derived yet (the walk reaches none of them): `changed_after_final_test` for a final-test pill
that reads "changed", `uncertain_features_included`, `delegated_decisions`, `automatic_decisions_to_review`,
`open_holds`, `inconclusive_without_choice`, `final_test_opening_interrupted`, `verdict_contradicts_criterion`,
`no_time_or_entity_identifier` and `interrupted_executions`.

`claims` is the end's table "What the study can claim": the conclusion as recorded, each Configuration's development
and final-test error with its interval, the chosen one's difference from the reference, and the criterion on each
side, as the old panel's `devFinal` (`views/figures.js`) drew them from the digest's evidence and
`criterion_configurations`. It is null until the conclusion's Decision applies.

Every figure is a cited cell of a Comparison record (record ID and path), formatted here: a client formats no number.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

from ...core import decisions
from ...core.cite import fmt_number

# The decisions of a regression study, in the old engine's order (`state.decision_ids`).
DECISIONS = (
    "prediction_time", "feature_availability", "split", "error_metric", "success_criterion", "preprocessing",
    "model_variant", "model_choice", "final_test", "conclusion",
)
# `view.SUMMARY_PRIORITY`: the summary's order of the limits; an id it does not list keeps its place after them.
SUMMARY_PRIORITY = (
    "sources_changed", "interrupted_executions", "automatic_decisions_to_review", "final_test_opened_automatically",
    "open_holds", "changed_after_final_test", "final_test_opening_interrupted", "verdict_contradicts_criterion",
    "verdict_keeps_baseline_against_criterion", "conclusion_outdated", "result_integrity", "adopted_rule_not_evaluated",
    "capacity_exceeds_validation", "small_validation_partition", "code_changed", "stale_results",
    "inconclusive_without_choice", "delegated_decisions", "unconfirmed_decisions", "uncertain_features_included",
    "high_cardinality_grouping", "delayed_labels_excluded", "validation_is_not_independent", "final_test_sealed",
)
BLOCKING, CAVEAT, NOT_FINAL, CONTEXT = "blocking", "caveat", "not_final", "context"
# `audience.LIMIT_SEVERITY`; an id it does not list is a caveat.
LIMIT_SEVERITY = {
    "sources_changed": BLOCKING, "result_integrity": BLOCKING, "interrupted_executions": BLOCKING,
    "stale_results": BLOCKING, "code_changed": BLOCKING, "automatic_decisions_to_review": BLOCKING,
    "open_holds": BLOCKING, "conclusion_outdated": BLOCKING, "changed_after_final_test": BLOCKING,
    "final_test_opening_interrupted": BLOCKING, "inconclusive_without_choice": BLOCKING,
    "adopted_rule_not_evaluated": BLOCKING, "verdict_contradicts_criterion": BLOCKING,
    "uncertain_features_included": CAVEAT, "delegated_decisions": CAVEAT, "small_validation_partition": CAVEAT,
    "capacity_exceeds_validation": CAVEAT, "high_cardinality_grouping": CAVEAT, "grouped_split_unsupported": CAVEAT,
    "delayed_labels_excluded": CAVEAT, "capacity_assumed_for_exercise": CAVEAT,
    "verdict_keeps_baseline_against_criterion": CAVEAT, "data_contingent_preprocessing": CAVEAT,
    "final_test_opened_automatically": CAVEAT,
    "unconfirmed_decisions": NOT_FINAL, "final_test_sealed": NOT_FINAL, "validation_is_not_independent": NOT_FINAL,
    "public_data_already_explored": CONTEXT, "no_time_or_entity_identifier": CONTEXT, "no_causality": CONTEXT,
    "workbench_not_tracked": CONTEXT,
}
# `panel_digest.CHECKLIST_IDS`, in order.
POINTS = ("framing_in_your_words", "model_chosen_by_you", "final_test_opened_once", "conclusion_written", "no_stale_figure")
_BASELINE = "mean_baseline"


def _join(words: Sequence[str]) -> str:
    """`audience.join` in English."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _limits(steps: Mapping, declaration: Mapping, final_test: Mapping, copy: Mapping,
            automatic_review: str | None = None, held_conditions: str | None = None) -> list[dict]:
    """The limits, in the order `state.not_yet_defensible` then `view._governance_limits` give them."""
    rows = {row["step"]: row for row in steps["list"]}
    texts = copy["defensibility"]["limits"]
    status = copy["audience"]["guide_status"]
    items = []
    if automatic_review is not None:
        items.append({"id": "automatic_decisions_to_review", "text": automatic_review})
    if held_conditions is not None:
        items.append({"id": "open_holds", "text": held_conditions})
    unconfirmed = [step for step in DECISIONS if step in rows and rows[step]["decision"] is None]
    if unconfirmed:
        # Blocking when one of them was reopened (`panel_digest._severity`): it waits for a new answer.
        items.append({
            "id": "unconfirmed_decisions",
            "text": status["unconfirmed"].format(decisions=_join([copy["audience"]["decision_words"][d] for d in unconfirmed])),
            "blocking": any(rows[step]["reopened"] for step in unconfirmed),
        })
    # The split is a cross-validation once the declared folds are proposed or adopted: the old engine read the split's
    # value, proposed at its pause or confirmed after it.
    split = rows.get("split")
    folds = bool(declaration["memberships"].get("folds")) and split is not None and (
        split["decision"] is not None or split["state"] == "current"
    )
    words = texts if folds else texts["partition"]
    items.append({"id": "validation_is_not_independent", "text": words["validation_is_not_independent"]})
    # The old case declared its prior exposure. A tabular Workload names a published dataset (`data_source` is
    # required), so this limit holds for every tabular Study.
    if declaration["data_source"].get("dataset_id"):
        items.append({"id": "public_data_already_explored", "text": texts["public_data_already_explored"]})
    group = next((name for name, column in declaration["columns"].items() if column.get("role") == "group_id"), None)
    if group is not None:
        items.append({"id": "grouped_split_unsupported", "text": words["grouped_split_unsupported"].format(column=group)})
    # The old engine made the development diagnostics of the Models step stale when the Variants Decision was first
    # confirmed ("model_variant confirmed for the first time"), and kept them listed once recomputed. A stale result
    # reaches the person, and blocks, only when a Decision's value names it (`state.cited_stale_results`): a Decision
    # of this Track records an option, never a record ID, so it stays a caveat.
    variants, models = rows.get("model_variant"), rows.get("models")
    if variants and variants["decision"] is not None and models and models["results"]:
        items.append({"id": "stale_results", "text": status["stale_results"], "cited": False})
    conclusion = rows.get("conclusion")
    if conclusion is not None and conclusion["reopened"]:
        # The conclusion came back after a Decision it summarizes changed (the old `reconfirm_required`).
        items.append({"id": "conclusion_outdated", "text": status["conclusion_outdated"]})
    items.append({"id": "no_causality", "text": texts["no_causality"]})
    items.append({"id": "workbench_not_tracked", "text": texts["workbench_not_tracked"]})
    # The old engine also required its post-WP-B1 decisions (`has_wp_b1_decisions`), which every Study of this Track has.
    if final_test["state"] == "sealed":
        items.append({"id": "final_test_sealed", "text": texts["final_test_sealed"]})
    rank = {name: index for index, name in enumerate(SUMMARY_PRIORITY)}
    return sorted(items, key=lambda item: rank.get(item["id"], len(SUMMARY_PRIORITY)))


def _severity(item: Mapping) -> str:
    if item["id"] == "stale_results":
        return BLOCKING if item["cited"] else CAVEAT
    if item.get("blocking"):
        return BLOCKING
    return LIMIT_SEVERITY.get(item["id"], CAVEAT)


def defensible(steps: Mapping, declaration: Mapping, final_test: Mapping, copy: Mapping, *,
               detailed: bool = True, automatic_review: str | None = None, held_conditions: str | None = None) -> dict:
    """`pills.defensible`: `{state, count, items, points}` from the step view, the Workload and the final-test pill.

    `state` is `warn` while a limit blocks, `limits` once every step is done, `pending` before; `count` counts the
    caveats at the end, else every limit that is not context. Without `detailed`, `items` and `points` are empty.
    """
    limits = _limits(steps, declaration, final_test, copy, automatic_review, held_conditions)
    items = [{"id": item["id"], "severity": _severity(item), "text": item["text"]} for item in limits]
    severities = [item["severity"] for item in items]
    state = "warn" if BLOCKING in severities else "limits" if steps["current"] is None else "pending"
    count = severities.count(CAVEAT) if state == "limits" else sum(severity != CONTEXT for severity in severities)
    stale_cited = any(item["id"] == "stale_results" and item["cited"] for item in limits)
    done = {
        # The old checklist read `basis` at the top of each Decision of its view (`panel_digest._own_words`), where
        # the view keeps it under `confirmation` (`view._decisions`): these three points never tick in the approved
        # reference, and the port keeps them so.
        "framing_in_your_words": False,
        "model_chosen_by_you": False,
        "final_test_opened_once": final_test["state"] == "opened",
        "conclusion_written": False,
        "no_stale_figure": not stale_cited,
    }
    if not detailed:
        return {"state": state, "count": count, "items": [], "points": []}
    return {"state": state, "count": count, "items": items, "points": [{"id": point, "done": done[point]} for point in POINTS]}


def _number(value: float, signed: bool = False) -> str:
    return f'{"+" if signed and value > 0 else ""}{fmt_number(value, "f2")}'


def _cell(record: Mapping, side: str, metric: str) -> dict:
    """One error with its interval: `point [low ; high]`, cited to its Comparison."""
    model = record["tabular"]["models"][side]
    value, interval = model[metric], model["intervals"][metric]
    return {
        "text": f'{_number(value)} [{_number(interval["low"])} ; {_number(interval["high"])}]',
        "value": value, "low": interval["low"], "high": interval["high"],
        "path": f"tabular.models.{side}.{metric}", "record_id": record["comparison_id"], "format": "f2",
    }


def _difference(record: Mapping, metric: str) -> dict:
    """The candidate's error minus the reference's, with its paired interval."""
    delta = record["tabular"]["differences"][metric]
    return {
        "text": f'{_number(delta["point"], True)} [{_number(delta["low"], True)} ; {_number(delta["high"], True)}]',
        "value": delta["point"], "low": delta["low"], "high": delta["high"],
        "path": f"tabular.differences.{metric}.point", "record_id": record["comparison_id"], "format": "f2",
    }


def _interval(record: Mapping) -> dict:
    """How the intervals of the claims were computed: the old end chart names the bootstrap and its level (#574 item 3)."""
    tabular = record["tabular"]
    return {"kind": "bootstrap", "level": tabular["level"], "replicates": tabular["replicates"]}


def _criterion(criterion: Mapping | None, record: Mapping, configuration: str, metric: str) -> dict:
    """The criterion on one side: its status and its bound, the reference's error less the minimum share."""
    from .journey import criterion_assessment

    status = criterion_assessment(criterion, record, configuration=configuration)["status"]
    reference = record["tabular"]["models"]["control"][metric]
    minimum = criterion["min_share"] if criterion is not None else None
    bound = None if minimum is None else reference * (1 - minimum)
    return {"status": status, "words": _criterion_words(criterion, metric), "bound": None if bound is None else {
        "text": _number(bound), "value": bound, "reference": reference, "minimum": minimum,
        "path": f"tabular.models.control.{metric}", "record_id": record["comparison_id"], "format": "f2",
    }}


def _criterion_words(criterion: Mapping | None, metric: str) -> str | None:
    """The engine's words for the criterion on the final test, as the old end screen's line said it (#574 item 1)."""
    from .journey import _catalog

    if criterion is None:
        return None
    texts = _catalog("texts")["python"]["criterion"]
    error = texts["final_error"].format(metric=metric.upper())
    words = texts["relative_minimum"].format(error=error, minimum_percent=round(100 * criterion["min_share"]))
    bar = criterion.get("business_max_error")
    return words + (texts["business_bar"].format(business_bar=fmt_number(bar, "f1")) if bar else "")


def claims(study: Path, steps: Mapping, declaration: Mapping, comparison: Mapping | None) -> dict | None:
    """"What the study can claim" once the conclusion's Decision applies, else null."""
    from ...core import study as layout
    from .journey import applied_criterion, error_measure

    rows = {row["step"]: row for row in steps["list"]}
    concluded = rows.get("conclusion", {}).get("decision")
    if comparison is None or comparison.get("conclusion") is None or concluded is None:
        return None
    decision = next(
        row for row in decisions.history(study, question_id="journey:conclusion")
        if row["decision_id"] == concluded["decision_id"]
    )
    records = {record["comparison_id"]: record for record in layout.comparison_records(study)}
    chosen = comparison["conclusion"]["configuration"]
    # The candidates in the order the study fitted them, the linear model then the variants (`devFinal` keeps it).
    compared = comparison["choice"]["by_candidate"]
    development = {name: records[compared[name]] for name in ("linear", *comparison["choice"]["variants"])}
    criterion = applied_criterion(declaration, steps)
    # The old end table reads the error measure of the study (`devFinal`, `metricId`): the adopted one, MAE by default.
    metric = error_measure(declaration, (rows.get("error_metric", {}).get("decision") or {}).get("option_id"))
    conclusion = {
        "decision_id": decision["decision_id"], "verdict": decision["option_id"], "text": decision["option"],
        "channel": decision["words"]["channel"],
    }
    if comparison["conclusion"]["comparison"] is None:
        # The reference was chosen and the final test stays sealed: development errors only, no difference to claim.
        configurations = [
            {"configuration": name, "chosen": False, "development": _cell(record, "candidate", metric), "final": None}
            for name, record in development.items()
        ]
        configurations.append({
            "configuration": _BASELINE, "chosen": True, "development": _cell(development["linear"], "control", metric), "final": None,
        })
        return {
            "conclusion": conclusion, "metric": metric, "unit": declaration["target_unit"],
            "configurations": configurations, "difference": None, "criterion": None,
            "interval": _interval(development["linear"]),
        }
    final = records[comparison["conclusion"]["comparison"]]
    configurations = [
        {"configuration": name, "chosen": name == chosen, "development": _cell(record, "candidate", metric),
         "final": _cell(final, "candidate", metric) if name == chosen else None}
        for name, record in development.items()
    ]
    configurations.append({
        "configuration": _BASELINE, "chosen": False, "development": _cell(development[chosen], "control", metric),
        "final": _cell(final, "control", metric),
    })
    return {
        "conclusion": conclusion,
        "metric": metric,
        "unit": declaration["target_unit"],
        "configurations": configurations,
        "interval": _interval(final),
        "difference": {"configuration": chosen, "development": _difference(development[chosen], metric), "final": _difference(final, metric)},
        "criterion": {
            "development": _criterion(criterion, development[chosen], chosen, metric),
            "final": _criterion(criterion, final, chosen, metric),
        },
    }
