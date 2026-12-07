"""The Study notebook and its workbench, as Marimo files, at any step of the Journey (chadlis/hypotrail#590).

The old tool generated three Marimo files: the Study notebook, regenerated at each render, an editable copy, and a
workbench created once (old ADR 0001). This port keeps what a learner uses from them, from the same reads as the
lesson page:

- the **notebook** follows the lesson's chapters: for each step the Study has reached, its explanation and, for each of
  its questions, the guided reading, the recorded rows as a pandas DataFrame and an Altair chart (`frames`); a line for
  each chapter not reached yet; the plan with the current step, the column dictionary and the counted sample once
  recorded, and every cited value as a DataFrame a cell can use. The chat writes it again after each step, and
  `marimo edit --watch` shows the new file in the open notebook, so it fills in as the Journey goes (owner, 2026-12-06);
- the **workbench** replays the out-of-fold Development predictions the Study recorded (the What if? data): a model, the
  rows with the largest errors, and a shift of every prediction, computed in the notebook and recorded nowhere.

The values are frozen in the file at the Write sequence it was written from, so the file needs Marimo, pandas and Altair
(declared as inline script metadata) and nothing of Hypotrail to run. The editable copy becomes the person's own file: `report` keeps a file the person edited beside the
new one before it writes (`command.publish_delivery`).
"""

from hypotrail.report import decisions_chapter, frames, lesson
from hypotrail.report.marimo import Cell, literal, markdown, source

SETUP = Cell("import json\n\nimport marimo as mo", (), ("json", "mo"))
# The notebook reads its frozen data with pandas and draws it with Altair, the libraries a data scientist uses with Marimo.
NOTEBOOK_SETUP = Cell("import json\n\nimport altair as alt\nimport marimo as mo\nimport pandas as pd", (), ("alt", "json", "mo", "pd"))
# The notebook the chat writes again after each step: a note typed in it would be moved aside at the next step.
FOLLOWED_NOTES = markdown("## Your notes\n\nThe chat writes this file again after each step, so keep your notes and "
                          "your own cells in a copy of it (File, then Save as): a copy is never written again. If you "
                          "edit this file, the next write keeps your version beside it, as NAME.user-edits-N.py.")
# The inline script metadata (PEP 723) that `uvx marimo edit --sandbox` reads to install what the notebook imports.
DEPENDENCIES = ("altair", "marimo", "pandas")

_DRAW = '''def draw(frame, chart):
    """An Altair chart of a step's rows, as the chart encoding of the question gives it."""
    if chart is None or frame.empty:
        return mo.md("")
    # Keep the order the Journey recorded the rows in, on both axes.
    encoding = {key: getattr(alt, key.capitalize())(**chart[key]) for key in ("color", "column") if key in chart}
    encoding["x"], encoding["y"] = alt.X(**chart["x"], sort=None), alt.Y(**chart["y"], sort=None)
    drawn = getattr(alt.Chart(frame), "mark_" + chart["mark"])().encode(**encoding)
    if "column" in chart:
        drawn = drawn.resolve_scale(x="independent")
    return drawn.properties(width="container")'''

_QUESTION = '''_question = STUDY["steps"][{step!r}]["questions"][{index}]
_frame = pd.DataFrame(_question["rows"])
mo.vstack([mo.md(_question["explain"]), _frame if len(_frame) else mo.md(""), draw(_frame, _question["chart"])])'''


def _header(kind: str, sequence: int, *, dependencies=()) -> str:
    script = ""
    if dependencies:
        script = "/// script\ndependencies = [" + ", ".join(f'"{name}"' for name in dependencies) + "]\n///\n"
    return script + (
        f"The Hypotrail {kind}, written from the Study at Write sequence {sequence}.\n"
        "Open it with Marimo: marimo edit --watch THIS_FILE (or uvx marimo edit --sandbox --watch THIS_FILE). With --watch,\n"
        "the open notebook follows the file when the chat writes it again after a step.\n"
        "Writing it again replaces it; a copy you edited is kept beside it first, as NAME.user-edits-N.py."
    )


def _plan(journey: dict) -> str:
    steps = (journey.get("steps") or {}).get("list") or ()
    marks = {"done": "done", "current": "current step", "upcoming": "not reached yet"}
    lines = [f"{index}. {item.get('name') or item.get('step')} ({marks.get(item.get('state'), item.get('state'))})"
             for index, item in enumerate(steps, 1) if isinstance(item, dict)]
    return "\n".join(lines)


def _values(journey: dict) -> list[dict]:
    """Every cited value of the reached cards, with its step, its question and the record it comes from."""
    found = []
    for card in journey["cards"]["steps"]:
        if card["state"] == "upcoming":
            continue
        for question in card["questions"]:
            for cell in question.get("cites") or ():
                if cell.get("result_id") and cell.get("path"):
                    found.append({"step": card["step"], "question": question["text"], "name": cell["name"],
                                  "value": cell.get("value"), "text": cell.get("text"),
                                  "record": cell["result_id"], "path": cell["path"]})
    return found


def _data(data: dict | None) -> dict:
    data = data or {}
    columns = [{key: column.get(key) for key in ("name", "role", "type", "unit", "description", "n_missing")}
               for column in data.get("columns") or () if isinstance(column, dict)]
    sample = data.get("sample") if isinstance(data.get("sample"), dict) else {}
    rows = [{"row": item.get("row_key"), **(item.get("values") or {})}
            for item in sample.get("items") or () if isinstance(item, dict)]
    return {"columns": columns, "sample": rows}


def _plain(value) -> str:
    if isinstance(value, str):
        return value
    return "".join(part.get("text") or "" for part in value or () if isinstance(part, dict))


def _explain(question: dict, labels: dict) -> str:
    """The question and its guided reading, the words the lesson page shows beside the same figure."""
    reading, folds = question.get("reading") or {}, question.get("folds") or {}
    parts = (("how_to_read", (folds.get("how"), reading.get("see"))), ("conclude", (reading.get("conclude"),)),
             ("attention", (folds.get("trap"), reading.get("cannot"))))
    lines = [f"### {_plain(question.get('text'))}"]
    for key, texts in parts:
        words = " ".join(_plain(text) for text in texts if text)
        if words:
            lines.append(f"**{labels[key]['en']}** {words}")
    return "\n\n".join(lines)


def _steps(journey: dict, copy: dict) -> dict:
    labels = copy["lesson"]["ui"]
    found = {}
    for card in journey["cards"]["steps"]:
        if card["state"] == "upcoming":
            continue
        questions = []
        for question in card.get("questions") or ():
            rows, chart = frames.frame(question)
            questions.append({"id": question.get("id"), "explain": _explain(question, labels), "rows": rows, "chart": chart})
        picture = card.get("picture") or {}
        lines = [f"## Step {card.get('n')}: {card.get('name') or card['step']}"]
        lines += [_plain(text) for text in (picture.get("caption"), card.get("prepares")) if text]
        if card.get("limit"):
            lines.append(f"*{_plain(card['limit'])}*")
        found[card["step"]] = {"intro": "\n\n".join(lines), "questions": questions}
    return found


def _decisions() -> list[Cell]:
    """The Decisions chapter: every Decision as a DataFrame, then the engine defaults waiting for review."""
    chapter = decisions_chapter
    return [
        markdown(f"## {chapter.TITLE}\n\n{chapter.INTRO}"),
        Cell('DECISIONS = pd.DataFrame(STUDY["decisions"]["rows"])\n'
             f'DECISIONS if len(DECISIONS) else mo.md({chapter.NONE_RECORDED!r})', ("STUDY", "mo", "pd"), ("DECISIONS",)),
        markdown(f"### {chapter.QUEUE_TITLE}\n\n{chapter.QUEUE_INTRO}"),
        Cell('REVIEW_QUEUE = pd.DataFrame(STUDY["decisions"]["waiting"])\n'
             f'REVIEW_QUEUE if len(REVIEW_QUEUE) else mo.md({chapter.NONE_WAITING!r})', ("STUDY", "mo", "pd"), ("REVIEW_QUEUE",)),
    ]


def render_notebook(journey: dict, copy: dict, data: dict | None, audit: dict | None = None) -> tuple[bytes, set[str]]:
    """The Study notebook at the read's Write sequence, and the record ids it cites.

    Each step the Study has reached gets its explanation and, for each of its questions, the recorded rows as a pandas
    DataFrame and an Altair chart; a chapter not reached yet says so. Written again after each step, it fills in as
    the Journey goes. With the audit read taken at the same Write sequence, the Decisions chapter follows the conclusion."""
    cited = set()
    chapters = lesson.chapters(journey, copy, cited)
    steps = _steps(journey, copy)
    title = copy["report"].get("surfaces", {}).get("notebook") or "Generated notebook"
    where = lesson.progress(journey)
    frozen = {"write_sequence": journey["write_sequence"], "values": _values(journey), "data": _data(data),
              "progress": where, "steps": steps,
              **({"decisions": decisions_chapter.rows(audit, journey)} if audit is not None else {})}
    cells = [
        NOTEBOOK_SETUP,
        markdown(f"# {title}\n\n{where}\n\nThe values below are frozen at Write sequence {journey['write_sequence']} "
                 "of the Study: the lesson page written from the same read shows the same numbers. The chat writes this "
                 "file again after each step; opened with `marimo edit --watch`, the notebook follows it. Nothing you "
                 "change here is recorded in the Study, and nothing here is a decision."),
        Cell(f"STUDY = {literal(frozen)}", ("json",), ("STUDY",), hide_code=True),
        Cell(_DRAW, ("alt", "mo"), ("draw",), hide_code=True),
        markdown("## The plan\n\n" + _plan(journey)),
        markdown("## The data\n\nThe columns the Workload declares, then the data card's sample of development rows: "
                 "the same rows as the panel and the report, a look at the target that the Study counted."),
        Cell(
            'columns = pd.DataFrame(STUDY["data"]["columns"])\n'
            'sample = pd.DataFrame(STUDY["data"]["sample"])\n'
            'mo.vstack([columns, sample.head(8) if len(sample) else mo.md("The data card\'s sample is not recorded yet.")])',
            ("STUDY", "mo", "pd"), ("columns", "sample"),
        ),
    ]
    for chapter in chapters:
        lead = f"# {chapter['title']}\n\n{chapter['intro']}"
        if not chapter["reached"]:
            waiting = ", ".join(next((card.get("name") for card in journey["cards"]["steps"] if card["step"] == step), step)
                                for step in chapter["steps"])
            cells.append(markdown(f"{lead}\n\n*{lesson.NOT_REACHED.format(steps=waiting)}*"))
            continue
        cells.append(markdown(lead))
        for step in chapter["steps"]:
            if step not in steps:
                continue
            cells.append(markdown(steps[step]["intro"]))
            cells += [Cell(_QUESTION.format(step=step, index=index), ("STUDY", "draw", "mo", "pd"))
                      for index in range(len(steps[step]["questions"]))]
    if closing := lesson.closing(journey, copy, cited):
        cells.append(Cell(f"mo.Html({closing!r})", ("mo",), hide_code=True))
    if audit is not None:
        cells += _decisions()
    cells += [
        markdown("## The cited values\n\nEach value the steps cite, with the record it comes from. "
                 "`VALUES` holds them as a DataFrame for your own cells."),
        Cell('VALUES = pd.DataFrame(STUDY["values"])\nVALUES', ("STUDY", "pd"), ("VALUES",)),
        FOLLOWED_NOTES,
    ]
    header = _header("Study notebook", journey["write_sequence"], dependencies=DEPENDENCIES)
    return source(cells, header=header), cited


_WORKBENCH_INTRO = (
    "# {title}\n\n{where}\n\n"
    "Look at the out-of-fold Development predictions the Study recorded: pick a model, the rows with the largest "
    "errors, and a shift of every prediction. **{limit}** Choices are made in the chat, at the Study's pauses."
)

_EXPERIMENT = '''_observed = PREDICTIONS["observed"]
_predicted = next(model["predicted"] for model in PREDICTIONS["models"] if model["configuration"] == model_choice.value)
_errors = [y - (p + shift.value) for y, p in zip(_observed, _predicted)]
_n = len(_errors)
_mae = sum(abs(e) for e in _errors) / _n
_rmse = (sum(e * e for e in _errors) / _n) ** 0.5
_bias = sum(_errors) / _n
_unit = PREDICTIONS["unit"]
_worst = sorted(range(_n), key=lambda i: -abs(_errors[i]))[: rows.value]
mo.vstack([
    mo.md(
        f"**{model_choice.value}**, predictions shifted by {shift.value:g} {_unit}, on {_n} development rows: "
        f"MAE {_mae:.3f} {_unit}, RMSE {_rmse:.3f} {_unit}, mean residual (observed minus predicted) {round(_bias, 3) + 0.0:.3f} {_unit}. "
        "Computed here, recorded nowhere."
    ),
    mo.ui.table(
        [{"row": i + 1, "observed": _observed[i], "predicted": round(_predicted[i] + shift.value, 4), "error": round(_errors[i], 4)}
         for i in _worst],
        selection=None,
    ),
])'''

_BY_MODEL = '''_observed = PREDICTIONS["observed"]
_rows = []
for _model in PREDICTIONS["models"]:
    _errors = [y - p for y, p in zip(_observed, _model["predicted"])]
    _rows.append({
        "model": _model["configuration"],
        "MAE": round(sum(abs(e) for e in _errors) / len(_errors), 4),
        "RMSE": round((sum(e * e for e in _errors) / len(_errors)) ** 0.5, 4),
        "mean residual": round(sum(_errors) / len(_errors), 4) + 0.0,
    })
mo.vstack([mo.md("Every recorded model, without a shift, as computed here."), mo.ui.table(_rows, selection=None)])'''


def render_workbench(journey: dict, whatif: dict | None, copy: dict) -> tuple[bytes, set[str]]:
    """The workbench at the read's Write sequence. It cites no record: what it computes is the person's experiment."""
    surfaces = copy["report"].get("surfaces", {})
    title = surfaces.get("workbench") or "Workbench"
    limit = copy["report"].get("not_yet_defensible_extra", {}).get("workbench_not_tracked") or (
        "Experiments in the workbench change nothing and prove nothing.")
    where = lesson.progress(journey)
    usable = bool(whatif and whatif.get("observed") and any(model.get("predicted") for model in whatif.get("models") or ()))
    frozen = {
        "write_sequence": journey["write_sequence"],
        "unit": (whatif or {}).get("unit") or "",
        "observed": (whatif or {}).get("observed") or [],
        "models": [{"configuration": model["configuration"], "predicted": model["predicted"]}
                   for model in (whatif or {}).get("models") or () if model.get("predicted")],
    }
    cells = [
        SETUP,
        markdown(_WORKBENCH_INTRO.format(title=title, where=where, limit=limit)),
        Cell(f"PREDICTIONS = {literal(frozen)}", ("json",), ("PREDICTIONS",), hide_code=True),
    ]
    if usable:
        names = [model["configuration"] for model in frozen["models"]]
        first = next((name for name in names if name != "mean_baseline"), names[0])
        reach = round(max(abs(value) for value in frozen["observed"]) / 10, 2) or 1
        cells += [
            Cell(
                f"model_choice = mo.ui.dropdown(options={names!r}, value={first!r}, label='Model')\n"
                "rows = mo.ui.slider(start=1, stop=50, step=1, value=10, label='Rows with the largest errors')\n"
                f"shift = mo.ui.slider(start={-reach:g}, stop={reach:g}, step={reach / 50:g}, value=0, "
                "label='Shift every prediction by (experiment, not adopted)')\n"
                "mo.vstack([model_choice, rows, shift])",
                ("mo",), ("model_choice", "rows", "shift"),
            ),
            Cell(_EXPERIMENT, ("PREDICTIONS", "mo", "model_choice", "rows", "shift")),
            Cell(_BY_MODEL, ("PREDICTIONS", "mo")),
        ]
    else:
        cells.append(markdown("No predictions are recorded yet: the Models step records them. "
                              "Generate the workbench again after it."))
    cells.append(FOLLOWED_NOTES)
    return source(cells, header=_header("workbench", journey["write_sequence"])), set()
