"""Render a self-contained lesson from the Journey's recorded, cited readings."""

from html import escape
from math import isfinite

from hypotrail.core.cite import CitedValue, Unavailable, fill
from hypotrail.report import decisions_chapter


# Chapter assignments in the pinned regression narrative (render_narrative.py).
_STEPS = (
    ("discover_data",),
    ("prediction_time", "feature_availability"),
    ("split", "error_metric", "success_criterion"),
    ("structural_eda", "train_eda"),
    ("preprocessing",),
    ("models", "model_variant"),
    ("model_choice",),
    ("final_test",),
    ("conclusion",),
)


def segments(value, cited: set[str]) -> str:
    if isinstance(value, str):
        return escape(value)
    rendered = []
    for part in value or ():
        text = escape(part["text"])
        identifier, path = part.get("record_id") or part.get("result_id"), part.get("path")
        if identifier and path:
            cited.add(identifier)
            text = f'<span data-result-id="{escape(identifier)}" data-path="{escape(path)}">{text}</span>'
        rendered.append(text)
    return "".join(rendered)


def _chart(question: dict) -> str:
    """Draw verified Journey aggregates. Displayed values stay in the cited table."""
    data = question.get("chart_data")
    if not isinstance(data, dict):
        return ""
    kind = question["chart"]
    if kind == "partition_strata":
        rows = [("Development", data.get("development")), ("Final test", data.get("sealed"))]
    elif kind == "folds":
        return _folds(data)
    elif kind == "bars":
        rows = [(bar["label"], bar["value"]) for bar in data.get("bars", ())]
    elif kind == "histogram":
        return _boxplot(data, question["text"])
    elif kind == "trend_by_bins":
        rows = [(f"Group {chr(ord('A') + index)}", group.get("mean")) for index, group in enumerate(data.get("groups", ()))]
    elif kind == "correlation":
        return _correlations(data)
    elif kind == "distribution_before_after":
        original = _distribution(data.get("bins") or [], "Before preparation", "before")
        transformed = _distribution(data.get("log_bins") or [], "After preparation", "after")
        return original + transformed
    elif kind in ("variables_board", "moment_timeline", "verdicts_table"):
        return _board(data, question["text"], unchanged=question.get("id") == "prep.unchanged")
    elif kind == "metric_bars":
        rows = [(chr(ord("A") + index), value) for index, value in enumerate(data.get("errors", ()))]
    elif kind == "criterion_example":
        rows = [(str(bar["id"]).replace("_", " "), bar["value"]) for bar in data.get("bars", ())]
    elif kind == "dev_vs_final":
        rows = [("Development", (data.get("development") or {}).get("model")),
                ("Final test", (data.get("final") or {}).get("model")),
                ("Final-test reference", (data.get("final") or {}).get("reference"))]
    elif kind == "model_dots":
        folds = data.get("folds", ())
        return _fold_chart(folds) if folds else ""
    else:
        return ""
    rows = [(label, value) for label, value in rows if type(value) in (int, float) and isfinite(value) and value >= 0]
    if not rows:
        return ""
    scale = max(value for _, value in rows) or 1
    bars = "".join(
        f'<text x="5" y="{index * 26 + 18}">{escape(label)}</text>'
        f'<rect x="155" y="{index * 26 + 4}" width="{315 * value / scale:.4f}" height="17" rx="2"/>'
        for index, (label, value) in enumerate(rows)
    )
    return (f'<svg viewBox="0 0 480 {26 * len(rows)}" role="img"><title>{escape(question["text"])}</title>'
            f'{bars}</svg>')


def _drawing(title: str, width: int, height: int, marks: str) -> str:
    return f'<svg viewBox="0 0 {width} {height}" role="img"><title>{escape(title)}</title>{marks}</svg>'


def _board(data: dict, title: str, *, unchanged: bool) -> str:
    columns = data.get("columns", ())
    rows = []
    for column in columns:
        if unchanged and (not column.get("kept") or column.get("changed")):
            continue
        name = escape(column.get("name") or column["column"])
        verdict = column.get("state")
        if not verdict:
            verdict = "changed" if column.get("changed") else "kept" if column.get("kept") else "excluded"
        rows.append((name, escape(verdict.replace("_", " "))))
    if not rows:
        return ""
    marks = "".join(
        f'<text x="8" y="{index * 23 + 17}">{name}</text>'
        f'<text x="218" y="{index * 23 + 17}">{verdict}</text>'
        for index, (name, verdict) in enumerate(rows)
    )
    return _drawing(title, 480, 23 * len(rows), marks)


def _folds(data: dict) -> str:
    count = data.get("k")
    if type(count) is not int or not 1 < count <= 20:
        return ""
    width = 360 / count
    marks = "".join(
        f'<rect class="{"validation" if row == column else "training"}" x="{16 + width * column:.2f}" '
        f'y="{38 + row * 20}" width="{width - 3:.2f}" height="16"/>'
        for row in range(count) for column in range(count)
    )
    legend = '<text x="16" y="17">Held out within Development</text><text x="225" y="17">Training</text>'
    return _drawing("Cross-validation folds", 400, 42 + count * 20, legend + marks)


def _boxplot(data: dict, title: str) -> str:
    values = [data.get(key) for key in ("min", "q25", "median", "q75", "max")]
    if not all(type(value) in (int, float) and isfinite(value) for value in values):
        return ""
    lo, q25, median, q75, hi = values

    def x(value):
        return 12 + 456 * (value - lo) / (hi - lo or 1)

    marks = (f'<line x1="{x(lo):.2f}" x2="{x(hi):.2f}" y1="30" y2="30"/>'
             f'<rect x="{x(q25):.2f}" y="18" width="{x(q75)-x(q25):.2f}" height="24"/>'
             f'<line x1="{x(median):.2f}" x2="{x(median):.2f}" y1="12" y2="48"/>')
    return _drawing(title, 480, 60, marks)


def _distribution(bins: list[dict], title: str, series: str) -> str:
    if not bins:
        return ""
    lo, hi = bins[0]["low"], bins[-1]["high"]
    maximum = max(bucket["n_rows"] for bucket in bins) or 1

    def x(value):
        return 10 + 460 * (value - lo) / (hi - lo or 1)

    marks = "".join(
        f'<rect x="{x(bucket["low"]):.2f}" y="{122 - 112 * bucket["n_rows"] / maximum:.2f}" '
        f'width="{max(0, x(bucket["high"]) - x(bucket["low"]) - 1):.2f}" height="{112 * bucket["n_rows"] / maximum:.2f}"/>'
        for bucket in bins
    )
    return f'<div data-series="{series}"><p>{escape(title)}</p>{_drawing(title, 480, 126, marks)}</div>'


def _correlations(data: dict) -> str:
    names = data.get("order") or []
    if len(names) < 2:
        return ""
    pairs = {(item["a"], item["b"]): item["value"] for item in data.get("pairs", ())}
    cells = []
    for row, left in enumerate(names):
        cells.append(f'<text x="2" y="{row * 31 + 19}">{escape(left)}</text>')
        for column, right in enumerate(names):
            value = pairs.get((left, right), pairs.get((right, left)))
            if type(value) in (float, int) and isfinite(value):
                colour = "reference-error" if value < 0 else "model-error"
                cells.append(f'<rect class="{colour}" x="{145 + column * 31}" y="{row * 31}" width="28" height="28" '
                             f'opacity="{min(1, 0.15 + abs(value) * 0.85):.3f}"><title>{escape(left)} and {escape(right)}</title></rect>')
    return _drawing("Correlation between columns", 151 + len(names) * 31, len(names) * 31, "".join(cells))


def _fold_chart(folds: list[dict]) -> str:
    def points(key):
        return [fold[key] for fold in folds if type(fold.get(key)) in (int, float) and isfinite(fold[key]) and fold[key] >= 0]

    linear, reference = points("linear"), points("reference")
    if len(linear) != len(folds) or len(reference) != len(folds):
        return ""
    scale = max([*linear, *reference]) or 1
    marks = "".join(
        f'<circle class="model-error" cx="{125 + 320 * mine / scale:.4f}" cy="{index * 20 + 11}" r="4"/>'
        f'<circle class="reference-error" cx="{125 + 320 * baseline / scale:.4f}" cy="{index * 20 + 11}" r="3"/>'
        for index, (mine, baseline) in enumerate(zip(linear, reference, strict=True))
    )
    return (f'<svg viewBox="0 0 480 {20 * len(folds)}" role="img">'
            '<title>Model and reference errors in each fold</title>'
            '<text x="5" y="13">Linear model</text><text x="5" y="32">Reference</text>'
            f'{marks}</svg>')


def _figures(card: dict, labels: dict, cited: set[str]) -> str:
    figures = []
    for question in card["questions"]:
        reading, folds = question["reading"] or {}, question["folds"] or {}
        parts = (
            ("why_chart", (question["text"],)),
            ("how_to_read", (folds.get("how"), reading.get("see"))),
            ("conclude", (reading.get("conclude"),)),
            ("attention", (folds.get("trap"), reading.get("cannot"))),
        )
        guided = []
        for key, texts in parts:
            paragraphs = "".join(f"<p>{segments(value, cited)}</p>" for value in texts if value)
            if paragraphs:
                guided.append(f'<dt>{escape(labels[key]["en"])}</dt><dd>{paragraphs}</dd>')
        cells = "".join(
            f'<tr><th scope="row">{escape(cell["name"].replace("_", " "))}</th><td>{segments([cell], cited)}</td></tr>'
            for cell in question["cites"] if cell.get("result_id") and cell.get("path")
        )
        title = escape(question["text"])
        values = f'<table aria-label="{title}"><tbody>{cells}</tbody></table>' if cells else ""
        drawing = _chart(question)
        prose = f'<dl>{"".join(guided)}</dl>'
        if drawing:
            kind = escape(question["chart"])
            figures.append(f'<figure data-chart="{kind}">{drawing}{values}<figcaption><h4>{title}</h4>{prose}</figcaption></figure>')
        else:
            figures.append(f'<section><h4>{title}</h4>{values}{prose}</section>')
    return f'<section><h3>{escape(card["name"])}</h3>{"".join(figures)}</section>'


def _verdict(claim: dict, cards: dict, template: str, cited: set[str]) -> str:
    conclusion = claim.get("conclusion") or {}
    text = conclusion.get("text") or ""
    if conclusion.get("verdict") == "adopt_model" and claim.get("metric") == "mae":
        sealed = next((cell for question in cards.get("final_test", {}).get("questions", ())
                       if question["id"] == "final.what" for cell in question["cites"]
                       if cell["path"] == "memberships.public_check"), None)
        final = next((row["final"] for row in claim.get("configurations", ())
                      if row["chosen"] and row["configuration"] == "linear"), None)
        if sealed and final:
            words = fill(template, lambda *_: Unavailable.MISSING, values={
                "sealed_rows": CitedValue(sealed["value"], sealed["path"], sealed["result_id"], "int"),
                "final_mae": CitedValue(final["value"], final["path"], final["record_id"], "f2"),
            })
            if "".join(part["text"] for part in words) == text:
                return segments(words, cited)
    # A free-form verdict can contain figures with no known source. The cited
    # chart readings already summarize the recorded results in that case.
    return "" if any(char.isdecimal() for char in text) else escape(text)


STYLE = (
    'body{font:1rem/1.5 system-ui;max-width:48rem;margin:auto;padding:2rem}'
    'dt{font-weight:bold}dd{margin:0 0 1rem}section{margin:1rem 0}'
    'figure{margin:1.5rem 0}svg{width:100%;height:auto;max-height:24rem}svg rect,.model-error{fill:#31766f}'
    '.reference-error{fill:#f2a65a;stroke:#583015}.validation{fill:#b48631}.training{fill:#9ca5a6}svg line{stroke:currentColor}svg text{font-size:.85rem}'
    'table{border-collapse:collapse}th,td{border-bottom:1px solid;padding:.25rem .75rem;text-align:left}'
)
NOT_REACHED = "Not reached yet: this chapter fills in when the Study reaches {steps}. Generate the report again then."


def progress(journey: dict) -> str:
    """Where the Study stands when the page is written: its current step of the plan, or the end of the plan."""
    steps = journey.get("steps") or {}
    names = {item.get("step"): item.get("name") for item in steps.get("list") or () if isinstance(item, dict)}
    current, total = steps.get("current"), steps.get("total")
    if isinstance(current, dict) and type(current.get("n")) is int and type(total) is int:
        return f"Written at step {current['n']} of {total}: {names.get(current.get('step')) or current.get('step')}."
    if names and all(item.get("state") == "done" for item in steps.get("list") or () if isinstance(item, dict)):
        return "Written after the last step of the plan."
    return ""


def chapters(journey: dict, copy: dict, cited: set[str]) -> list[dict]:
    """The nine chapters with the figures of the steps the Study has reached; a chapter not reached yet says so."""
    lesson = copy["lesson"]
    labels = lesson["ui"]
    narrative = copy["report"]["narrative"]["chapters"]
    cards = {card["step"]: card for card in journey["cards"]["steps"] if card["state"] != "upcoming"}
    names = {card["step"]: card.get("name") or card["step"] for card in journey["cards"]["steps"]}
    found = []
    for index, steps in enumerate(_STEPS, 1):
        chapter = f"ch{index}"
        figures = "".join(_figures(cards[step], labels, cited) for step in steps if step in cards)
        waiting = ", ".join(names.get(step, step) for step in steps)
        found.append({
            "id": chapter, "steps": steps, "title": narrative[chapter]["title"], "intro": lesson["chapters"][chapter]["intro"]["en"],
            "figures": figures, "reached": bool(figures),
            "html": (f'<section id="{chapter}"><h2>{escape(narrative[chapter]["title"])}</h2>'
                     f'<p>{escape(lesson["chapters"][chapter]["intro"]["en"])}</p>'
                     + (figures or f'<p data-not-reached="{chapter}"><em>{escape(NOT_REACHED.format(steps=waiting))}</em></p>')
                     + "</section>"),
        })
    return found


def closing(journey: dict, copy: dict, cited: set[str]) -> str:
    """The exploratory warning and the recorded verdict, when the Study has them."""
    cards = {card["step"]: card for card in journey["cards"]["steps"] if card["state"] != "upcoming"}
    claim = journey.get("claims") or {}
    conclusion = claim.get("conclusion") or {}
    revision = journey.get("criterion_revision") or {}
    warning = ""
    if conclusion.get("status") == "exploratory" or revision.get("status") == "exploratory":
        warning = "<p><strong>Conclusion: exploratory</strong></p>"
        if note := revision.get("note"):
            warning += f"<p>{escape(note)}</p>"
    verdict = _verdict(claim, cards, copy["conclusion_verdict"], cited)
    return warning + (f"<p>{verdict}</p>" if verdict else "")


def render(journey: dict, copy: dict, audit: dict | None = None) -> tuple[bytes, set[str]]:
    """Use the English lesson narrative and the evidence available at the captured Write sequence; with the audit read taken at
    that sequence, the Decisions chapter follows the conclusion."""
    title = escape(copy["lesson"]["ui"]["h1"]["en"])
    cited = set()
    content = "".join(chapter["html"] for chapter in chapters(journey, copy, cited))
    where = progress(journey)
    lead = f'<p data-progress="">{escape(where)}</p>' if where else ""
    decided = decisions_chapter.html(decisions_chapter.rows(audit, journey)) if audit is not None else ""
    document = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{title}</title><style>{STYLE}</style>'
        f'<main><h1>{title}</h1>{lead}{content}{closing(journey, copy, cited)}{decided}</main></html>'
    )
    return document.encode("utf-8"), cited
