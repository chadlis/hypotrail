"""The Journey's recorded chart data as tidy rows and a chart encoding, for the Study notebook (chadlis/hypotrail#590).

The lesson page draws each step card's `chart_data` as an SVG. The notebook gives the same data to the tools a data
scientist reads it with: one pandas DataFrame per question, built from `rows`, and one Altair chart, built from
`chart`. Nothing is computed here beyond reshaping: every number is one the Journey recorded.
"""

from math import isfinite


def _number(value) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _bars(pairs, label: str = "label", value: str = "value") -> tuple[list[dict], dict | None]:
    rows = [{label: str(name), value: number} for name, number in pairs if _number(number)]
    return rows, ({"mark": "bar", "x": f"{value}:Q", "y": f"{label}:N"} if rows else None)


def _bins(bins, stage: str) -> list[dict]:
    return [{"stage": stage, "bin": f"{item.get('low'):g} to {item.get('high'):g}", "low": item.get("low"),
             "rows": item.get("n_rows"), "share": item.get("share")}
            for item in bins or () if isinstance(item, dict) and _number(item.get("low")) and _number(item.get("high"))]


def _board(columns) -> list[dict]:
    # A board names its column under "name", a verdicts table under "column", as the lesson page reads them.
    keys = ("group", "known_at", "state", "reason", "kept", "changed", "text")
    return [{"column": column.get("name") or column.get("column"), **{key: column[key] for key in keys if key in column}}
            for column in columns or () if isinstance(column, dict)]


def _per_fold(configurations) -> list[dict]:
    return [{"model": item.get("slot"), "fold": fold, "error": value}
            for item in configurations or () if isinstance(item, dict)
            for fold, value in enumerate(item.get("per_fold") or (), 1) if _number(value)]


def _shorthand(question: dict) -> tuple[list[dict], dict | None]:
    """The rows of a question's chart data and how to draw them in Altair's shorthand, "column:type"."""
    data, kind = question.get("chart_data"), question.get("chart")
    if not isinstance(data, dict):
        return [], None
    if kind in ("bars", "criterion_example"):
        return _bars((bar.get("label") or bar.get("id"), bar.get("value")) for bar in data.get("bars") or ())
    if kind == "partition_strata":
        return _bars((("Development", data.get("development")), ("Final test", data.get("sealed"))), "part", "rows")
    if kind == "metric_bars":
        return _bars(((f"row {index}", value) for index, value in enumerate(data.get("errors") or (), 1)), "row", "error")
    if kind == "dev_vs_final":
        development, final = data.get("development") or {}, data.get("final") or {}
        rows = [{"rows": part, "model": name, data.get("measure") or "error": values.get(name)}
                for part, values in (("development", development), ("final test", final))
                for name in ("model", "reference") if _number(values.get(name))]
        measure = data.get("measure") or "error"
        return rows, ({"mark": "bar", "x": f"{measure}:Q", "y": "rows:N", "color": "model:N"} if rows else None)
    if kind == "trend_by_bins":
        rows = [{"group": group.get("value"), "mean": group.get("mean"), "rows": group.get("n_rows"),
                 "low": (group.get("interval") or {}).get("low"), "high": (group.get("interval") or {}).get("high")}
                for group in data.get("groups") or () if isinstance(group, dict) and _number(group.get("mean"))]
        return rows, ({"mark": "point", "x": "mean:Q", "y": "group:N"} if rows else None)
    if kind == "residual_by_feature":
        return _bars(((group.get("value"), group.get("mean_residual")) for group in data.get("groups") or ()),
                     data.get("column") or "group", "mean_residual")
    if kind == "histogram":
        keys = ("n", "min", "q25", "median", "mean", "q75", "max", "sd")
        row = {key: data.get(key) for key in keys if _number(data.get(key))}
        return ([row] if row else []), None
    if kind == "distribution_before_after":
        rows = _bins(data.get("bins"), "before") + _bins(data.get("log_bins"), "after")
        return rows, ({"mark": "bar", "x": "bin:O", "y": "rows:Q", "color": "stage:N", "column": "stage:N"} if rows else None)
    if kind == "correlation":
        rows = [{"a": pair.get("a"), "b": pair.get("b"), "measure": pair.get("measure"), "value": pair.get("value"),
                 "flagged": pair.get("flag")} for pair in data.get("pairs") or () if isinstance(pair, dict) and _number(pair.get("value"))]
        return rows, ({"mark": "rect", "x": "a:N", "y": "b:N", "color": "value:Q"} if rows else None)
    if kind == "folds":
        rows = [{key: block.get(key) for key in ("fold", "n_rows", "min", "max")} for block in data.get("blocks") or () if isinstance(block, dict)]
        return rows, ({"mark": "bar", "x": "fold:O", "y": "n_rows:Q"} if rows else None)
    if kind == "model_dots":
        rows = [{"fold": item.get("fold"), "model": name, "error": item.get(name)}
                for item in data.get("folds") or () if isinstance(item, dict)
                for name in item if name != "fold" and _number(item.get(name))]
        return rows, ({"mark": "point", "x": "fold:O", "y": "error:Q", "color": "model:N"} if rows else None)
    if kind in ("per_fold_dots", "one_se_rule"):
        rows = _per_fold(data.get("configurations"))
        return rows, ({"mark": "point", "x": "fold:O", "y": "error:Q", "color": "model:N"} if rows else None)
    if kind == "criterion_gauge":
        row = {key: data.get(key) for key in ("gain", "low", "high", "minimum", "status") if key in data}
        return ([row] if row else []), None
    if kind in ("variables_board", "moment_timeline", "verdicts_table"):
        return _board(data.get("columns")), None
    return [], None


_TYPES = {"Q": "quantitative", "N": "nominal", "O": "ordinal"}


def _channel(shorthand: str) -> dict:
    # A column name comes from the data (a feature, a measure): Altair would read a ":" in it as the type, and Vega-Lite a
    # "." or a bracket as a nested field. The type is given apart, and those characters are escaped for Vega-Lite.
    name, code = shorthand.rsplit(":", 1)
    escaped = "".join("\\" + char if char in ".[]\\" else char for char in name)
    return {"field": escaped, "type": _TYPES[code]}


def frame(question: dict) -> tuple[list[dict], dict | None]:
    """The rows of a question's chart data and how to draw them, or no rows when it has no data.

    Each channel of the drawing is the keywords of an Altair channel: `alt.X(**chart["x"])`."""
    rows, chart = _shorthand(question)
    if chart is None:
        return rows, None
    return rows, {key: value if key == "mark" else _channel(value) for key, value in chart.items()}
