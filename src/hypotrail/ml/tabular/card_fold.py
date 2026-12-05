"""The step card fold: what the panel's card shows at a pause, as text the guide shows in the chat.

The owner accepted "the whole journey doable in the chat alone" (chadlis/hypotrail#589, item 1): a person who never
opens the panel reads, at each pause that decides on results, the card's readings and the figures its charts draw.
The readings are the step cards' own texts (`step_cards.build`). The figure lines are Hypotrail's own words, not
ported ones (ADR 0010, dated line 2026-12-05): every number is a cited segment of the Comparison it comes from, and
no chart rows are served (spec v2 §4.4 a).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ...core.cite import CitedValue, Segment, Unavailable, fill

SCHEMA = "journey-step-card/1"
TITLE = "The step's card as the engine reads it"
DEVELOPMENT = "Development evidence, out-of-fold predictions on the development rows (intervals at {level}; the differences are paired):"
FINAL = "Final evidence, the holdout (final test) opened once (intervals at {level}; the differences are paired):"
MODEL = "- {name}: MAE {mae} {unit} [{mae_low}; {mae_high}], RMSE {rmse} {unit} [{rmse_low}; {rmse_high}], mean residual {bias} {unit}."
AGAINST = "- {name} against {reference}: {measure} difference {difference} {unit}, paired interval [{low}; {high}]."
SELECTION = "Model choice, fold by fold (bands of one standard error, not 95% intervals):"
AGAINST_LINEAR = "- {name} against the linear model: mean {measure} difference over the folds {difference} {unit}, ± one standard error [{low}; {high}]."
RULE = "- The one-standard-error rule picks {name}: the simplest configuration whose mean {measure} is at most {bound} {unit}."

# The steps whose card the fold shows, by the id of the pause that waits. Models has no pause of its own: its card
# comes with the Variants pause, the next one. The conclusion's card stays the end's once every step is done.
STEPS_BY_PAUSE = {
    "train_eda": ("train_eda",), "model_variant": ("models", "model_variant"), "model_choice": ("model_choice",),
    "conclusion": ("conclusion",), "complete": ("conclusion",),
}
DEVELOPMENT_FIGURES = frozenset({"model_choice", "conclusion", "complete"})
FINAL_FIGURES = frozenset({"conclusion", "complete"})


def pause_key(pause: Mapping | None) -> str | None:
    """The key of `STEPS_BY_PAUSE` for a waiting pause, if any."""
    if pause is None:
        return None
    return "complete" if pause.get("kind") == "complete" else pause.get("id")


def _segments(value) -> list[Segment]:
    if value is None:
        return []
    return [{"text": value}] if isinstance(value, str) else [dict(segment) for segment in value]


def _filled(template: str, values: Mapping) -> list[Segment]:
    return fill(template, lambda *_: Unavailable.MISSING, values=values)


def _model_line(record_id: str, role: str, models: Mapping, name: str, unit: str) -> list[Segment]:
    model = models[role]
    base = f"tabular.models.{role}"

    def cited(path: str, value) -> CitedValue:
        return CitedValue(value, f"{base}.{path}", record_id, "f2")

    intervals = model.get("intervals") or {}
    values = {
        "mae": cited("mae", model["mae"]), "rmse": cited("rmse", model["rmse"]),
        "bias": cited("mean_residual", model["mean_residual"]),
    }
    for metric in ("mae", "rmse"):
        bounds = intervals.get(metric) or {}
        if not all(isinstance(bounds.get(end), (int, float)) for end in ("low", "high")):
            return []
        values[f"{metric}_low"] = cited(f"intervals.{metric}.low", bounds["low"])
        values[f"{metric}_high"] = cited(f"intervals.{metric}.high", bounds["high"])
    return _filled(MODEL.replace("{name}", name).replace("{unit}", unit), values)


def _difference_line(record: Mapping, name: str, reference: str, unit: str, measure: str) -> list[Segment]:
    difference = (record["tabular"].get("differences") or {}).get(measure) or {}
    if not all(isinstance(difference.get(end), (int, float)) for end in ("point", "low", "high")):
        return []
    record_id = record["comparison_id"]
    values = {
        key: CitedValue(difference[end], f"tabular.differences.{measure}.{end}", record_id, "f2")
        for key, end in (("difference", "point"), ("low", "low"), ("high", "high"))
    }
    template = AGAINST.replace("{name}", name).replace("{reference}", reference.lower()).replace("{unit}", unit)
    return _filled(template.replace("{measure}", measure.upper()), values)


def _selection_lines(x) -> list[list[Segment]]:
    """Model choice's chart beside the readings: each variant's paired fold difference with the linear model, then the
    configuration the one-standard-error rule picks, each value cited to the selection the linear model's Comparison serves."""
    from .step_cards import model_name as _model_name, model_selection as _selection

    found = _selection(x)
    if found is None:
        return []
    selection, comparisons = found
    source = comparisons["linear"]["comparison_id"]
    measure, unit = x.measure, x.unit
    lines = [[{"text": SELECTION}]]
    for name, difference in (selection.get("differences") or {}).items():
        if difference.get("against") != "linear" or name == "linear":
            continue
        values = {
            key: CitedValue(difference[key], f"selection.differences.{name}.{key}", source, "f2") for key in ("mean", "low", "high")
        }
        template = AGAINST_LINEAR.replace("{name}", _model_name(x, name, capital=True)).replace("{unit}", unit)
        lines.append(_filled(template.replace("{measure}", measure.upper()).replace("{difference}", "{mean}"), values))
    one_se = selection["one_se"]
    rule = RULE.replace("{name}", _model_name(x, one_se["pick"])).replace("{unit}", unit).replace("{measure}", measure.upper())
    lines.append(_filled(rule, {"bound": CitedValue(one_se["bound"], "selection.one_se.bound", source, "f2")}))
    return lines


def _heading(template: str, record: Mapping) -> list[Segment]:
    level = record["tabular"].get("level")
    if not isinstance(level, (int, float)):
        return [{"text": template.split(" (intervals at", 1)[0] + ":"}]
    return _filled(template, {"level": CitedValue(level, "tabular.level", record["comparison_id"], "pct0")})


def _figures(x, heading: str, records: Sequence[tuple[str, Mapping]]) -> list[list[Segment]]:
    """One line for the reference, then for each Configuration its line and its paired difference with the reference."""
    from .step_cards import model_name as _model_name

    if not records:
        return []
    unit = x.unit
    reference = _model_name(x, "mean_baseline", capital=True)
    first = records[0][1]
    lines = [_heading(heading, first), _model_line(first["comparison_id"], "control", first["tabular"]["models"], reference, unit)]
    for configuration, record in records:
        name = _model_name(x, configuration, capital=True)
        lines.append(_model_line(record["comparison_id"], "candidate", record["tabular"]["models"], name, unit))
        lines.append(_difference_line(record, name, reference, unit, x.measure or "mae"))
    return [line for line in lines if line]


def fold_lines(x, key: str) -> list[list[Segment]]:
    """The fold's lines at the pause `key`: each step's answered questions with their readings, then the figures."""
    from .step_cards import build

    lines: list[list[Segment]] = []
    for step in STEPS_BY_PAUSE.get(key, ()):
        card = next(iter(build(x, select=step)["steps"]), None)
        answered = [question for question in (card or {}).get("questions", ()) if question["status"] != "pending" and question["reading"]]
        if not answered:
            continue
        lines.append([{"text": f"**{card['name']}**"}])
        for question in answered:
            lines.append([{"text": f"- {question['text']}"}])
            for part in ("see", "conclude", "cannot"):
                if text := _segments(question["reading"].get(part)):
                    lines.append([{"text": "  - "}, *text])
    final = x.final() if key in FINAL_FIGURES else None
    if final is not None:
        record, configuration = final
        lines += _figures(x, FINAL, [(configuration, record)])
    if key in DEVELOPMENT_FIGURES:
        # The linear model first, then the variants in their adopted order, as the choice offers them.
        order = ("linear", *x.variants())
        development = sorted(x.comparisons().items(), key=lambda item: order.index(item[0]) if item[0] in order else len(order))
        if final is not None:
            development = [(name, record) for name, record in development if name == final[1]]
        lines += _figures(x, DEVELOPMENT, development)
        if key == "model_choice":
            lines += _selection_lines(x)
    return lines


def segments(lines: Sequence[Sequence[Segment]]) -> list[Segment]:
    """The lines as one sequence of segments, a newline between two lines, plain texts merged."""
    out: list[Segment] = []
    for index, line in enumerate(lines):
        for segment in [{"text": "\n"}] * bool(index) + list(line):
            if out and "record_id" not in segment and "record_id" not in out[-1]:
                out[-1] = {"text": out[-1]["text"] + segment["text"]}
            else:
                out.append(dict(segment))
    return out
