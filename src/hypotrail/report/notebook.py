"""The Study notebook and its workbench, as Marimo files, at any step of the Journey (chadlis/hypotrail#590).

The old tool generated three Marimo files: the Study notebook, regenerated at each render, an editable copy, and a
workbench created once (old ADR 0001). This port keeps what a learner uses from them, from the same reads as the
lesson page:

- the **notebook** carries the lesson's chapters, with the figures of the steps the Study has reached and a line for each
  chapter not reached yet, the plan with the current step, the column dictionary and the counted sample once recorded,
  and every cited value as data a cell can use;
- the **workbench** replays the out-of-fold Development predictions the Study recorded (the What if? data): a model, the
  rows with the largest errors, and a shift of every prediction, computed in the notebook and recorded nowhere.

The values are frozen in the file at the Write sequence it was written from, so the file needs Marimo and nothing of
Hypotrail to run. The editable copy becomes the person's own file: `report` keeps a file the person edited beside the
new one before it writes (`command.publish_delivery`).
"""

from hypotrail.report import lesson
from hypotrail.report.marimo import Cell, literal, markdown, source

SETUP = Cell("import json\n\nimport marimo as mo", (), ("json", "mo"))
NOTES = markdown("## Your notes\n\nWrite your observations here. Hypotrail does not read this notebook.")


def _header(kind: str, sequence: int) -> str:
    return (
        f"The Hypotrail {kind}, written from the Study at Write sequence {sequence}.\n"
        "Open it with Marimo: marimo edit THIS_FILE (or uvx marimo edit THIS_FILE).\n"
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


def render_notebook(journey: dict, copy: dict, data: dict | None) -> tuple[bytes, set[str]]:
    """The Study notebook at the read's Write sequence, and the record ids it cites."""
    cited = set()
    chapters = lesson.chapters(journey, copy, cited)
    title = copy["report"].get("surfaces", {}).get("notebook") or "Generated notebook"
    where = lesson.progress(journey)
    frozen = {"write_sequence": journey["write_sequence"], "values": _values(journey), "data": _data(data),
              "progress": where}
    cells = [
        SETUP,
        markdown(f"# {title}\n\n{where}\n\nThe values below are frozen at Write sequence {journey['write_sequence']} "
                 "of the Study: the lesson page written from the same read shows the same numbers. Nothing you change "
                 "here is recorded in the Study, and nothing here is a decision."),
        Cell(f"STUDY = {literal(frozen)}", ("json",), ("STUDY",), hide_code=True),
        markdown("## The plan\n\n" + _plan(journey)),
        Cell(
            'mo.vstack([\n'
            '    mo.md("## The data\\n\\nThe columns the Workload declares."),\n'
            '    mo.ui.table(STUDY["data"]["columns"], selection=None),\n'
            '    mo.md("The data card\'s sample of development rows: the same rows as the panel and the report, '
            'a look at the target that the Study counted.")\n'
            '    if STUDY["data"]["sample"] else mo.md("The data card\'s sample is not recorded yet."),\n'
            '    mo.ui.table(STUDY["data"]["sample"], selection=None) if STUDY["data"]["sample"] else mo.md(""),\n'
            '])',
            ("STUDY", "mo"), hide_code=True,
        ),
        Cell(f"_style = {lesson.STYLE!r}\nmo.Html(f'<style>{{_style}}</style>')", ("mo",), hide_code=True),
    ]
    for chapter in chapters:
        cells.append(Cell(f"mo.Html({chapter['html']!r})", ("mo",), hide_code=True))
    if closing := lesson.closing(journey, copy, cited):
        cells.append(Cell(f"mo.Html({closing!r})", ("mo",), hide_code=True))
    cells += [
        markdown("## The cited values\n\nEach value the chapters cite, with the record it comes from. "
                 "`VALUES` holds them for your own cells."),
        Cell('VALUES = STUDY["values"]\nmo.ui.table(VALUES, selection=None)', ("STUDY", "mo"), ("VALUES",)),
        NOTES,
    ]
    return source(cells, header=_header("Study notebook", journey["write_sequence"])), cited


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
    cells.append(NOTES)
    return source(cells, header=_header("workbench", journey["write_sequence"])), set()
