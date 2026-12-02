"""Render a self-contained lesson from the Journey's recorded, cited readings."""

from html import escape


def segments(value, cited: set[str]) -> str:
    if isinstance(value, str):
        return escape(value)
    rendered = []
    for part in value or ():
        text = escape(part["text"])
        identifier, path = part.get("record_id"), part.get("path")
        if identifier and path:
            cited.add(identifier)
            text = f'<span data-result-id="{escape(identifier)}" data-path="{escape(path)}">{text}</span>'
        rendered.append(text)
    return "".join(rendered)


def render(journey: dict, copy: dict) -> tuple[bytes, set[str]]:
    """Use the English lesson titles and the readings supplied by the registered charts."""
    labels = copy["lesson"]["ui"]
    cited = set()
    chapters = []
    for card in journey["cards"]["steps"]:
        if card["state"] == "upcoming":
            continue
        figures = []
        for question in card["questions"]:
            reading, folds = question["reading"] or {}, question["folds"] or {}
            parts = (
                ("why_chart", question["text"]),
                ("how_to_read", folds.get("how") or reading.get("see")),
                ("conclude", reading.get("conclude")),
                ("attention", folds.get("trap") or reading.get("cannot")),
            )
            guided = "".join(
                f'<dt>{escape(labels[key]["en"])}</dt><dd>{segments(value, cited)}</dd>' for key, value in parts
            )
            figures.append(f'<section><h3>{escape(question["text"])}</h3><dl>{guided}</dl></section>')
        chapters.append(f'<section><h2>{escape(card["name"])}</h2>{"".join(figures)}</section>')
    title = escape(labels["h1"]["en"])
    conclusion = (journey.get("claims") or {}).get("conclusion") or {}
    text = escape(conclusion.get("text") or "")
    content = "".join(chapters)
    document = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{title}</title><style>body{{font:1rem/1.5 system-ui;max-width:48rem;margin:auto;padding:2rem}}'
        'dt{font-weight:bold}dd{margin:0 0 1rem}section{margin:1rem 0}</style>'
        f'<main><h1>{title}</h1>{content}<p>{text}</p></main></html>'
    )
    return document.encode("utf-8"), cited
