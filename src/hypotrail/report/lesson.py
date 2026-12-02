"""Render a self-contained lesson from the Journey's recorded, cited readings."""

from html import escape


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
        figures.append(f'<section><h4>{title}</h4>{values}<dl>{"".join(guided)}</dl></section>')
    return f'<section><h3>{escape(card["name"])}</h3>{"".join(figures)}</section>'


def render(journey: dict, copy: dict) -> tuple[bytes, set[str]]:
    """Use the English lesson narrative and the evidence available at the captured Write sequence."""
    lesson = copy["lesson"]
    labels = lesson["ui"]
    narrative = copy["report"]["narrative"]["chapters"]
    cards = {card["step"]: card for card in journey["cards"]["steps"] if card["state"] != "upcoming"}
    cited = set()
    chapters = []
    for index, steps in enumerate(_STEPS, 1):
        chapter = f"ch{index}"
        intro = escape(lesson["chapters"][chapter]["intro"]["en"])
        heading = escape(narrative[chapter]["title"])
        figures = "".join(_figures(cards[step], labels, cited) for step in steps if step in cards)
        chapters.append(f'<section id="{chapter}"><h2>{heading}</h2><p>{intro}</p>{figures}</section>')
    title = escape(labels["h1"]["en"])
    conclusion = (journey.get("claims") or {}).get("conclusion") or {}
    text = escape(conclusion.get("text") or "")
    content = "".join(chapters)
    document = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{title}</title><style>body{{font:1rem/1.5 system-ui;max-width:48rem;margin:auto;padding:2rem}}'
        'dt{font-weight:bold}dd{margin:0 0 1rem}section{margin:1rem 0}'
        'table{border-collapse:collapse}th,td{border-bottom:1px solid;padding:.25rem .75rem;text-align:left}</style>'
        f'<main><h1>{title}</h1>{content}<p>{text}</p></main></html>'
    )
    return document.encode("utf-8"), cited
