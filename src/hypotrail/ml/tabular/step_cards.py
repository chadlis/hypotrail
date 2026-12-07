"""The panel parts of the Track's journey read: the step cards, the path's value words, the screen's glossary, the
predictions of the current step and the recorded variants (spec v2 §2.2, §5; D-627).

Ported from hypotrail/hypotrail@4ef4925, framework/mlkit/study/step_cards.py (the cards and their fillers),
panel_digest.py:446-474 (the path lines), cmd_explain.py:183-249 (the glossary examples and the predictions) and
trials.py:591-613 (the selection's optimism). Every number of a text is a cited segment: a value of a record of the
Study (an exploration, an Assessment, a Comparison, a Decision), of the frozen Workload declaration, or one of the
engine constants of the old cards' made-up illustrations. A value derived at read (the fold errors, the
one-standard-error rule, the development diagnostics) cites the Comparison or Assessment it is derived from.

Nothing here writes, locks or records an Exposure. A chart backed by a result gets its `chart_data` from the records
the step cites, and holds counts and aggregates only: the sample's rows are served by the `data` part alone, and
never in a chat answer (spec v2 §4.4 a).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
import math
import re
import statistics

from ...core import canonical, explorations
from ...core import study as layout
from ...core.cite import CitedValue, NamedValue, Segment, Unavailable, fill, fmt_number, parse_path
from ...core.errors import InvalidInputError
from ...core.journey import adoption_label
from ..partitions import DEV, PUBLIC_CHECK

SCHEMA = "step-cards/1"
STEP_KEYS = ("step", "n", "name", "short", "moment", "state", "picture", "prepares", "questions", "no_chart", "limit",
             "next", "decision")
QUESTION_KEYS = ("id", "n", "text", "source", "chart", "chart_data", "other_charts", "frame", "status", "result_id",
                 "result_revision", "reading", "cites", "verdict", "folds")
DECISION_KEYS = ("decision_id", "words", "basis", "who")

# The engine constants of the old cards' made-up examples and reading rules (step_cards.py:61-68), cited as `engine`.
ENGINE = "engine"
METRIC_EXAMPLE_ERRORS = (1, 1, 1, 1, 6)
CRITERION_EXAMPLE_REFERENCE = 7.0
DEFAULT_MIN_SHARE = 0.1
RESIDUAL_SHAPE_MIN = 1.0
DRIFT_BOUND = 1.0
SHAPE_RULES = ("signed_log", "cap_extreme_tail")

# The case display content (journey/case_display.json), captured from the old tool's English walk of its pinned example assignment and
# cited under this record ID at its path in that file's `data`; no record of the Study holds it.
CASE_DISPLAY = "case_display"

_MODELS = "models"
_TRAIN_EDA = "train_eda"
_SLOT = {"linear": "fit.linear", "mean_baseline": "fit.baseline"}

# Block 1 of each step (step_cards.py:933-944): its picture's kind, and whether it is a made-up illustration.
PICTURES = {
    "discover_data": ("row_card", False), "prediction_time": ("moment_timeline", True),
    "feature_availability": ("variables_board", False), "split": ("partition_strip", False),
    "error_metric": ("error_gap", True), "success_criterion": ("criterion_bar", True),
    "structural_eda": ("quality_checks", True), "preprocessing": ("log_before_after", True),
    "train_eda": ("trend_reading", True), "models": ("mean_vs_line", True), "model_variant": ("line_misses_curve", True),
    "model_choice": ("one_se_rule", True), "final_test": ("sealed_once", False), "conclusion": ("dev_vs_final", True),
}

# The glossary ids each place of the panel's copy marks (the companion's media/terms.js MAP), by the step whose Now
# shows that place, and the GLOSSARY.md term an entry names "In Hypotrail" (D-627 item 4).
_MARKED = {
    "discover_data": ("final_test", "development_rows"),
    "structural_eda": ("distribution",), "preprocessing": ("distribution",),
    "train_eda": ("target_distribution",),
    "model_choice": ("paired_difference", "confidence_interval", "mae", "rmse"),
    "conclusion": ("paired_difference", "confidence_interval", "mae", "rmse"),
}
_LEDGER_TERMS = ("exposure", "selection_on_validation")
HYPOTRAIL_TERMS = {
    "confirmed_decision": "Decision", "exposure": "Exposure", "target_look": "Target look", "final_test": "Partition",
    "development_rows": "Partition", "validation_partition": "Partition", "mae": "Metric", "rmse": "Metric",
    "baseline": "Control", "paired_difference": "Comparison",
}


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text[:1].islower() else text


def _column(name: str) -> str:
    """A column as the old case display names it in a reading: its identifier with spaces."""
    return name.replace("_", " ")


def _join(words: Sequence[str]) -> str:
    return "".join(words) if len(words) < 2 else ", ".join(words[:-1]) + " and " + words[-1]


def _number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def segments_text(segments: Sequence[Segment] | str | None) -> str | None:
    """The visible text of a served text: a plain string, or the joined segments."""
    if segments is None or isinstance(segments, str):
        return segments
    return "".join(segment["text"] for segment in segments)


def _plain(segments: list[Segment]) -> str | list[Segment]:
    """A text with no cited number is served as a string (spec v2 §2.2)."""
    return segments_text(segments) if all("record_id" not in segment for segment in segments) else segments


def _filled(template: str, values: Mapping[str, NamedValue]) -> str | list[Segment]:
    return _plain(fill(template, lambda *_: Unavailable.MISSING, values=values))


class Evidence:
    """What the cards read, gathered once per journey read from the records the steps cite."""

    def __init__(self, study, spec, declaration, workload_id, steps, journal, comparison, measure, criterion, looks, copy):
        self.study, self.spec, self.declaration, self.workload_id = study, spec, declaration, workload_id
        self.steps, self.journal, self.comparison = steps, journal, comparison or {}
        self.measure, self.criterion, self.looks, self.copy = measure, criterion, looks, copy
        self.rows = {row["step"]: row for row in steps["list"]}
        self.unit = declaration["target_unit"]
        self.target = declaration["target_column"]
        self.dev = declaration["memberships"][DEV]
        self.sealed = declaration["memberships"][PUBLIC_CHECK]
        self._written = None
        # Values derived at read, by the record they are derived from and their path there (`derived.<name>`).
        self.derived: dict[str, dict[str, object]] = {}
        self._explorations = {}
        self._cache = {}

    # --- values of the declaration ---------------------------------------------------------------------------------

    def declared(self, path: str, value, fmt: str = "int") -> CitedValue:
        return CitedValue(value, path, self.workload_id, fmt)

    def dev_value(self) -> CitedValue:
        return self.declared(f"memberships.{DEV}", self.dev)

    def sealed_value(self) -> CitedValue:
        return self.declared(f"memberships.{PUBLIC_CHECK}", self.sealed)

    # --- the Study's records ---------------------------------------------------------------------------------------

    def revision(self, record_id: str | None) -> int | None:
        """The Write sequence of the completed write that recorded `record_id`."""
        if record_id is None:
            return None
        if self._written is None:
            from .comparison_steps import written_after

            self._written = written_after(self.journal, 0)
        return self._written.get(record_id)

    def exploration(self, identifier: str) -> dict | None:
        """Check the recorded Development access before opening an exploration body."""
        if identifier not in self._explorations:
            writes = self.cached("exploration_writes", lambda: {
                write.identifier: write for write in explorations.completed_writes(self.journal, require_exact_marks=True)
                if write.identifier is not None
            })
            record = None
            write = writes.get(identifier)
            if write is not None:
                specs = {self.spec["revision"]: self.spec}
                header = explorations.read_header(self.study, write, specs, expected_target=write.reads_target is True)
                if header is None and write.reads_target is None:
                    header = explorations.read_header(self.study, write, specs, expected_target=True)
                if header is not None and (body := explorations.verify_body(header)) is not None:
                    try:
                        decoded = canonical.loads(body.data)
                        if isinstance(decoded, dict) and isinstance(decoded.get("values"), dict) and canonical.dumps(decoded) == body.data:
                            record = decoded
                    except InvalidInputError:
                        pass
            self._explorations[identifier] = record
        return self._explorations[identifier]

    def explored(self, step: str, analysis: str, column: str | None = None) -> tuple[str, Mapping] | None:
        """The values of one exploration the step's row cites, with its ID."""
        for identifier in (self.rows.get(step) or {}).get("results", ()):
            record = self.exploration(identifier)
            if record and record["analysis"] == analysis and (column is None or record["column"] == column):
                return identifier, record["values"]
        return None

    def explored_all(self, step: str, analysis: str) -> list[tuple[str, Mapping]]:
        out = []
        for identifier in (self.rows.get(step) or {}).get("results", ()):
            record = self.exploration(identifier)
            if record and record["analysis"] == analysis:
                out.append((identifier, record["values"]))
        return out

    def cached(self, key: str, compute: Callable):
        if key not in self._cache:
            # A failed check of a record is the Study's integrity, not a value still to come: it refuses the read.
            self._cache[key] = compute()
        return self._cache[key]

    def decision_record(self, step: str) -> Mapping | None:
        summary = (self.rows.get(step) or {}).get("decision")
        if summary is None:
            return None

        def load():
            from ...core import decisions

            return next((record for record in decisions.history(self.study, question_id=f"journey:{step}")
                         if record["decision_id"] == summary["decision_id"]), None)

        return self.cached(f"decision:{step}", load)

    def comparisons(self) -> dict[str, dict]:
        """The development Comparisons of Model choice, by candidate Configuration, in their order."""
        def load():
            choice = self.comparison.get("choice")
            if not choice:
                return {}
            records = {record["comparison_id"]: record for record in layout.comparison_records(self.study)}
            return {name: records[identifier] for name, identifier in choice["by_candidate"].items() if identifier in records}
        return self.cached("comparisons", load)

    def models_assessments(self) -> dict[str, dict] | None:
        """The Models step's development Assessments of the reference and the linear model."""
        def load():
            results = (self.rows.get(_MODELS) or {}).get("results") or []
            if (self.rows.get(_MODELS) or {}).get("state") != "done" or len(results) != 2:
                return None
            from .comparison_steps import MODELS

            # The Models step's results are its Assessments in `MODELS` order (`_comparison_steps`).
            found = {}
            for name, identifier in zip(MODELS, results):
                record = layout.find_assessment(self.study, identifier)
                if record is None:
                    return None
                metrics = {metric["id"]: metric["value"] for metric in record["metrics"] if metric["status"] == "scored"}
                found[name] = {"id": identifier, "metrics": metrics}
            return found
        return self.cached("models", load)

    def diagnostics(self) -> dict | None:
        def load():
            from .diagnostics import read_development

            models = self.models_assessments()
            if models is None:
                return None
            return read_development(
                self.study, linear_assessment_id=models["linear"]["id"], baseline_assessment_id=models["mean_baseline"]["id"],
            )
        return self.cached("diagnostics", load)

    def selection(self) -> dict | None:
        def load():
            from .comparison import selection

            choice = self.comparison.get("choice")
            if not choice or self.measure is None:
                return None
            return selection(self.study, list(choice["comparisons"]), metric=self.measure)
        return self.cached("selection", load)

    def final(self) -> tuple[dict, str] | None:
        """The final Comparison and the chosen Configuration, once the final test's work is recorded."""
        def load():
            conclusion = self.comparison.get("conclusion")
            if not conclusion:
                return None
            record = next(
                (record for record in layout.comparison_records(self.study) if record["comparison_id"] == conclusion["comparison"]),
                None,
            )
            return None if record is None else (record, conclusion["configuration"])
        return self.cached("final", load)

    def variants(self) -> tuple[str, ...]:
        """The variants the Variants Decision in force adopted, in their order."""
        def load():
            from ...core import decisions
            from .variants import applied_variants

            if not (self.rows.get("model_variant") or {}).get("decision"):
                return ()
            return applied_variants(self.declaration, decisions.history(self.study, question_id="journey:model_variant"))
        return self.cached("variants", load) or ()

    def chosen(self) -> str | None:
        decision = (self.rows.get("model_choice") or {}).get("decision")
        return decision["option_id"] if decision else None


class Fill(dict):
    """A filler's answer: status, slot, variant, cited values, words and the optional chart data and verdict."""


def _fill(status="answered", variant="default", values=None, words=None, **extra) -> Fill:
    return Fill(status=status, variant=variant, values=values or {}, words=words or {}, **extra)


def _pending(**extra) -> Fill:
    return _fill(status="pending", variant=None, **extra)


def _engine(x: "Evidence", path: str, value, fmt: str = "auto") -> CitedValue:
    """An engine constant of the old cards (or a value computed from one), served under the record ID `engine`."""
    _serve(x, ENGINE, path, value)
    return CitedValue(value, path, ENGINE, fmt)


def _case(x: "Evidence", path: str, value, fmt: str) -> CitedValue:
    """A value of the case display content, served under the record ID `case_display` at its path there."""
    path = f"{x.spec['workload']}.{path}"
    _serve(x, CASE_DISPLAY, path, value)
    return CitedValue(value, path, CASE_DISPLAY, fmt)


def _record(record_id: str, path: str, value, fmt: str) -> CitedValue:
    return CitedValue(value, path, record_id, fmt)


def _serve(x: "Evidence", record_id: str, path: str, value) -> None:
    """Keep a value the read cites but no record holds at that path, for the `evidence` part to serve there."""
    node = x.derived.setdefault(record_id, {})
    *parents, leaf = parse_path(path)
    for name in parents:
        node = node.setdefault(name, {})
    node[leaf] = value


def _derived(x: Evidence | None, record_id: str, name: str, value, fmt: str) -> CitedValue:
    """Bind a value derived at read and register it when building the Evidence part."""
    path = f"derived.{name}"
    if x is not None:
        _serve(x, record_id, path, value)
    return CitedValue(value, path, record_id, fmt)


def column_count(declaration: Mapping, workload_id: str, *, evidence: Evidence | None = None) -> CitedValue:
    """The Data card's column count, resolved from the same binding as its Evidence."""
    return _derived(evidence, workload_id, "columns", len(declaration["columns"]), "int")


# --- the fillers, one per question (step_cards.py:218-860) ---------------------------------------------------------------

def f_data_row(x: Evidence) -> Fill:
    from .explore import SAMPLE_ROWS

    return _fill(values={
        "n_columns": column_count(x.declaration, x.workload_id, evidence=x),
        "n_sample": _engine(x, "SAMPLE_ROWS", SAMPLE_ROWS, "int"),
    })


def _data_card(x: Evidence) -> tuple[str, Mapping] | None:
    """The latest data card look, with its ID. Only a completed `explore` write records the look, as
    `exploration_records.target_looks` counts it; the record must be of the Study's current revision and its frozen
    memberships, on the development rows."""
    def load():
        found = None
        for write in explorations.completed_writes(x.journal):
            record = x.exploration(write.identifier) if write.identifier else None
            if (
                record and record["analysis"] == "data_card" and record["partition"] == DEV
                and record["study_revision"] == x.spec["revision"]
                and record["membership_sha256"] == x.declaration["memberships"]["sha256"]
            ):
                found = write.identifier, record
        return found

    return x.cached("data_card", load)


def f_data_structure(x: Evidence) -> Fill:
    # The old card read the structure with its sample; here the data card's look records it (`explore.compute`). Its
    # counts are served alone under that look's ID: the record also holds the sample's rows.
    found = _data_card(x)
    structure = found[1]["values"].get("structure") if found else None
    if not isinstance(structure, Mapping):
        return _pending()
    identifier = found[0]
    duplicates, groups = structure["duplicates"], structure["groups"]
    chart = {"development_rows": x.dev, "duplicates": dict(duplicates), "groups": [dict(group) for group in groups]}
    exact = _derived(x, identifier, "duplicate_rows", duplicates["rows"], "int")
    if not groups:
        identical = _derived(x, identifier, "identical_feature_rows", duplicates["identical_feature_rows"], "int")
        return _fill(variant="no_groups", values={"duplicates": exact, "identical": identical}, chart_data=chart)
    group = groups[0]
    return _fill(variant="groups", chart_data=chart, words={"group_column": _column(group["column"])}, values={
        "n_groups": _derived(x, identifier, "groups", group["groups"], "int"),
        "repeated": _derived(x, identifier, "rows_in_repeated_groups", group["rows_in_repeated_groups"], "int"),
        "duplicates": exact,
    })


def _availability(x: Evidence) -> tuple[list[str], list[str], list[str]]:
    """The kept, excluded and non-feature columns of the Available variables value in force, in declaration order."""
    from .journey import applied_uncertain_features, feature_availability

    history = [row for row in [x.rows.get("feature_availability")] if row and row.get("decision")]
    kept_uncertain = ()
    if history:
        from ...core import decisions

        kept_uncertain = applied_uncertain_features(
            x.declaration, decisions.history(x.study, question_id="journey:feature_availability"),
        )
    keep, _ = feature_availability(x.declaration, kept_uncertain=kept_uncertain)
    columns = x.declaration["columns"]
    features = [name for name, column in columns.items() if column["role"] == "feature" and name != x.target]
    excluded = [name for name in features if name not in keep]
    not_features = [name for name in columns if name not in features]
    return [name for name in features if name in keep], excluded, not_features


def _case_display(x: Evidence) -> Mapping:
    case = x.copy.get("case_display", {}).get(x.spec.get("workload"), {})
    if (
        case
        and x.declaration.get("data_source") == case["data_source"]
        and x.declaration.get("target_column") == case["target_column"]
    ):
        return case
    return {}


def _declared_timeline(x: Evidence) -> Mapping | None:
    """The Case's timeline chart, while the Study keeps its declared moment, ordering and columns; None otherwise."""
    case = _case_display(x)
    timeline = case.get("timeline")
    columns = x.declaration["columns"]
    if not (
        timeline
        and x.declaration["prediction_moment"] == case["prediction_moment"]
        and x.declaration.get("split_order_column") == timeline["split_order_column"]
        and canonical.digest({
            name: [column["role"], column.get("group"), column["availability"]["value"], column["availability"]["status"]]
            for name, column in columns.items()
        }) == timeline["column_signature"]
    ):
        return None
    decision = (x.rows.get("prediction_time") or {}).get("decision")
    record = x.decision_record("prediction_time")
    declared_restatement = x.copy["python"]["prediction_time_pause"]["restatement"]
    adopted_declared_moment = (
        record is not None
        and record["option"] == adoption_label()
        and record["question"].rsplit("\n\n", 1)[0] == declared_restatement
    )
    return timeline["chart"] if decision is None or adopted_declared_moment else None


def f_moment(x: Evidence) -> Fill:
    kept, excluded, not_features = _availability(x)
    uncertain = [
        name for name, column in x.declaration["columns"].items()
        if column["role"] == "feature" and column["availability"]["value"] in ("unknown", "uncertain")
    ]
    known = [name for name in kept if name not in uncertain]
    values = {
        "n_kept": _derived(x, x.workload_id, "known_columns", len(known), "int"),
        "n_uncertain": _derived(x, x.workload_id, "uncertain_columns", len(uncertain), "int"),
    }
    timeline = _declared_timeline(x)
    if timeline is not None:
        decided = (x.rows.get("prediction_time") or {}).get("decision") is not None
        return _fill(variant="timeline", values=values, chart_data={**timeline, "decided": decided})
    return _fill(variant="no_timeline", values=values, chart_data={"columns": [
        {"name": name, "state": "uncertain" if name in uncertain else "kept" if name in kept else "excluded"}
        for name in [*kept, *excluded]
    ]})


def f_variables(x: Evidence) -> Fill:
    kept, excluded, not_features = _availability(x)
    decision = (x.rows.get("feature_availability") or {}).get("decision")
    source = decision["decision_id"] if decision else x.workload_id
    return _fill(values={
        "n_kept": _derived(x, source, "kept_columns", len(kept), "int"),
        "n_excluded": _derived(x, source, "excluded_columns", len(excluded), "int"),
        "n_not_feature": _derived(x, x.workload_id, "not_feature_columns", len(not_features), "int"),
    }, chart_data=_variables_chart(x, kept, excluded, not_features, decided=decision is not None))


def _variables_chart(x: Evidence, kept, excluded, not_features, *, decided: bool) -> dict:
    timeline = _declared_timeline(x)
    if timeline is not None:
        # The old step 3 board draws the step 2 timeline as fixed: no slider, decided with the kept variables.
        return {**timeline, "slider": False, "decided": decided}
    return {"columns": [
        *({"name": name, "state": "kept"} for name in kept), *({"name": name, "state": "excluded"} for name in excluded),
        *({"name": name, "state": "not_feature"} for name in not_features),
    ]}


def _strata(x: Evidence) -> dict:
    return {
        "total": x.dev + x.sealed, "development": x.dev, "sealed": x.sealed, "method": None, "bins": None, "strata": None,
        "opened": (x.rows.get("final_test") or {}).get("state") == "done",
    }


def _sealed_draw(x: Evidence) -> Mapping | None:
    draw = _case_display(x).get("sealed_draw")
    # A replay can use the same Case with another assignment. The declared draw describes only its pinned assignment.
    return draw if draw and draw["memberships_sha256"] == x.declaration["memberships"]["sha256"] else None


def _drawn_strata(x: Evidence) -> dict:
    data = _strata(x)
    draw = _sealed_draw(x)
    if draw:
        data.update(method=draw["method"], bins=draw["bins"], strata=draw["strata"])
    return data


def f_split_sealed(x: Evidence) -> Fill:
    values = {"sealed": x.sealed_value(), "development": x.dev_value()}
    data = _drawn_strata(x)
    if data["strata"] is not None:
        values["bins"] = _case(x, "sealed_draw.bins", data["bins"], "int")
        return _fill(variant="strata", values=values, chart_data=data)
    return _fill(variant="recorded", values=values, chart_data=data)


def f_split_folds(x: Evidence) -> Fill:
    order = x.declaration.get("split_order_column")
    base = dict(dev=x.dev_value(), sealed=x.sealed_value())
    found = x.explored("split", "split")
    folds = x.declaration["memberships"]["folds"]
    if found is None:
        values = {**base, "k": x.declared("memberships.folds", folds)}
        data = {"illustrative": True, "k": folds, "n_rows": x.dev, "order_column": _column(order) if order else None,
                "sealed": x.sealed, "blocks": None}
        return _fill(variant="illustrative", values=values, words={"order": _column(order) if order else ""},
                     chart_data=data)
    identifier, values = found
    rows = values["fold_rows"]
    ranges = {item["fold"]: item for item in values.get("fold_ranges") or ()}
    sizes = [item["n_rows"] for item in rows]
    low, high = sizes.index(min(sizes)), sizes.index(max(sizes))
    cited = {
        **base, "k": _record(identifier, "values.folds", values["folds"], "int"),
        "min_rows": _record(identifier, f"values.fold_rows.{low}.n_rows", sizes[low], "int"),
        "max_rows": _record(identifier, f"values.fold_rows.{high}.n_rows", sizes[high], "int"),
    }
    ordered = bool(values.get("order_column"))
    data = {
        "illustrative": False, "k": values["folds"], "n_rows": values["n_rows"],
        "order_column": _column(values["order_column"]) if ordered else None, "sealed": x.sealed,
        "blocks": [{"fold": item["fold"], "n_rows": item["n_rows"], "min": (ranges.get(item["fold"]) or {}).get("min"),
                    "max": (ranges.get(item["fold"]) or {}).get("max")} for item in rows],
    }
    return _fill(variant="ordered" if ordered else "random", values=cited, slot=identifier,
                 words={"order": _column(values["order_column"]) if ordered else ""}, chart_data=data)


def f_metric(x: Evidence) -> Fill:
    errors = list(METRIC_EXAMPLE_ERRORS)
    squares = [error * error for error in errors]
    mae = sum(errors) / len(errors)
    mean_square = sum(squares) / len(squares)
    rmse = math.sqrt(mean_square)
    name = "METRIC_EXAMPLE_ERRORS"
    values = {f"e{i + 1}": _engine(x, f"{name}.{i}", value, "int") for i, value in enumerate(errors)}
    big = errors.index(max(errors))
    values.update(
        mae=_engine(x, f"{name}:mean", mae), mean_square=_engine(x, f"{name}:mean_square", mean_square),
        rmse=_engine(x, f"{name}:root_mean_square", rmse, "f2"), big=_engine(x, f"{name}.{big}", max(errors), "int"),
        sum=_engine(x, f"{name}:sum", sum(errors), "int"), big_square=_engine(x, f"{name}:max_square", max(squares), "int"),
        sum_square=_engine(x, f"{name}:sum_square", sum(squares), "int"),
    )
    data = {"illustrative": True, "errors": errors, "squares": squares, "mae": mae, "mean_square": mean_square,
            "rmse": rmse, "unit": x.unit, "unit_note": _unit_note(x)}
    return _fill(values=values, words={"unit": x.unit}, chart_data=data)


def _unit_note(x: Evidence) -> str | None:
    # Verbatim the old engine's `unit_note` of this chart for the pinned example assignment, in the step 5 pause the old tool's English
    # walk captured (`sources.unit_note` of case_display.json); its numbers are that capture's, not a Study's.
    note = _case_display(x).get("unit_note")
    return note["text"] if note and note["unit"] == x.unit else None


def f_criterion(x: Evidence) -> Fill:
    share = x.criterion["min_share"] if x.criterion else DEFAULT_MIN_SHARE
    decision = (x.rows.get("success_criterion") or {}).get("decision")
    share_value = _derived(x, decision["decision_id"], "min_share", share, "pct0") if decision and x.criterion else \
        _engine(x, "DEFAULT_MIN_SHARE", share, "pct0")
    reference = CRITERION_EXAMPLE_REFERENCE
    bound = (1 - share) * reference
    values = {
        "reference": _engine(x, "CRITERION_EXAMPLE_REFERENCE", reference), "min_share": share_value,
        "bound": _engine(x, "CRITERION_EXAMPLE_REFERENCE:bound", bound, "f1"),
    }
    bars = [{"id": "reference", "value": reference, "source": "example"}, {"id": "minimum", "value": bound, "source": "example"}]
    brief = x.declaration.get("brief") or {}
    current, target = brief.get("current_method_error"), brief.get("target_error")
    variant = "no_brief"
    if current:
        values["current"] = x.declared("brief.current_method_error.value", current["value"], "f1")
        bars.append({"id": "current_method", "value": current["value"], "source": "brief"})
        variant = "brief"
    if target:
        values["target"] = x.declared("brief.target_error.value", target["value"], "f1")
        bars.append({"id": "target", "value": target["value"], "source": "brief"})
    if variant == "brief" and not target:
        values["target"] = values["current"]
    return _fill(variant=variant, values=values, words={"unit": x.unit},
                 chart_data={"illustrative": True, "unit": x.unit, "min_share": share, "bars": bars})


def _preparation_draft(x: Evidence) -> dict | None:
    """The engine's Preparation draft, from the Quality exploration and the distributions of step 7."""
    def load():
        found = x.explored("structural_eda", "quality")
        if found is None:
            return None
        from .journey import preprocessing_draft

        identifier, _ = found
        distributions = {
            column: (other, x.exploration(other))
            for other, item in x.explored_all("structural_eda", "distribution") for column in [item["column"]]
        }
        kept, _, _ = _availability(x)
        return preprocessing_draft(x.declaration, (identifier, x.exploration(identifier)), distributions,
                                   kept_uncertain=[name for name in kept if name in x.declaration.get("uncertain_columns", ())])
    return x.cached("preparation_draft", load)


def quality_verdicts(x: Evidence) -> dict | None:
    """The old digest's `quality_verdicts` (drafts.py), from the Quality exploration and the Preparation draft:
    each column's checks against the engine's preparation rules, and whether the draft changes it."""
    def load():
        found = x.explored("structural_eda", "quality")
        if found is None:
            return None
        identifier, values = found
        kept, _, _ = _availability(x)
        draft = _preparation_draft(x)
        changed = {reason["column"]: reason for reason in draft["reasons"]}
        rules = values["preparation_rules"]
        checks: dict[str, list[dict]] = {}
        for i, item in enumerate(values.get("missing", ())):
            checks.setdefault(item["column"], []).append({
                "rule": "missing_indicator", "value": item["share"], "threshold": rules["missing_min_share"],
                "exceeds": item["share"] >= rules["missing_min_share"], "path": f"missing.{i}.share", "words": "missing",
            })
        for i, item in enumerate(values.get("ranges", ())):
            column = checks.setdefault(item["column"], [])
            if item.get("skewness") is not None:
                column.append({"rule": "signed_log", "value": item["skewness"], "threshold": rules["skew_log_min"],
                               "exceeds": item["skewness"] >= rules["skew_log_min"], "path": f"ranges.{i}.skewness",
                               "words": "skewness"})
            if item.get("extreme_tail_bound") is not None:
                column.append({"rule": "cap_extreme_tail", "value": item["max"], "threshold": item["extreme_tail_bound"],
                               "exceeds": item["max"] > item["extreme_tail_bound"], "path": f"ranges.{i}.max",
                               "words": "extreme tail"})
        for i, item in enumerate(values.get("cardinality", ())):
            checks.setdefault(item["column"], []).append({
                "rule": "rare_categories", "value": item["n_rare"], "threshold": item["rare_rows"],
                "exceeds": bool(item["n_rare"]), "path": f"cardinality.{i}.n_rare", "words": "rarest category",
            })
        columns = [
            {"column": name, "kept": name in kept, "changed": name in changed,
             "parameters": [changed[name]["parameter"]] if name in changed else [],
             "text": changed[name]["text"] if name in changed else None, "checks": column_checks}
            for name, column_checks in checks.items()
        ]
        # The changed columns first, then the kept ones, each group in the quality check's order, as the old digest's
        # verdicts (`drafts.quality_verdicts` at 4ef4925).
        columns.sort(key=lambda column: (not column["changed"], not column["kept"]))
        return {"result_id": identifier, "columns": columns}
    return x.cached("quality_verdicts", load)


def _verdict(x: Evidence, check: Mapping, identifier: str) -> dict:
    labels = x.copy["step_cards"]["verdicts"]
    over = bool(check["exceeds"])
    return {"label": labels["over" if over else "under"]["en"], "met": over, "value": check["value"],
            "bound": check["threshold"], "result_id": identifier, "path": f"values.{check['path']}"}


def f_quality_missing(x: Evidence) -> Fill:
    found = x.explored("structural_eda", "quality")
    if found is None:
        return _pending()
    identifier, values = found
    missing = values.get("missing") or []
    values_cited = {"n_rows": _record(identifier, "values.n_rows", values["n_rows"], "int")}
    some = [(i, item) for i, item in enumerate(missing) if (item.get("n_missing") or 0) > 0]
    data = {"bars": [{"label": _column(item["column"]), "value": item["n_missing"]} for item in missing],
            "n_rows": values["n_rows"], "result_id": identifier}
    if not some:
        return _fill(variant="none", values=values_cited, slot=identifier, chart_data=data)
    i, top = max(some, key=lambda pair: pair[1]["n_missing"])
    values_cited.update(
        n_columns=_derived(x, identifier, "missing_columns", len(some), "int"),
        n_missing=_record(identifier, f"values.missing.{i}.n_missing", top["n_missing"], "int"),
        share=_record(identifier, f"values.missing.{i}.share", top["share"], "pct1"),
    )
    verdict = None
    for column in (quality_verdicts(x) or {}).get("columns", ()):
        if column["column"] == top["column"]:
            check = next((item for item in column["checks"] if item["rule"] == "missing_indicator"), None)
            verdict = _verdict(x, check, identifier) if check else None
    return _fill(variant="some", values=values_cited, slot=identifier, words={"column": _column(top["column"])},
                 verdict=verdict, chart_data=data)


def f_quality_shape(x: Evidence) -> Fill:
    verdicts = quality_verdicts(x)
    if not verdicts:
        return _pending()
    identifier = verdicts["result_id"]
    columns = verdicts["columns"]
    flagged = [(column, check) for column in columns for check in column["checks"]
               if check["rule"] in SHAPE_RULES and check["exceeds"]]
    if not flagged:
        return _fill(variant="none", slot=identifier, values={"n_columns": _derived(x, identifier, "checked_columns", len(columns), "int")},
                     chart_data=verdicts)
    column, check = flagged[0]
    threshold_path = "values.preparation_rules.skew_log_min" if check["rule"] == "signed_log" else \
        f"values.{check['path'].rsplit('.', 1)[0]}.extreme_tail_bound"
    return _fill(variant="flagged", slot=identifier, values={
        "value": _record(identifier, f"values.{check['path']}", check["value"], "f2"),
        "threshold": _record(identifier, threshold_path, check["threshold"], "auto"),
        "n_others": _derived(x, identifier, "columns_under_limits", len(columns) - len({item["column"] for item, _ in flagged}), "int"),
    }, words={"column": _column(column["column"])}, verdict=_verdict(x, check, identifier), chart_data=verdicts)


def f_prep_changed(x: Evidence) -> Fill:
    verdicts = quality_verdicts(x)
    if not verdicts:
        return _pending()
    identifier = verdicts["result_id"]
    changed = [column for column in verdicts["columns"] if column["changed"]]
    if not changed:
        return _fill(variant="none", slot=identifier)
    column = changed[0]
    check = next((item for item in column["checks"] if item["exceeds"]), column["checks"][0])
    distribution = x.explored("structural_eda", "distribution", column["column"])
    data = None
    if distribution is not None:
        other, values = distribution
        numeric = values.get("numeric") or {}
        data = {"column": column["column"], "result_id": other, "bins": numeric.get("bins"), "log_bins": numeric.get("log_bins")}
    threshold_path = "values.preparation_rules.skew_log_min" if check["rule"] == "signed_log" else \
        f"values.{check['path'].rsplit('.', 1)[0]}.extreme_tail_bound"
    return _fill(variant="changed", slot=distribution[0] if distribution else identifier, values={
        "value": _record(identifier, f"values.{check['path']}", check["value"], "f2"),
        "threshold": _record(identifier, threshold_path, check["threshold"], "auto"),
    }, words={"column": _column(column["column"])}, chart_data=data)


def f_prep_unchanged(x: Evidence) -> Fill:
    verdicts = quality_verdicts(x)
    if not verdicts:
        return _pending()
    identifier = verdicts["result_id"]
    unchanged = [column for column in verdicts["columns"] if column["kept"] and not column["changed"]]
    return _fill(slot=identifier, values={"n_unchanged": _derived(x, identifier, "unchanged_columns", len(unchanged), "int")},
                 chart_data=verdicts)


def _other(x: Evidence, identifier: str, chart: str, slot: str) -> dict:
    return {"slot": slot, "chart": chart, "result_id": identifier, "result_revision": x.revision(identifier), "status": "answered"}


def f_explore_target(x: Evidence) -> Fill:
    found = x.explored(_TRAIN_EDA, "target_summary")
    if found is None:
        return _pending()
    identifier, values = found
    cited = {key: _record(identifier, f"values.{key}", values[key], "f1") for key in ("min", "max", "median", "q25", "q75", "mean")}
    cited["n"] = _record(identifier, "values.n", values["n"], "int")
    special = x.explored(_TRAIN_EDA, "special_values")
    other = [_other(x, special[0], "bars", "eda.special_values")] if special else []
    data = {key: values[key] for key in ("min", "max", "median", "q25", "q75", "mean", "sd", "n")}
    # The chart's axis names the recorded target and its rows, as the registered record does.
    data.update(target=values.get("target", x.target), n_rows=values.get("n_rows", values["n"]))
    return _fill(slot=identifier, values=cited, words={"target": _column(x.target), "unit": x.unit}, other_charts=other,
                 chart_data={**data, "unit": x.unit, "result_id": identifier})


def f_explore_features(x: Evidence) -> Fill:
    found = x.explored_all(_TRAIN_EDA, "mean_by")

    def spread(item):
        observed = (((item[1].get("null_band") or {}).get("chart")) or {}).get("observed")
        return observed if _number(observed) else float("-inf")
    if not found:
        return _pending()
    ranked = sorted(found, key=spread, reverse=True)
    identifier, values = ranked[0]
    groups = values.get("groups") or []
    # A group under the small-count bound keeps only its count (`evidence`): the reading uses the first and last others.
    large = [(index, group) for index, group in enumerate(groups) if not group.get("small_count") and _number(group.get("mean"))]
    if len(large) < 2:
        return _pending()
    outside = bool((((values.get("null_band") or {}).get("chart")) or {}).get("outside"))
    (first, low), (last, high) = large[0], large[-1]
    cited = {
        "first_mean": _record(identifier, f"values.groups.{first}.mean", low["mean"], "f1"),
        "last_mean": _record(identifier, f"values.groups.{last}.mean", high["mean"], "f1"),
    }
    data = {"column": values["column"], "result_id": identifier, "groups": [
        {"value": group["value"], "n_rows": group["n_rows"],
         **({} if group.get("small_count") else {"mean": group["mean"], "interval": group.get("interval")})}
        for group in groups
    ], "null_band": (values.get("null_band") or {}).get("chart"),  # two large groups or more: the band is theirs
        # The chart's overall-mean line, bins axis and target label, as the registered record gives them.
        "overall_mean": values.get("overall_mean"), "binned": values.get("binned"), "target": values.get("target", x.target),
        "unit": values.get("unit", x.unit)}
    return _fill(variant="outside" if outside else "inside", slot=identifier, values=cited,
                 words={"target": _column(x.target), "column": _column(values["column"])},
                 other_charts=[_other(x, other, "trend_by_bins", f"eda.mean_by:{item['column']}") for other, item in ranked[1:]],
                 chart_data=data)


def f_explore_redundant(x: Evidence) -> Fill:
    found = x.explored(_TRAIN_EDA, "correlation")
    if found is None:
        return _pending()
    identifier, values = found
    flagged = values.get("flagged") or []
    cited = {"level": _record(identifier, "values.level", values["level"], "f1")}
    data = {"result_id": identifier, "order": values.get("order"), "level": values["level"], "columns": values.get("columns"),
            "pairs": [{key: pair[key] for key in ("a", "b", "measure", "value", "flag")} for pair in values.get("pairs", ())]}
    if not flagged:
        return _fill(variant="none", slot=identifier, values=cited, chart_data=data)
    i, top = max(enumerate(flagged), key=lambda item: abs(item[1].get("value") or 0))
    cited.update(n_flagged=_record(identifier, "values.n_flagged", values["n_flagged"], "int"),
                 value=_record(identifier, f"values.flagged.{i}.value", top["value"], "f2"))
    return _fill(variant="flagged", slot=identifier, values=cited, words={"a": _column(top["a"]), "b": _column(top["b"])},
                 chart_data=data)


def f_models_beat(x: Evidence) -> Fill:
    models = x.models_assessments()
    if models is None or x.measure is None:
        return _pending()
    measure = x.measure
    linear, reference = models["linear"], models["mean_baseline"]

    def load():
        from .comparison import fold_errors

        return fold_errors(x.study, reference["id"], linear["id"])
    by_fold = x.cached("models_folds", load)
    if not by_fold or len(by_fold.get("linear", ())) != len(by_fold.get("mean_baseline", ())):
        return _pending()
    pairs = list(zip(by_fold["linear"], by_fold["mean_baseline"]))
    better = sum(1 for mine, base in pairs if mine[measure] < base[measure])
    cited = {
        "linear": _record(linear["id"], f"metrics.{measure}", linear["metrics"][measure], "f2"),
        "reference": _record(reference["id"], f"metrics.{measure}", reference["metrics"][measure], "f2"),
        # Derived at read from the two Assessments' points on the declared folds.
        "n_better": _derived(x, linear["id"], "folds_better", better, "int"),
        "k": x.declared("memberships.folds", x.declaration["memberships"]["folds"]),
    }
    return _fill(variant="beats" if better == len(pairs) else "mixed", slot=linear["id"], values=cited,
                 words={"unit": x.unit, "measure": measure.upper()},
                 other_charts=[_other(x, reference["id"], "model_dots", "fit.baseline")],
                 chart_data={"measure": measure, "folds": [
                     {"fold": mine["fold"], "linear": mine[measure], "reference": base[measure]} for mine, base in pairs
                 ]})


def _diagnostics_status(x: Evidence) -> str:
    """The old diagnostics went out of date once the variants were fitted and came back with the comparisons: the
    approved twin reads them "stale" at state 13 and current again at state 14."""
    variants_done = (x.rows.get("model_variant") or {}).get("state") == "done"
    compared = (x.rows.get("model_choice") or {}).get("state") == "done" or bool(x.comparison.get("choice"))
    return "stale" if variants_done and not compared else "answered"


def f_models_where(x: Evidence) -> Fill:
    diagnostics = x.diagnostics()
    models = x.models_assessments()
    if diagnostics is None or models is None:
        return _pending()
    source = models["linear"]["id"]
    heteroscedasticity = diagnostics["heteroscedasticity"]
    rho = heteroscedasticity.get("abs_residual_prediction_correlation")
    n = diagnostics["scatter"].get("n_rows")
    if not _number(rho) or not _number(n):
        return _pending()
    return _fill(status=_diagnostics_status(x), variant="grows" if heteroscedasticity.get("flag") else "even", slot=source, values={
        "n": _record(source, "diagnostics.scatter.n_rows", n, "int"),
        "rho": _record(source, "diagnostics.heteroscedasticity.abs_residual_prediction_correlation", rho, "f2"),
    })


def f_variants_shape(x: Evidence) -> Fill:
    diagnostics = x.diagnostics()
    models = x.models_assessments()
    if diagnostics is None or models is None:
        return _pending()
    source = models["linear"]["id"]
    best = None
    for i, feature in enumerate(diagnostics.get("by_feature") or ()):
        groups = [(j, group) for j, group in enumerate(feature.get("groups") or ())
                  if not group.get("small_cell") and _number(group.get("mean_residual"))]
        if len(groups) < 2:
            continue
        low = min(groups, key=lambda item: item[1]["mean_residual"])
        high = max(groups, key=lambda item: item[1]["mean_residual"])
        spread = high[1]["mean_residual"] - low[1]["mean_residual"]
        if best is None or spread > best[0]:
            best = (spread, i, feature, low, high)
    if best is None:
        return _pending()
    spread, i, feature, low, high = best
    base = f"diagnostics.by_feature.{i}.groups"
    others = [_other(x, source, "residual_by_feature", f"diag.regression#{item['column']}")
              for item in diagnostics.get("by_feature") or () if item.get("column") != feature.get("column")]
    # The chart's column and its groups, as the Evidence part serves them: a group under the small-cell bound keeps its count.
    data = {"column": feature["column"], "unit": diagnostics.get("unit", x.unit), "result_id": source, "groups": [
        {"value": group.get("value"), "n": group.get("n"),
         **({"small_cell": True} if group.get("small_cell") else {"mean_residual": group.get("mean_residual")})}
        for group in feature.get("groups") or ()
    ]}
    return _fill(status=_diagnostics_status(x), variant="shape" if spread >= RESIDUAL_SHAPE_MIN else "flat", slot=source, values={
        "low": _record(source, f"{base}.{low[0]}.mean_residual", low[1]["mean_residual"], "f1"),
        "high": _record(source, f"{base}.{high[0]}.mean_residual", high[1]["mean_residual"], "f1"),
        "bound": _engine(x, "RESIDUAL_SHAPE_MIN", RESIDUAL_SHAPE_MIN),
    }, words={"column": _column(feature.get("column") or ""), "unit": x.unit}, other_charts=others,
                 chart_data=data)


def f_variants_period(x: Evidence) -> Fill:
    diagnostics = x.diagnostics()
    models = x.models_assessments()
    # The old bias by period was a figure of the comparison's evaluation: it waits for the development Comparisons.
    if diagnostics is None or models is None or not x.comparison.get("choice"):
        return _pending()
    source = models["linear"]["id"]
    entry = next(((i, item) for i, item in enumerate(diagnostics.get("residuals_by") or ()) if item.get("column")), None)
    if entry is None:
        return _pending()
    i, item = entry
    # A band under the small-cell bound keeps only its count (`evidence`): the reading uses the first and last of the others.
    bands = [(j, group) for j, group in enumerate(item.get("groups") or ()) if not group.get("small_count")]
    if len(bands) < 2:
        return _pending()
    (j_first, first_group), (j_last, last_group) = bands[0], bands[-1]
    first = ((first_group.get("models") or {}).get("linear") or {}).get("mean_residual")
    last = ((last_group.get("models") or {}).get("linear") or {}).get("mean_residual")
    if not _number(first) or not _number(last):
        return _pending()
    base = f"diagnostics.residuals_by.{i}.groups"
    return _fill(variant="drift" if abs(last - first) >= DRIFT_BOUND else "stable", slot=source, values={
        "first_bias": _record(source, f"{base}.{j_first}.models.linear.mean_residual", first, "f1"),
        "last_bias": _record(source, f"{base}.{j_last}.models.linear.mean_residual", last, "f1"),
        "bound": _engine(x, "DRIFT_BOUND", DRIFT_BOUND),
        "n_bands": _derived(x, source, "period_bands", len(bands), "int"),
    }, words={"column": _column(item["column"]), "unit": x.unit})


def _old_slot(x: Evidence, name: str) -> str:
    """The old engine's slot of a Configuration: the linear model, the reference, or a variant by its adopted position."""
    variants = x.variants()
    position = variants.index(name) if name in variants else 0
    return _SLOT.get(name) or ("fit.variant" if position == 0 else f"fit.variant:{position + 1}")


def _model_name(x: Evidence, name: str, *, capital: bool = False) -> str:
    from .journey import choice_label

    if capital:
        return choice_label(name, x.variants(), x.copy["python"])
    return x.copy["python"]["audience"]["model_words"].get(_old_slot(x, name), name)


def _criterion_verdict(x: Evidence, name: str | None) -> dict | None:
    """Whether a configuration's development error meets the criterion's bound at its point (panel_digest.py:479-510)."""
    comparisons = x.comparisons()
    if name not in comparisons or x.criterion is None:
        return None
    record = comparisons[name]
    metric = x.criterion["metric"].removesuffix("_reduction")
    models = record["tabular"]["models"]
    value, reference = models["candidate"][metric], models["control"][metric]
    bound = (1 - x.criterion["min_share"]) * reference
    met = value <= bound + 1e-12
    labels = x.copy["step_cards"]["verdicts"]
    return {"label": labels["met" if met else "not_met"]["en"], "met": met, "value": value, "bound": bound,
            "result_id": record["comparison_id"], "path": f"tabular.models.candidate.{metric}"}


def _selection(x: Evidence):
    selection = x.selection()
    comparisons = x.comparisons()
    if not selection or not selection.get("one_se") or "linear" not in comparisons or x.measure is None:
        return None
    return selection, comparisons


def _selection_chart(x: Evidence, selection: Mapping, comparisons: Mapping) -> dict:
    """The Model choice charts' aggregates, in the old `model_selection` shape: each Configuration by its old slot, with
    the point the one-standard-error rule compares, its fold errors and its paired difference with the linear model."""
    from .target_exploration import MIN_GROUP_ROWS

    measure, by_fold = x.measure, selection["configurations"]
    # A fold under the small-cell bound would give an error from a handful of rows: no fold is drawn then.
    large = all(fold["n_rows"] >= MIN_GROUP_ROWS for folds in by_fold.values() for fold in folds)
    differences = selection.get("differences") or {}
    configurations = []
    for name, folds in by_fold.items():
        difference = differences.get(name)
        configurations.append({
            "slot": _old_slot(x, name), "mean": comparisons[name]["tabular"]["models"]["candidate"][measure],
            "per_fold": [fold[measure] for fold in folds] if large else [],
            "difference": None if difference is None else {
                "against": _old_slot(x, difference["against"]),
                **{key: difference[key] for key in ("mean", "low", "high")},
            },
        })
    one_se = selection["one_se"]
    return {"measure": measure, "result_id": comparisons["linear"]["comparison_id"], "configurations": configurations,
            "one_se": {"best": _old_slot(x, one_se["best"]), "pick": _old_slot(x, one_se["pick"]), "bound": one_se["bound"]}}


def f_choice_best(x: Evidence) -> Fill:
    found = _selection(x)
    if found is None:
        return _pending()
    selection, comparisons = found
    measure = x.measure
    one_se = selection["one_se"]
    best = one_se["best"]
    by_fold = selection["configurations"]
    best_record, linear_record = comparisons[best], comparisons["linear"]
    cited = {
        "best_mean": _record(best_record["comparison_id"], f"tabular.models.candidate.{measure}",
                             best_record["tabular"]["models"]["candidate"][measure], "f2"),
        "linear_mean": _record(linear_record["comparison_id"], f"tabular.models.candidate.{measure}",
                               linear_record["tabular"]["models"]["candidate"][measure], "f2"),
    }
    # The old estimate (trials.py:603-606): the mean over folds of the best-on-mean configuration's error minus the
    # fold's lowest error, derived at read from the fold errors of the cited Comparisons.
    folds = len(by_fold[best])
    gaps = [by_fold[best][k][measure] - min(errors[k][measure] for errors in by_fold.values()) for k in range(folds)]
    optimism = sum(gaps) / folds if len(by_fold) > 1 else 0.0
    cited["optimism"] = _derived(x, linear_record["comparison_id"], "optimism", optimism, "f2")
    if best == "linear":
        variant = "alone"
    else:
        variant = "within" if (selection.get("differences") or {}).get(best, {}).get("within_fold_noise") else "beyond"
    return _fill(variant=variant, slot=linear_record["comparison_id"], values=cited,
                 words={"best_name": _model_name(x, best, capital=True), "unit": x.unit},
                 verdict=_criterion_verdict(x, best), chart_data=_selection_chart(x, selection, comparisons),
                 other_charts=[_other(x, linear_record["comparison_id"], "paired_intervals", "evaluate.regression")])


def f_choice_simplest(x: Evidence) -> Fill:
    found = _selection(x)
    if found is None:
        return _pending()
    selection, comparisons = found
    one_se = selection["one_se"]
    source = comparisons["linear"]["comparison_id"]
    within = sum(
        1 for name, record in comparisons.items()
        if record["tabular"]["models"]["candidate"][x.measure] <= one_se["bound"] + 1e-12
    )
    return _fill(slot=source, values={
        "bound": _record(source, "selection.one_se.bound", one_se["bound"], "f2"),
        "se": _record(source, "selection.one_se.se_of_best", one_se["se_of_best"], "f2"),
        "n_within": _derived(x, source, "within_one_se", within, "int"),
    }, words={"unit": x.unit}, verdict=_criterion_verdict(x, one_se["pick"]),
                 chart_data=_selection_chart(x, selection, comparisons))


def f_final_what(x: Evidence) -> Fill:
    values = {"sealed": x.sealed_value()}
    chosen = x.chosen()
    if chosen:
        return _fill(variant="chosen", values=values, words={"model_name": _model_name(x, chosen)}, chart_data=_drawn_strata(x))
    return _fill(variant="unchosen", values=values, chart_data=_drawn_strata(x))


def f_conclusion_beat(x: Evidence) -> Fill:
    final = x.final()
    comparisons = x.comparisons()
    if final is None or x.measure is None:
        return _pending()
    record, configuration = final
    measure = x.measure
    models = record["tabular"]["models"]
    development = comparisons.get(configuration)
    if development is None:
        return _pending()
    mine, reference = models["candidate"][measure], models["control"][measure]
    dev_models = development["tabular"]["models"]
    cited = {
        "final": _record(record["comparison_id"], f"tabular.models.candidate.{measure}", mine, "f2"),
        "final_reference": _record(record["comparison_id"], f"tabular.models.control.{measure}", reference, "f2"),
        "development": _record(development["comparison_id"], f"tabular.models.candidate.{measure}", dev_models["candidate"][measure], "f2"),
    }
    data = {
        "measure": measure, "unit": x.unit,
        "development": {"model": dev_models["candidate"][measure], "reference": dev_models["control"][measure],
                        "result_id": development["comparison_id"]},
        "final": {"model": mine, "reference": reference, "result_id": record["comparison_id"]},
        # The criterion's bound on the final test (#306, item 5): the minimum share below the final reference's error.
        "final_bound": (1 - x.criterion["min_share"]) * reference if x.criterion else None,
    }
    # The panel names the chosen Configuration as the old panel did, by its old slot.
    data["slot"] = _old_slot(x, configuration)
    return _fill(variant="beats" if mine < reference else "loses", slot=record["comparison_id"], values=cited,
                 words={"model_name": _model_name(x, configuration), "unit": x.unit}, chart_data=data)


def f_conclusion_criterion(x: Evidence) -> Fill:
    final = x.final()
    if final is None or x.criterion is None:
        return _pending()
    from .journey import criterion_assessment
    from .target_exploration import MIN_GROUP_ROWS

    record, configuration = final
    assessed = criterion_assessment(x.criterion, record, configuration=configuration)
    if assessed["gain"] is None:
        return _pending()
    metric = x.criterion["metric"].removesuffix("_reduction")
    source = record["comparison_id"]
    path = f"tabular.relative_reductions.{metric}"
    decision = (x.rows.get("success_criterion") or {}).get("decision")
    cited = {
        "gain": _record(source, f"{path}.point", assessed["gain"], "pct1"),
        "low": _record(source, f"{path}.low", assessed["low"], "pct1"),
        "high": _record(source, f"{path}.high", assessed["high"], "pct1"),
        "min_share": _derived(x, decision["decision_id"], "min_share", x.criterion["min_share"], "pct0") if decision else
        _engine(x, "DEFAULT_MIN_SHARE", x.criterion["min_share"], "pct0"),
    }
    candidate = record["tabular"]["models"]["candidate"]
    reference = record["tabular"]["models"]["control"]
    bound = (1 - x.criterion["min_share"]) * reference[metric]
    point_meets = candidate[metric] <= bound + 1e-12
    status = assessed["status"]
    variant = "met_low" if status == "met" else "met_point" if point_meets else "not_met"
    labels = x.copy["step_cards"]["verdicts"]
    met = status == "met"
    verdict = {"label": labels["met" if met else "not_met"]["en"], "met": met, "value": candidate[metric], "bound": bound,
               "result_id": source, "path": f"tabular.models.candidate.{metric}"}
    extra = {}
    bar = x.criterion.get("business_max_error")
    if _number(bar):
        cited["bar"] = x.declared("brief.current_method_error.value", bar, "f1")
        cited["final"] = _record(source, f"tabular.models.candidate.{metric}", candidate[metric], "f2")
        extra["business"] = "met" if candidate[metric] <= bar + 1e-12 else "not_met"
    extra["chart_data"] = {"result_id": source, "gain": assessed["gain"], "minimum": x.criterion["min_share"], "status": status}
    # An interval from fewer sealed rows than the small-cell bound is not drawn.
    if x.sealed >= MIN_GROUP_ROWS:
        extra["chart_data"].update(low=assessed["low"], high=assessed["high"])
    return _fill(variant=variant, slot=source, values=cited, verdict=verdict, **extra)


def f_conclusion_where(x: Evidence) -> Fill:
    # The old card read the final diagnostics' largest absolute error; no record or read of this Track holds it (T18).
    return _pending()


def _q(qid, step, chart, source, frame, filler) -> dict:
    kind, _, ref = source.partition(":")
    return {"id": qid, "step": step, "chart": chart,
            "source": {"kind": kind, "slot": ref if kind == "result" else None, "key": ref if kind != "result" else None},
            "frame": frame, "fill": filler}


QUESTIONS = (
    _q("data.row", "discover_data", "sample_table", "digest:sample", "structure", f_data_row),
    _q("data.structure", "discover_data", "structure_bars", "digest:data_structure", "structure", f_data_structure),
    _q("moment.when", "prediction_time", "moment_timeline", "case:case_display.timeline", "none", f_moment),
    _q("variables.kept", "feature_availability", "variables_board", "decision:feature_availability", "none", f_variables),
    _q("split.sealed", "split", "partition_strata", "case:partition.strata_counts", "structure", f_split_sealed),
    _q("split.folds", "split", "folds", "result:split", "structure", f_split_folds),
    _q("metric.weigh", "error_metric", "metric_bars", "illustration:METRIC_EXAMPLE_ERRORS", "illustration", f_metric),
    _q("criterion.bar", "success_criterion", "criterion_example", "illustration:CRITERION_EXAMPLE_REFERENCE", "illustration",
       f_criterion),
    _q("quality.missing", "structural_eda", "bars", "result:eda.quality", "structure", f_quality_missing),
    _q("quality.shape", "structural_eda", "verdicts_table", "digest:quality_verdicts", "structure", f_quality_shape),
    _q("prep.changed", "preprocessing", "distribution_before_after", "digest:quality_verdicts", "structure", f_prep_changed),
    _q("prep.unchanged", "preprocessing", "verdicts_table", "digest:quality_verdicts", "structure", f_prep_unchanged),
    _q("explore.target", "train_eda", "histogram", "result:eda.target_summary", "development", f_explore_target),
    _q("explore.features", "train_eda", "trend_by_bins", "result:eda.mean_by", "development", f_explore_features),
    _q("explore.redundant", "train_eda", "correlation", "result:eda.correlation", "structure", f_explore_redundant),
    _q("models.beat", "models", "model_dots", "result:fit.linear", "development", f_models_beat),
    _q("models.where", "models", "observed_predicted", "result:diag.regression", "development", f_models_where),
    _q("variants.shape", "model_variant", "residual_by_feature", "result:diag.regression", "development", f_variants_shape),
    _q("variants.period", "model_variant", "bias_by_period", "result:evaluate.regression", "development", f_variants_period),
    _q("choice.best", "model_choice", "per_fold_dots", "result:evaluate.regression", "development", f_choice_best),
    _q("choice.simplest", "model_choice", "one_se_rule", "result:evaluate.regression", "development", f_choice_simplest),
    _q("final.what", "final_test", "partition_strata", "decision:model_choice", "none", f_final_what),
    _q("conclusion.beat", "conclusion", "dev_vs_final", "result:final_test.evaluation", "final", f_conclusion_beat),
    _q("conclusion.criterion", "conclusion", "criterion_gauge", "result:final_test.evaluation", "final", f_conclusion_criterion),
    _q("conclusion.where", "conclusion", "observed_predicted", "result:diag.final_test", "final", f_conclusion_where),
)
QUESTION_IDS = tuple(question["id"] for question in QUESTIONS)


# --- the card ------------------------------------------------------------------------------------------------------------

def _reading(x: Evidence, qid: str, filled: Fill) -> tuple[dict | None, list[dict]]:
    if filled.get("variant") is None or filled["status"] == "pending":
        return None, []
    content = x.copy["step_cards"]["questions"][qid]["reading"][filled["variant"]]
    values: dict[str, NamedValue] = {**filled["words"], **filled["values"]}
    reading = {key: _filled(content[key]["en"], values) for key in ("see", "conclude", "cannot")}
    used = set()
    for key in ("see", "conclude", "cannot"):
        used |= set(re.findall(r"\{(\w+)\}", content[key]["en"]))
    if filled.get("business"):
        extra = x.copy["step_cards"]["business"][filled["business"]]["en"]
        used |= set(re.findall(r"\{(\w+)\}", extra))
        conclude = reading["conclude"]
        joined = [*(conclude if isinstance(conclude, list) else [{"text": conclude}]), {"text": " "},
                  *fill(extra, lambda *_: Unavailable.MISSING, values=values)]
        merged: list[Segment] = []
        for segment in joined:
            if merged and "record_id" not in merged[-1] and "record_id" not in segment:
                merged[-1] = {"text": merged[-1]["text"] + segment["text"]}
            else:
                merged.append(dict(segment))
        reading["conclude"] = _plain(merged)
    cites = [
        {"name": name, "result_id": value.record_id, "path": value.path, "value": value.value,
         "text": fmt_number(value.value, value.format)}
        for name, value in filled["values"].items() if name in used
    ]
    return reading, cites


def _frame(x: Evidence, evidence: str) -> dict:
    template = x.copy["step_cards"]["frames"][evidence]["en"]
    # Counted from the Write journal at read (`exploration_records.target_looks`), served under the Study's revision.
    looks = _derived(x, x.spec["revision"], "target_looks", x.looks, "int")
    return {"evidence": evidence, "rows": _filled(template, dict(dev=x.dev_value(), sealed=x.sealed_value(), looks=looks))}


def _question(x: Evidence, spec: Mapping, n: int) -> dict:
    content = x.copy["step_cards"]["questions"][spec["id"]]
    filled = spec["fill"](x)
    reading, cites = _reading(x, spec["id"], filled)
    slot = filled.get("slot")
    return {
        "id": spec["id"], "n": n, "text": content["text"]["en"], "source": dict(spec["source"]), "chart": spec["chart"],
        "chart_data": filled.get("chart_data"), "other_charts": list(filled.get("other_charts") or ()),
        "frame": _frame(x, spec["frame"]), "status": filled["status"], "result_id": slot,
        "result_revision": x.revision(slot), "reading": reading, "cites": cites, "verdict": filled.get("verdict"),
        "folds": {"how": content["how"]["en"], "trap": content["trap"]["en"]},
    }


def decision_words(x: Evidence, step: str) -> dict | None:
    """The card's Decision (`DECISION_KEYS`): the person's words, the basis and who decided. A Continue that answers an
    action pause is not a decision of the old cards, which had none for these steps."""
    from ...core.journey import decision_basis
    from .journey import proposal_value

    row = x.rows.get(step) or {}
    summary = row.get("decision")
    if summary is None or summary["option_id"] == "continue":
        return None
    record = x.decision_record(step)
    if record is None:
        return None
    words = record.get("words")
    texts = "\n".join(words["texts"]) if words else None
    basis = decision_basis(record, proposal_value(x.study, record, x.copy["python"]["recorded_decision"])) if words else None
    return {"decision_id": record["decision_id"], "words": texts, "basis": basis,
            # A `proxy` Decision is the automatic decision authority's (spec v2 §2.1): the old cards' `automatic`.
            "who": "you" if record["author"] == "human" else "automatic"}


def path_records(x: Evidence) -> dict:
    """The review form's Decision history and each result's metadata, by step: record IDs are replaced in kept reads,
    so a map keyed by them would merge the entries of different steps.

    A step's history lists every recorded answer to its journey question, newest first, as the companion's history
    table drew it (media/views/decisions.js at 4ef4925): the adopted value as the old engine recorded it, the person's
    words, their basis and channel, and whether the answer is in force. A Continue is left out: the old engine recorded
    none."""
    from ...core import decisions
    from ...core.journey import decision_basis
    from .journey import proposal_value

    steps_of = {f"journey:{step}": step for step in x.rows}
    in_force = {row["decision"]["decision_id"] for row in x.rows.values() if row.get("decision")}
    history: dict[str, list] = {}
    chosen = None
    for record in decisions.history(x.study):
        step = steps_of.get(record.get("question_id") or "")
        if step is None or record["option_id"] == "continue":
            continue
        chosen = record["option_id"] if step == "model_choice" else chosen
        words = record.get("words")
        value = proposal_value(x.study, record, x.copy["python"]["recorded_decision"]) if words else None
        history.setdefault(step, []).insert(0, {
            "value": _old_value(x, step, record, value, chosen) if words else None,
            "words": "\n".join(words["texts"]) if words else None,
            "basis": decision_basis(record, value) if words else "automatic", "channel": words["channel"] if words else None,
            "write_sequence": record["write_sequence"], "current": record["decision_id"] in in_force,
        })

    wanted = {identifier for row in x.rows.values() for identifier in row["results"]}
    metadata_of = _result_metadata(x, wanted) if wanted else {}
    return {
        step: {
            "history": history.get(step, []),
            "results": [{"id": identifier, **metadata_of.get(identifier, {})} for identifier in row["results"]],
        }
        for step, row in x.rows.items() if step in history or row["results"]
    }


def _old_value(x: Evidence, step: str, record: Mapping, adopted: object, chosen: str | None) -> object:
    """The value the old engine recorded for an answer, which the companion's history put in words
    (media/copy/junior.js, `value`, at 4ef4925). An adopted option recorded the declared prediction moment, the
    Preparation draft, and the chosen model and the model the final test opens as the model's old slot; any other
    value is the one the person's words were read against."""
    from ...core import decisions

    option = record["words"]["channel"] == decisions.CHAT_CHOICE
    if step == "prediction_time" and option:
        return x.declaration["prediction_moment"]
    if step == "preprocessing" and option and record["option_id"] == "draft":
        draft = _preparation_draft(x)
        return draft["value"] if draft else adopted
    if step == "model_choice":
        return _old_slot(x, record["option_id"])
    if step == "final_test" and chosen is not None:
        return {"model": _old_slot(x, chosen)}
    return adopted


def _result_metadata(x: Evidence, wanted: set) -> dict:
    """The Configuration and request of each wanted development result, read from the Study journal and manifests
    without opening a stored row body."""
    from ...core import study_write, write_journal

    explored = {
        write.identifier: {"request": write.request}
        for write in explorations.completed_writes(x.journal, require_exact_marks=True)
        if write.identifier in wanted
    }
    attempts = {}
    observations = {}
    for entry in x.journal:
        if entry["command"] != study_write.RUN_ML or entry.get("outcome") != write_journal.COMPLETED:
            continue
        attempt_id = next((item["id"] for item in entry["written"] if item["kind"] == study_write.ATTEMPT), None)
        if attempt_id is None:
            continue
        manifest = layout.read_manifest(x.study, attempt_id)
        config = manifest["effective_config"]
        if config.get("partition") != DEV:
            continue
        name = (config.get("configuration") or {}).get("id")
        if not name:
            continue
        metadata = {"configuration": name, "request": manifest["request_id"]}
        attempts[attempt_id] = metadata
        for item in entry["written"]:
            if item["kind"] == "observation_set":
                observations[item["id"]] = metadata

    assessed = {
        row["assessment_id"]: observations[row["observation_set_id"]]
        for row in layout.assessment_records(x.study) if row["observation_set_id"] in observations
    }
    compared = {
        row["comparison_id"]: assessed[row["roles"]["candidate_assessment_id"]]
        for row in layout.comparison_records(x.study) if row["roles"]["candidate_assessment_id"] in assessed
    }
    return {identifier: metadata for identifier, metadata in {**explored, **attempts, **assessed, **compared}.items() if identifier in wanted}


def now_step(steps: Mapping) -> str | None:
    """The step whose card is Now. Models runs without a pause: while it is current, Now stays on the Exploration, as the
    approved twin's cards do at states 10 and 11."""
    current = steps["current"]
    if current is None:
        return None
    return _TRAIN_EDA if current["step"] == _MODELS else current["step"]


def _step_mapping(x: Evidence, step: str) -> dict[str, NamedValue]:
    from .journey import AUTO_MPG_DATA_SOURCE

    copy = x.copy["python"]
    row_unit = copy["data_card_text"]["labels"]["not_stated"]
    if x.declaration.get("data_source") == AUTO_MPG_DATA_SOURCE:
        row_unit = copy["feature_and_measure_proposals"]["feature_observation_unit"]
    share = x.criterion["min_share"] if x.criterion else DEFAULT_MIN_SHARE
    decision = (x.rows.get("success_criterion") or {}).get("decision")
    return {
        "row_unit": row_unit, "sealed": x.sealed_value(), **dict(dev=x.dev_value()),
        "k": x.declared("memberships.folds", x.declaration["memberships"]["folds"]),
        "min_share": _derived(x, decision["decision_id"], "min_share", share, "pct0") if decision and x.criterion else
        _engine(x, "DEFAULT_MIN_SHARE", share, "pct0"),
    }


def card(x: Evidence, row: Mapping, now: str | None, data_card: Mapping | None = None) -> dict:
    step = row["step"]
    texts = x.copy["step_cards"]["steps"][step]
    state = "done" if row["state"] == "done" and step != now else "current" if step == now else "upcoming"
    if step == _MODELS and now == _TRAIN_EDA and row["state"] == "current":
        state = "upcoming"
    kind, illustrative = PICTURES[step]
    questions = []
    if state != "upcoming":
        specs = [spec for spec in QUESTIONS if spec["step"] == step]
        questions = [_question(x, spec, index + 1) for index, spec in enumerate(specs)]
    mapping = _step_mapping(x, step)
    data = None
    if kind in ("partition_strip", "sealed_once"):
        data = {"development": x.dev, "sealed": x.sealed}
    elif kind in ("moment_timeline", "variables_board") and questions:
        data = questions[0]["chart_data"]
    elif kind == "row_card" and data_card is not None:
        data = data_card
    no_chart = None
    if questions and all(question["chart"] is None for question in questions):
        no_chart = x.copy["step_cards"]["no_chart_pending"]["en"]
    return {
        "step": step, "n": row["n"], "name": row["name"], "short": row["short"], "moment": row["moment"], "state": state,
        "picture": {"kind": kind, "caption": _filled(texts["caption"]["en"], mapping), "more": _filled(texts["more"]["en"], mapping),
                    "illustrative": illustrative, "data": data},
        "prepares": texts["prepares"]["en"], "questions": questions, "no_chart": no_chart,
        "limit": texts["limit"]["en"], "next": texts["next"]["en"],
        "decision": decision_words(x, step) if state == "done" else None,
    }


def build(x: Evidence, *, select: str | None, data_card: Mapping | None = None) -> dict:
    """`journey.cards` (`step-cards/1`): every step's card, or the one `select` names (`current` for Now's)."""
    now = now_step(x.steps)
    rows = x.steps["list"]
    if select == "current":
        rows = [row for row in rows if row["step"] == now]
    elif select is not None:
        rows = [row for row in rows if row["step"] == select]
    current = next((row["n"] for row in x.steps["list"] if row["step"] == now), None)
    return {"schema_version": SCHEMA, "current": current, "total": x.steps["total"],
            "steps": [card(x, row, now, data_card) for row in rows]}


# --- the path's value words (panel_digest.py:431-474, with the panel's fallback lines) ----------------------------------

def path_words(x: Evidence) -> None:
    """Set each done step's `value_words` to the line the twin's path shows: the value in force in words, then the
    figures of its current records, every number a cited segment (D-627 item 2)."""
    python = x.copy["python"]
    report = x.copy["lesson"]["report"]["value_words"]
    headlines = python["headlines"]
    fallback = x.copy["panel"]["figures"]["fallbackHeadlines"]

    def line(parts: Sequence[str | list[Segment]]) -> str | list[Segment]:
        segments: list[Segment] = []
        for index, part in enumerate(parts):
            if index:
                segments.append({"text": headlines["join"]})
            segments.extend([{"text": part}] if isinstance(part, str) else part)
        if segments and "record_id" not in segments[0]:
            segments[0] = {"text": _cap(segments[0]["text"])}
        segments.append({"text": "."})
        merged: list[Segment] = []
        for segment in segments:
            if merged and "record_id" not in merged[-1] and "record_id" not in segment:
                merged[-1] = {"text": merged[-1]["text"] + segment["text"]}
            else:
                merged.append(dict(segment))
        return _plain(merged)

    def segments(template: str, values: Mapping[str, NamedValue]) -> list[Segment]:
        return fill(template, lambda *_: Unavailable.MISSING, values=values)

    for row in x.steps["list"]:
        step = row["step"]
        if row["state"] != "done":
            row["value_words"] = None
            continue
        words = None
        decision = row.get("decision")
        if step == "discover_data":
            rows = _derived(x, x.workload_id, "total_rows", x.dev + x.sealed, "int")
            words = _filled(fallback["discover_data"]["variants"]["with_rows"],
                            dict(rows=rows, dev=x.dev_value(), sealed=x.sealed_value()))
        elif step == "prediction_time" and decision:
            # A moment the person restated is the Decision's option; an adoption keeps the declared moment.
            restated = row["value_words"] if row["value_words"] != adoption_label() else None
            words = line([headlines["quoted_decision"].format(value=restated or x.declaration["prediction_moment"])])
        elif step == "feature_availability" and decision:
            kept, excluded, _ = _availability(x)
            availability = python["automation"]["availability"]
            reasons = python["automation"]["availability_reasons"]
            status = {name: x.declaration["columns"][name]["availability"]["value"] for name in excluded}
            parts = []
            if kept:
                parts.append(availability["kept"].format(kept_columns=_join(sorted(kept))))
            if excluded:
                named = [availability["reason"].format(
                    column=name, reason=reasons["not_available" if status[name] == "not_available" else "uncertain_excluded"],
                ) for name in sorted(excluded)]
                parts.append(availability["excluded"].format(excluded_columns=_join(named)))
            words = line([availability["separator"].join(parts)])
        elif step == "split" and decision:
            folds = x.declared("memberships.folds", x.declaration["memberships"]["folds"])
            kind = report["cv_kinds"]["temporal_folds"] if x.declaration.get("split_order_column") else ""
            words = line([segments(report["split_cv"], {"folds": folds, "kind": kind, "seed": ""})])
        elif step == "error_metric" and decision:
            names = {"mae": python["automation"]["mae_name"]}
            words = line([names.get(decision["option_id"], decision["option_id"])])
        elif step == "success_criterion" and decision and x.criterion:
            share = _derived(x, decision["decision_id"], "min_share", x.criterion["min_share"], "pct0")
            words = line([segments(report["criterion_mae_reduction"], {"share": share})]) \
                if x.criterion["metric"] == "mae_reduction" else None
        elif step == "structural_eda":
            found = x.explored(step, "quality")
            if found:
                identifier, values = found
                words = line([segments(headlines["quality"], {
                    "rows": _record(identifier, "values.n_rows", values["n_rows"], "int"),
                    "duplicates": _record(identifier, "values.duplicates.n_rows", values["duplicates"]["n_rows"], "int"),
                })])
        elif step == "preprocessing" and decision and decision["option_id"] == "default":
            # The old engine's words for the default preparation, adopted instead of the draft.
            words = line([report["preparation_default"]])
        elif step == "preprocessing" and decision:
            draft = quality_verdicts(x) or {"columns": []}
            logs = [column["column"] for column in draft["columns"] if "log_transform" in column["parameters"]]
            changed = [column for column in draft["columns"] if column["changed"]]
            if logs and len(logs) == len(changed):
                words = line([report["log_transform"].format(columns=_join(logs))])
        elif step == "train_eda":
            found = x.explored(step, "target_summary")
            if found:
                identifier, values = found
                before, _, after = headlines["target_mean"].partition("{value}")
                mean = _record(identifier, "values.mean", values["mean"], "auto")
                words = line([[{"text": before}, *segments("{mean}", {"mean": mean}), {"text": f" {x.unit}{after}"}]])
        elif step == "models":
            words = fallback["models"]
        elif step == "model_variant" and decision:
            selected = x.variants()
            trials = python["trials"]
            change = {"ridge_nested_cv": trials["tuned"], "ridge_stronger": trials["regularisation"]["strong"],
                      "ridge_weaker": trials["regularisation"]["weak"]}
            described = [change.get(name) or trials["family"].get(name) or name for name in selected]
            if described:
                words = line([report["variants" if len(described) > 1 else "variant"].format(words=_join(described))])
        elif step == "model_choice" and decision:
            words = line(_model_parts(x, decision["option_id"], x.comparisons().get(decision["option_id"]),
                                      _cap(_model_name(x, decision["option_id"]))))
        elif step == "final_test" and decision:
            final = x.final()
            name = _cap(_model_name(x, final[1]).removeprefix("the ")) if final else None
            if final and name:
                opened = x.copy["panel"]["junior"]["value"]["final_test"]["template"].format(model=name)
                words = line(_model_parts(x, final[1], final[0], opened))
        elif step == "conclusion" and decision:
            words = line([python["pickers"]["verdicts"].get(decision["option_id"], decision["option_id"])])
        row["value_words"] = words


def _model_parts(x: Evidence, name: str, record: Mapping | None, value: str) -> list:
    if record is None or x.measure is None:
        return [value]
    headlines = x.copy["python"]["headlines"]
    models = record["tabular"]["models"]
    identifier = record["comparison_id"]
    mine = CitedValue(models["candidate"][x.measure], f"tabular.models.candidate.{x.measure}", identifier, "auto")
    base = CitedValue(models["control"][x.measure], f"tabular.models.control.{x.measure}", identifier, "auto")
    metric = headlines["error"] if x.measure == "mae" else x.measure.upper()
    figures = fill(headlines["against"], lambda *_: Unavailable.MISSING, values={
        "metric": metric, "value": mine, "baseline": base,
    })
    # The old line names the unit after each figure ("3.69 mpg against 7.16 mpg").
    out: list[Segment] = []
    for segment in figures:
        out.append(segment)
        if "record_id" in segment:
            out.append({"text": f" {x.unit}"})
    return [value, out]


# --- the glossary of the screen and the predictions (cmd_explain.py:183-249) --------------------------------------------

def _evaluation_resolver(x: Evidence):
    """Resolve the old `evaluate.regression` and `eda.target_summary` slots of the glossary and learn texts."""
    comparisons = x.comparisons()
    models = x.models_assessments()
    pattern = re.compile(r"^(models|intervals|deltas)\.\[(fit\.[a-z]+)\]\.(mae|rmse|mean_residual)(?:\.(point|low|high))?$")
    names = {"fit.linear": "linear", "fit.baseline": "mean_baseline"}

    def resolve(kind, slot, path):
        if kind != "slot":
            return Unavailable.MISSING
        if slot == "eda.target_summary":
            found = x.explored(_TRAIN_EDA, "target_summary")
            if found and path in ("mean", "sd") and _number(found[1].get(path)):
                return CitedValue(found[1][path], f"values.{path}", found[0])
            return Unavailable.MISSING
        if slot != "evaluate.regression":
            return Unavailable.MISSING
        match = pattern.match(path)
        if match is None:
            return Unavailable.MISSING
        group, model, metric, bound = match.groups()
        name = names.get(model)
        record = comparisons.get("linear")
        if record is not None:
            tabular = record["tabular"]
            side = "candidate" if name == "linear" else "control"
            if group == "models" and bound is None:
                return CitedValue(tabular["models"][side][metric], f"tabular.models.{side}.{metric}", record["comparison_id"])
            if group == "intervals" and bound in ("low", "high") and metric in tabular["models"][side]["intervals"]:
                value = tabular["models"][side]["intervals"][metric][bound]
                return CitedValue(value, f"tabular.models.{side}.intervals.{metric}.{bound}", record["comparison_id"])
            if group == "deltas" and name == "linear" and bound in ("point", "low", "high") and metric in tabular["differences"]:
                value = tabular["differences"][metric][bound]
                return CitedValue(value, f"tabular.differences.{metric}.{bound}", record["comparison_id"])
            return Unavailable.MISSING
        if models is not None and group == "models" and bound is None and name in models and metric in models[name]["metrics"]:
            return CitedValue(models[name]["metrics"][metric], f"metrics.{metric}", models[name]["id"])
        return Unavailable.MISSING
    return resolve


def _template(x: Evidence, template: str | None, extra: Mapping[str, str] | None = None) -> list[Segment] | None:
    """A glossary or learn template, filled, or None when one of its values is not recorded yet (`needs_results`)."""
    if not template:
        return None
    text = template.replace("<unit>", x.unit)
    for name, value in (extra or {}).items():
        text = text.replace(f"<{name}>", value)
    if re.search(r"<[a-z_]+>", text):
        return None
    filled = fill(text, _evaluation_resolver(x), slots=("evaluate.regression", "eda.target_summary"))
    if filled == [{"text": Unavailable.MISSING.value}] or filled == [{"text": Unavailable.STALE.value}]:
        return None
    return filled


def _glossary_entry(x: Evidence, term: str, entry: Mapping) -> dict:
    example = _template(x, entry.get("cited_example"))
    return {"term": entry["term"], "definition": entry["definition"], "cited_example": _plain(example) if example else None,
            "hypotrail_term": HYPOTRAIL_TERMS.get(term)}


def glossary(x: Evidence, pause: Mapping | None) -> dict:
    """The glossary entries of the current screen: the step's concept, the places the companion's copy marks for that step
    and for the path's ledger, and the proposal of a decision pause; each with its filled example and its GLOSSARY.md term.
    The journey panel marks only the concept card's term; the panel's notions list shows every entry."""
    terms = x.copy["glossary"]["terms"]
    step = now_step(x.steps)
    wanted: list[str] = []
    if step is not None:
        concept = x.copy["steps"]["steps"].get(step, {}).get("concept")
        wanted += [concept] if concept else []
        wanted += list(_MARKED.get(step, ()))
    if pause and pause.get("proposal"):
        wanted.append("proposal")
    wanted += list(_LEDGER_TERMS)
    return {term: _glossary_entry(x, term, terms[term]) for term in dict.fromkeys(wanted) if term in terms}


def notions(x: Evidence, current_glossary: Mapping) -> list[dict]:
    """The panel's terms in first-seen step order, alongside the current screen's glossary."""
    terms = x.copy["glossary"]["terms"]
    wanted = []
    for step, row in x.rows.items():
        if row["state"] not in ("done", "current"):
            continue
        concept = x.copy["steps"]["steps"].get(step, {}).get("concept")
        if concept:
            wanted.append(concept)
        wanted.extend(_MARKED.get(step, ()))
    wanted.extend(current_glossary)
    return [{"id": term, **(current_glossary[term] if term in current_glossary else _glossary_entry(x, term, terms[term]))}
            for term in dict.fromkeys(wanted) if term in terms]


def predictions(x: Evidence) -> list[dict]:
    """The "Predict before you look" items of Now's step (learn.json), each reveal filled once its values are recorded."""
    step = now_step(x.steps)
    out = []
    for item in x.copy["learn"]["predictions"]:
        if item.get("task") != "regression" or item["step"] != step:
            continue
        sign = None
        spec = item.get("sign")
        if isinstance(spec, Mapping):
            reference = spec["ref"].removeprefix("slot:")
            slot, _, path = reference.partition(":")
            value = _evaluation_resolver(x)("slot", slot, path)
            if isinstance(value, CitedValue):
                sign = spec["positive" if value.value > 0 else "negative" if value.value < 0 else "zero"]
        reveal = _template(x, item["reveal"], {"sign": sign} if sign else None)
        out.append({"id": item["id"], "step": item["step"], "question": item["question"],
                    "choices": [{"id": choice["id"], "label": choice["label"]} for choice in item["choices"]],
                    "reveal": _plain(reveal) if reveal else None, "available": reveal is not None})
    return out


# --- the recorded variants, the brief, the evidence and the data views ---------------------------------------------------

def variants(x: Evidence) -> dict:
    """`ledger.variants` (#306 item 6): the budget used and its maximum, and the recorded variants in slot order."""
    from .variants import MAX_VARIANTS, used_variants

    manifests = [layout.read_manifest(x.study, identifier) for identifier in layout.attempt_ids(x.study)]
    used = used_variants(x.spec, manifests)
    selected = x.variants()
    items = []
    for index, name in enumerate(selected):
        slot = "fit.variant" if index == 0 else f"fit.variant:{index + 1}"
        if name == "ridge_nested_cv":
            item = {"kind": "tuned"}
        elif name in ("ridge_stronger", "ridge_weaker"):
            item = {"kind": "regularisation", "strength": "strong" if name == "ridge_stronger" else "weak"}
        elif name.startswith("drop_group:"):
            item = {"kind": "drop_group", "group": name.partition(":")[2]}
        else:
            item = {"kind": "family", "family": name}
        items.append({"slot": slot, "configuration": name, **item})
    return {"used": len(used), "max": MAX_VARIANTS, "items": items}


def brief(x: Evidence) -> dict | None:
    """The Workload's declared brief, block 0 of step 1 (#306 item 1), with its two errors filled as cited segments."""
    declared = x.declaration.get("brief")
    if not declared:
        return None
    values: dict[str, NamedValue] = {}
    for key in ("current_method_error", "target_error"):
        error = declared.get(key)
        if error:
            values[key] = [CitedValue(error["value"], f"brief.{key}.value", x.workload_id, "f1"), f" {error['unit']}"]

    def text(value):
        if isinstance(value, str):
            segments: list[Segment] = []
            for part in re.split(r"(\{current_method_error\}|\{target_error\})", value):
                name = part[1:-1] if part.startswith("{") and part[1:-1] in values else None
                if name:
                    cited, unit = values[name]
                    segments.append({"text": fmt_number(cited.value, cited.format), "value": cited.value,
                                     "path": cited.path, "record_id": cited.record_id, "format": cited.format})
                    segments.append({"text": unit})
                elif part:
                    segments.append({"text": part})
            return _plain([dict(segment) for segment in _merge(segments)])
        if isinstance(value, Mapping):
            return {key: text(item) for key, item in value.items()}
        return value
    return text(dict(declared))


def _merge(segments: Sequence[Segment]) -> list[Segment]:
    merged: list[Segment] = []
    for segment in segments:
        if merged and "record_id" not in merged[-1] and "record_id" not in segment:
            merged[-1] = {"text": merged[-1]["text"] + segment["text"]}
        else:
            merged.append(dict(segment))
    return merged


def evidence(x: Evidence) -> dict:
    """The old `evidence` view (#306 item 4): the registered aggregates behind the charts of steps 7 to 14, by record ID
    and by the old slot. It holds the explorations' values, the Assessments' metrics, the Comparisons' aggregates and the
    values derived at read from them; never a per-row value."""
    build(x, select=None)  # the cards' fillers record the values they derive at read (`x.derived`)
    by_id: dict[str, dict] = {}
    by_slot: dict[str, str] = {}
    for step in ("split", "structural_eda", "train_eda"):
        for identifier in (x.rows.get(step) or {}).get("results", ()):
            record = x.exploration(identifier)
            if record is None or record["partition"] != DEV:
                continue
            # The registered record, its citations' paths starting at `values`; a group under the small-count bound
            # keeps only its count, as in the diagnostics.
            by_id[identifier] = _without_small_statistics(_without_small_groups(record))
            analysis, column = record["analysis"], record["column"]
            slot = {"quality": "eda.quality", "split": "split"}.get(analysis, f"eda.{analysis}")
            by_slot[f"{slot}:{column}" if column else slot] = identifier
    models = x.models_assessments()
    if models:
        for name, item in models.items():
            by_id[item["id"]] = {"configuration": name, "metrics": item["metrics"]}
            by_slot[_SLOT[name]] = item["id"]
        diagnostics = x.diagnostics()
        if diagnostics is not None:
            # The aggregates of the development diagnostics; the scatter's points are per row and stay out.
            # A group under the small-cell bound keeps its count only: its errors would come from a handful of rows.
            by_id[models["linear"]["id"]]["diagnostics"] = {
                key: value for key, value in diagnostics.items() if key not in ("scatter", "by_feature", "residuals_by")
            } | {
                "scatter": {key: value for key, value in diagnostics["scatter"].items() if key == "n_rows"},
                "by_feature": [{**feature, "groups": [_large(group) for group in feature.get("groups") or ()]}
                               for feature in diagnostics.get("by_feature") or ()],
                "residuals_by": [{**period, "groups": [_large(group) for group in period.get("groups") or ()]}
                                 for period in diagnostics.get("residuals_by") or ()],
                "linear_checks": _checks_without_small_bins(diagnostics.get("linear_checks") or {}),
            }
            by_slot["diag.regression"] = models["linear"]["id"]
    comparisons = x.comparisons()
    for name, record in comparisons.items():
        by_id[record["comparison_id"]] = {"tabular": record["tabular"]}
        by_slot[f"evaluate.regression:{name}"] = record["comparison_id"]
    if "linear" in comparisons:
        by_slot["evaluate.regression"] = comparisons["linear"]["comparison_id"]
        selection = x.selection()
        if selection:
            by_id[comparisons["linear"]["comparison_id"]]["selection"] = selection
    final = x.final()
    if final:
        record, configuration = final
        by_id[record["comparison_id"]] = {"tabular": record["tabular"], "configuration": configuration}
        by_slot["final_test.evaluation"] = record["comparison_id"]
        if x.criterion is not None:
            metric = x.criterion["metric"].removesuffix("_reduction")
            for compared in filter(None, (comparisons.get(configuration), record)):
                reference = compared["tabular"]["models"]["control"][metric]
                bound = reference * (1 - x.criterion["min_share"])
                _derived(x, compared["comparison_id"], "criterion_bound", bound, "f2")
    # The frozen Workload declaration: the counts, folds and brief that cards and lines cite.
    by_id[x.workload_id] = {key: x.declaration[key] for key in ("memberships", "brief", "columns") if key in x.declaration}
    # The frozen feature availability snapshot that the Available variables digest cites: counts only.
    availability = next((entry["artifact_id"] for entry in x.spec["artifacts"] if entry["ref"].get("role") == "tabular_feature_availability"), None)
    if availability is not None:
        from .study import feature_availability_snapshot

        counts = feature_availability_snapshot(x.declaration)
        by_id[availability] = {key: counts[key] for key in ("available", "unavailable", "uncertain")}
    for record_id, values in x.derived.items():
        # A copy: the cached exploration records and the derived values stay as the cards read them.
        by_id[record_id] = deepcopy(by_id.get(record_id, {}))
        _merge_into(by_id[record_id], deepcopy(values))
    return {"values": {"byId": by_id, "bySlot": by_slot}}


def _merge_into(target: dict, served: Mapping) -> None:
    for key, value in served.items():
        if isinstance(value, Mapping) and isinstance(target.get(key), dict):
            _merge_into(target[key], value)
        else:
            target[key] = value


def _checks_without_small_bins(checks: Mapping) -> dict:
    """The linear checks with each non-linearity bin under the small-cell bound reduced to its number and count: its
    range and gap come from a handful of rows."""
    from .diagnostics import SMALL_CELL_ROWS as SMALL

    out = dict(checks)
    if isinstance(checks.get("nonlinearity"), list):
        out["nonlinearity"] = [
            {**item, "bins": [bin_ if bin_.get("n", 0) >= SMALL else {"bin": bin_.get("bin"), "n": bin_.get("n")}
                              for bin_ in item.get("bins") or ()]}
            for item in checks["nonlinearity"]
        ]
    return out


def _small_null_band(values: Mapping) -> bool:
    """Whether a `mean_by` null band was computed over small groups: with fewer than two large groups, the old spread
    falls back to every group (`target_exploration._spread`)."""
    from .target_exploration import MIN_GROUP_ROWS

    large = [group for group in values.get("groups") or () if group.get("n_rows", 0) >= MIN_GROUP_ROWS and _number(group.get("mean"))]
    return len(large) < 2


def _band_flags(chart: Mapping | None) -> dict | None:
    """A null band's chart reduced to its statistic's words and its flag."""
    return None if chart is None else {key: chart[key] for key in ("statistic", "outside") if key in chart}


def _without_small_statistics(record: Mapping) -> dict:
    """A copy of an exploration record in which the target statistics of a set of rows under the small-count bound
    keep only their counts: a special value's mean target, the folded `other` group's mean, and a null band computed
    over small groups (count and flag only)."""
    from .target_exploration import MIN_GROUP_ROWS

    out = deepcopy(dict(record))
    values = out.get("values")
    if not isinstance(values, dict):
        return out
    if record.get("analysis") == "special_values":
        values["special_values"] = [
            item if item.get("n_rows", 0) >= MIN_GROUP_ROWS else {key: value for key, value in item.items() if key != "mean_target"}
            for item in values.get("special_values") or ()
        ]
    if record.get("analysis") == "mean_by":
        other = values.get("other")
        if isinstance(other, dict) and other.get("n_rows", 0) < MIN_GROUP_ROWS:
            values["other"] = {key: value for key, value in other.items() if key != "mean"}
        band = values.get("null_band")
        if isinstance(band, dict) and _small_null_band(record["values"]):
            values["null_band"] = {**band, "chart": _band_flags(band.get("chart"))}
    return out


def _without_small_groups(value):
    """A copy of a registered value in which every group flagged under the small-count bound keeps only its count."""
    if isinstance(value, Mapping):
        if value.get("small_count") or value.get("small_cell"):
            return _large(value)
        return {key: _without_small_groups(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_small_groups(item) for item in value]
    return value


def _large(group: Mapping) -> dict:
    if group.get("small_cell") or group.get("small_count"):
        return {key: group[key] for key in ("value", "n", "n_rows", "small_cell", "small_count") if key in group}
    return dict(group)


def data(x: Evidence) -> dict:
    """The old `data` view (#306 item 7), within the access boundary: the counted sample's rows only once a write has
    recorded that look (`explore --analysis data_card`), the development rows that look found holding a declared special
    value, without the target, and the declared column dictionary.

    Each column carries the pinned Case's definition (`case_display.json`, from the twin's step 1 card) and its missing
    count once the structural step's Quality look holds it; without either, the field is None (#563)."""
    columns = x.declaration["columns"]
    definitions = _case_display(x).get("dictionary", {})
    quality = x.explored("structural_eda", "quality")
    missing = {
        item["column"]: item["n_missing"] for item in (quality[1].get("missing") if quality else None) or ()
        if isinstance(item, Mapping) and isinstance(item.get("column"), str) and type(item.get("n_missing")) is int
    }
    dictionary = [{"name": name, "role": column["role"], "type": column["type"], "group": column.get("group"),
                   "unit": column.get("unit"), "description": definitions.get(name, {}).get("description"),
                   "description_fr": definitions.get(name, {}).get("description_fr"), "n_missing": missing.get(name)}
                  for name, column in columns.items()]
    found = _data_card(x)
    sample = {"result_id": found[0], **found[1]["values"]["rows"]} if found else None
    special = found[1]["values"].get("special_rows") if found else None
    return {"target": {"column": x.target, "unit": x.unit}, "development": {"rows": x.dev}, "columns": dictionary,
            "sample": sample, "special_rows": {"result_id": found[0], **special} if special else None}


# What the chat's step card (`card_fold`, chadlis/hypotrail#589 item 1) reads of the cards' own evidence.
model_name = _model_name
model_selection = _selection
