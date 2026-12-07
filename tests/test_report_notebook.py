"""The Study notebook and the workbench, Marimo files written at any step of the Journey, and the chat tool that writes them (#590)."""

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from _parity_late_walk import answer, late_walk_study, read_pause
from _study_helpers import run_json
from test_final_test_gate import (  # noqa: F401 (opened_walk is a fixture)
    FINAL_TARGETS, _development_study, assess, command, compare, develop, fit, open_final_test, opened_walk, sequence,
)
from test_run_tool_end_to_end import the_tool

from hypotrail.core import canonical
from hypotrail.ml.tabular.journey import lesson_catalog
from hypotrail.report import lesson, marimo, notebook

KEPT = Path(__file__).resolve().parent.parent / "clients" / "vscode" / "test" / "cli" / "parity-mpg"

# A stand-in for Marimo with what the generated cells call: it runs the cells in file order, each with the names it
# reads, and keeps what each cell defines, so a cell that reads a name no earlier cell defines fails the test.
FAKE_MARIMO = '''
class _Value:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs, self.value = args, kwargs, kwargs.get("value")

class _UI:
    table = slider = dropdown = _Value

ui = _UI()
md = Html = lambda *args, **kwargs: _Value(*args, **kwargs)
vstack = lambda items, **kwargs: _Value(list(items))
OUTPUTS = []

class App:
    def __init__(self, **kwargs):
        self.cells = []

    def cell(self, function=None, **config):
        if function is None:
            return lambda inner: self.cell(inner, **config)
        self.cells.append(function)
        return function

    def run(self):
        import inspect
        defined = {}
        for function in self.cells:
            names = list(inspect.signature(function).parameters)
            returned = function(*(defined[name] for name in names))
            if returned is not None:
                defined.update(zip(_defines(function), returned))
        OUTPUTS.append(sorted(defined))
        return OUTPUTS, defined

def _defines(function):
    import ast, inspect, textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    ret = [node for node in ast.walk(tree) if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple)]
    return [element.id for element in ret[-1].value.elts] if ret else []
'''


# A stand-in for Altair: each call returns the chart, and the encodings a cell gives must name columns of its DataFrame as
# Vega-Lite reads a field: an unescaped "." steps into a nested field, and Altair's shorthand takes the type after the first
# ":". At exit it prints each chart's fields and its DataFrame's columns.
FAKE_ALTAIR = '''
import atexit, json

CHARTS, DRAWN = [], []
atexit.register(lambda: print(json.dumps(DRAWN)))

def _path(field):
    parts, part, escaped = [], "", False
    for char in field:
        if escaped:
            part, escaped = part + char, False
        elif char == "\\\\":
            escaped = True
        elif char == ".":
            parts, part = parts + [part], ""
        else:
            part += char
    return parts + [part]

class X:
    def __init__(self, shorthand=None, field=None, type=None, **kwargs):
        if shorthand is not None:
            field, _, type = shorthand.partition(":")
            assert type in ("Q", "N", "O", "T", "G"), (shorthand, "is read as the field", field, "of type", type)
        assert field and type, (field, type)
        path = _path(field)
        assert len(path) == 1, (field, "is read as the nested path", path)
        self.field = path[0]

Y = Color = Column = X

class Chart:
    def __init__(self, frame):
        self.frame = frame
        CHARTS.append(self)

    def __getattr__(self, name):
        if not name.startswith("mark_"):
            raise AttributeError(name)
        return lambda **kwargs: self

    def encode(self, **channels):
        fields = [(channel if isinstance(channel, X) else X(channel)).field for channel in channels.values()]
        DRAWN.append([fields, [str(column) for column in self.frame.columns]])
        for field in fields:
            assert field in self.frame.columns, (field, list(self.frame.columns))
        return self

    def resolve_scale(self, **kwargs):
        return self

    def properties(self, **kwargs):
        return self
'''


def run_with_fake_marimo(path: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    stub = tmp_path / "fake-marimo"
    for name, text in (("marimo", FAKE_MARIMO), ("altair", FAKE_ALTAIR)):
        (stub / name).mkdir(parents=True, exist_ok=True)
        (stub / name / "__init__.py").write_text(text, encoding="utf-8")
    environment = {**os.environ, "PYTHONPATH": str(stub)}
    return subprocess.run([sys.executable, str(path)], capture_output=True, text=True, env=environment, timeout=60)


def kept(state: str) -> dict:
    return json.loads((KEPT / f"{state}.journey.out").read_text(encoding="utf-8"))


def test_the_marimo_writer_refuses_a_name_no_cell_defines_and_a_name_defined_twice():
    with pytest.raises(ValueError, match="no cell defines"):
        marimo.source([marimo.Cell("x + 1", ("x",))], header="h")
    with pytest.raises(ValueError, match="again"):
        marimo.source([marimo.Cell("x = 1", (), ("x",)), marimo.Cell("x = 2", (), ("x",))], header="h")
    awkward = ['a "quoted" \\ text', 'ends with "', "nul \x00 here", "line\u2028separator", 'three """ quotes', "plain\nlines"]
    written = marimo.source([marimo.Cell("import json\nimport marimo as mo", (), ("json", "mo")),
                             *(marimo.markdown(value) for value in awkward),
                             marimo.Cell(f"DATA = {marimo.literal(awkward)}", ("json",), ("DATA",))], header="one\ntwo")
    text = written.decode()
    assert text.startswith("# one\n# two\n") and "@app.cell(hide_code=True)" in text
    tree = ast.parse(text)
    strings = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    for value in awkward[:-1]:
        assert value in strings, value
    assert json.loads(next(value for value in strings if value.startswith("["))) == awkward


@pytest.mark.parametrize("state", ["01-discover_data", "08-preprocessing-pause", "12-model_variant-pause", "18-done"])
def test_the_notebook_carries_the_reached_chapters_the_plan_and_runs_at_every_step(state, tmp_path):
    journey = kept(state)
    data = {"columns": [{"name": "mpg", "role": "target", "type": "numeric", "unit": None, "description": "Miles per gallon.", "n_missing": 0}],
            "sample": {"items": [{"row_key": "dev-1", "values": {"mpg": 18}}]}}
    written, cited = notebook.render_notebook(journey, lesson_catalog(), data)
    text = written.decode("utf-8")
    ast.parse(text)
    assert f"Write sequence {journey['write_sequence']}" in text
    assert "## The plan" in text and "current step" in text or state == "18-done"
    reached = [card for card in journey["cards"]["steps"] if card["state"] != "upcoming"]
    page, page_cited = lesson.render(journey, lesson_catalog())
    assert cited == page_cited  # the notebook cites what the lesson page cites
    assert ("Not reached yet" in text) == (b"Not reached yet" in page)
    assert reached
    path = tmp_path / "notebook.py"
    path.write_bytes(written)
    done = run_with_fake_marimo(path, tmp_path)
    assert done.returncode == 0, done.stderr
    # Each reached step is explained, and each of its questions with recorded data is read with pandas and drawn.
    assert text.startswith('# /// script\n# dependencies = ["altair", "marimo", "pandas"]\n# ///\n')
    for card in reached:
        assert f"## Step {card['n']}: {card['name']}" in text
    drawn = sum(1 for card in reached for question in card["questions"] if notebook.frames.frame(question)[1])
    assert text.count("draw(_frame, _question") == sum(len(card["questions"]) for card in reached)
    assert (drawn > 0) == (state != "01-discover_data")
    # A verdicts table names its column under "column", a board under "name": each row keeps the column it is about.
    for card in reached:
        for question in card["questions"]:
            if question["chart"] in ("variables_board", "moment_timeline", "verdicts_table"):
                rows, _ = notebook.frames.frame(question)
                assert rows and all(row["column"] for row in rows), question["id"]


def test_the_lesson_page_says_where_the_study_stands_and_which_chapters_wait():
    early, _ = lesson.render(kept("04-split-pause"), lesson_catalog())
    assert b'data-progress=""' in early and b"Written at step 4 of 14: Split." in early
    assert b'data-not-reached="ch9"' in early and b'data-not-reached="ch1"' not in early
    done, _ = lesson.render(kept("18-done"), lesson_catalog())
    assert b"Written after the last step of the plan." in done and b"data-not-reached" not in done


def test_the_workbench_replays_the_predictions_and_waits_for_them_before_the_models(tmp_path):
    journey = kept("12-model_variant-pause")
    whatif = {"unit": "mpg", "observed": [10.0, 20.0, 30.0, 40.0],
              "models": [{"configuration": "mean_baseline", "predicted": [25.0] * 4},
                         {"configuration": "linear", "predicted": [11.0, 19.0, 33.0, 38.0]}]}
    written, cited = notebook.render_workbench(journey, whatif, lesson_catalog())
    text = written.decode("utf-8")
    assert cited == set() and "value='linear'" in text and "change nothing and prove nothing" in text
    path = tmp_path / "workbench.py"
    path.write_bytes(written)
    assert run_with_fake_marimo(path, tmp_path).returncode == 0

    before, _ = notebook.render_workbench(kept("04-split-pause"), None, lesson_catalog())
    assert b"No predictions are recorded yet" in before and b"mo.ui.slider" not in before
    path.write_bytes(before)
    assert run_with_fake_marimo(path, tmp_path).returncode == 0


def test_the_cli_writes_both_marimo_files_at_step_one_keeps_an_edited_copy_and_records_receipts(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="step-one-done")[0] == 0
    out = tmp_path / "deliverables"
    out.mkdir()

    code, refused, _ = run_json("report", "--study", study, "--notebook", "--out", out / "notebook.html", "--read-sequence", str(sequence(study)))
    assert code != 0 and refused["error"]["code"] == "REPORT_OUTPUT_INVALID" and refused["error"]["details"]["reason"] == "not_python"

    first = command("report", "--study", study, "--notebook", "--out", out / "notebook.py", "--read-sequence", str(sequence(study)))
    assert first["report"]["kept_edits"] is None and first["report"]["exposure"]["recorded"] is False
    ast.parse((out / "notebook.py").read_text())
    workbench = command("report", "--study", study, "--workbench", "--out", out / "workbench.py", "--read-sequence", str(sequence(study)))
    assert b"No predictions are recorded yet" in (out / "workbench.py").read_bytes() and workbench["report"]["kept_edits"] is None

    receipts = {item["name"]: item for item in command("journey", "--study", study, "--part", "path")["deliverables"]}
    assert set(receipts) == {"notebook", "workbench"}
    assert receipts["workbench"]["status"] == "current" and receipts["notebook"]["status"] == "stale"
    # A Marimo file is written at any step: one out of date is no item of "To handle".
    assert all(item["kind"] != "deliverables" for item in command("journey", "--study", study, "--part", "all")["todo"])
    assert receipts["notebook"]["files"] == [{"name": "notebook.py", "sha256": canonical.sha256_hex((out / "notebook.py").read_bytes())}]

    # Unchanged, the file is replaced; edited, it is kept beside the new one first, and an earlier copy is never replaced.
    command("report", "--study", study, "--notebook", "--out", out / "notebook.py", "--read-sequence", str(sequence(study)))
    assert not list(out.glob("*.user-edits-*"))
    for number in (1, 2):
        edited = (out / "notebook.py").read_bytes() + f"\n# my note {number}\n".encode()
        (out / "notebook.py").write_bytes(edited)
        again = command("report", "--study", study, "--notebook", "--out", out / "notebook.py", "--read-sequence", str(sequence(study)))
        kept_copy = out / f"notebook.user-edits-{number}.py"
        assert again["report"]["kept_edits"] == str(kept_copy) and kept_copy.read_bytes() == edited
        assert b"# my note" not in (out / "notebook.py").read_bytes()

    link = out / "link.py"
    link.symlink_to(out / "notebook.py")
    code, refused, _ = run_json("report", "--study", study, "--notebook", "--out", link, "--read-sequence", str(sequence(study)))
    assert code != 0 and refused["error"]["details"]["reason"] == "is_link"


def test_the_chat_tool_writes_the_notebook_beside_the_study_and_refuses_an_unknown_deliverable(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    refused = the_tool(tmp_path, {"study": str(study), "deliverable": "slides", "read_sequence": sequence(study)}, tool="hypotrail_deliver")
    assert "ARGUMENTS_NOT_VALID" in refused["text"] and refused["calls"] == []

    given = {"study": str(study), "deliverable": "notebook", "read_sequence": sequence(study)}
    written = the_tool(tmp_path, given, tool="hypotrail_deliver")
    target = tmp_path / "study deliverables" / "notebook.py"
    assert "Write the Study notebook (Marimo)?" not in written["text"]
    assert str(target) in written["confirmation"] and target.is_file()
    # At step 1 the tool first records the data card's sample, then writes from the Write sequence that recording made.
    starts = [call[0] for call in written["calls"] if call[0] in ("explore", "report")]
    assert starts == ["explore", "report"]
    assert written["calls"][-1] == ["report", f"--study={study}", "--notebook", f"--out={target}",
                                    f"--read-sequence={_after_the_sample(study)}", "--json"]
    assert f"The Study notebook (Marimo) is written at {target}." in written["text"] and "marimo edit" in written["text"]


def _frozen_study(path: Path) -> dict:
    """The `STUDY` value the notebook file freezes, read from its source without running it."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == ["STUDY"]:
            return json.loads(node.value.args[0].value)
    raise AssertionError("the notebook holds no STUDY value")


def _target_looks(study) -> int:
    from hypotrail.core import write_journal
    from hypotrail.ml.tabular.exploration_records import target_looks

    return target_looks(study, write_journal.entries(study))


def _explores(calls: list) -> list:
    return [call for call in calls if call[0] == "explore"]


def _sample_writes(study) -> list:
    """The request id of each completed data card exploration in the Study's journal."""
    from hypotrail.core import write_journal

    return [entry["request_id"] for entry in write_journal.entries(study)
            if entry["command"] == "explore" and entry.get("outcome") == "completed"]


def _after_the_sample(study) -> int:
    """The Write sequence the Study reached once its data card exploration completed."""
    from hypotrail.core import write_journal

    entries = write_journal.entries(study)
    return max(at for at, entry in enumerate(entries, 1) if entry["command"] == "explore" and entry.get("outcome") == "completed")


def test_the_chat_s_notebook_at_step_one_shows_the_eight_sampled_rows_and_the_column_meanings(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    assert read_pause(study)["pause"]["id"] == "discover_data"
    given = {"study": str(study), "deliverable": "notebook", "read_sequence": sequence(study)}
    written = the_tool(tmp_path, given, tool="hypotrail_deliver")
    assert "counts the look at the target once, just before the notebook is written" in written["confirmation"]
    frozen = _frozen_study(tmp_path / "study deliverables" / "notebook.py")
    rows = frozen["data"]["sample"]
    development = {line.split(",")[0] for line in (tmp_path / "inputs" / "assignment.csv").read_text().splitlines()[1:]
                   if line.split(",")[1] == "dev"}
    # The step 1 sample: eight development rows, target included, and never a final-test row.
    assert len(rows) == 8 and all(row["row"] in development for row in rows) and all("mpg" in row for row in rows)
    assert not any(row["row"].startswith("synthetic-sealed-") for row in rows)
    # The column dictionary carries each column's meaning.
    assert frozen["data"]["columns"] and all(column["description"] for column in frozen["data"]["columns"])
    # The rows reach the notebook only: no row of the sample is in the tool's answer to the chat.
    assert not any(row["row"] in written["text"] for row in rows)
    assert "The data card's sample is recorded for the notebook by this chat" in written["text"]


def test_the_counted_look_at_the_target_is_recorded_once_wherever_it_is_displayed(tmp_path, monkeypatch):
    # The chat writes the notebook twice at step 1: one look, journaled under the chat's own request.
    chat = late_walk_study(tmp_path / "chat", monkeypatch)
    first = sequence(chat)
    for _ in range(2):
        written = the_tool(tmp_path / "chat", {"study": str(chat), "deliverable": "notebook", "read_sequence": sequence(chat)},
                           tool="hypotrail_deliver")
        assert "is written at" in written["text"], written["text"]
    assert _target_looks(chat) == 1 and _sample_writes(chat) == [f"chat-data-card-{first}"]
    # The panel, then, finds the sample recorded and records none; had it drawn at the chat's Write sequence, the CLI refuses it.
    assert command("journey", "--study", chat, "--part", "data")["sample"] is not None
    code, refused, _ = run_json("explore", "--study", chat, "--analysis", "data_card", "--request-id", f"panel-data-card-{first}",
                                "--read-sequence", str(first))
    assert code != 0 and refused["ok"] is False and _target_looks(chat) == 1

    # The panel recorded the look first, with its own request: the chat's notebook shows those rows and records none.
    panel = late_walk_study(tmp_path / "panel", monkeypatch)
    at = sequence(panel)
    command("explore", "--study", panel, "--analysis", "data_card", "--request-id", f"panel-data-card-{at}", "--read-sequence", str(at))
    written = the_tool(tmp_path / "panel", {"study": str(panel), "deliverable": "notebook", "read_sequence": sequence(panel)},
                       tool="hypotrail_deliver")
    assert _explores(written["calls"]) == [] and _target_looks(panel) == 1
    assert len(_frozen_study(tmp_path / "panel" / "study deliverables" / "notebook.py")["data"]["sample"]) == 8

    # After step 1, a notebook written for the first time records no look.
    late = late_walk_study(tmp_path / "late", monkeypatch)
    assert answer(late, read_pause(late), option="continue", request_id="step-one-done")[0] == 0
    written = the_tool(tmp_path / "late", {"study": str(late), "deliverable": "notebook", "read_sequence": sequence(late)},
                       tool="hypotrail_deliver")
    assert _explores(written["calls"]) == [] and _target_looks(late) == 0


def _final_rows(study) -> list[str]:
    """Each per-row value of the final test's fits, as text: row ids, targets, predictions, and the signed residuals whose size
    is not one of the recorded aggregates (a size equal to an MAE cannot be told from it)."""
    from hypotrail.core import artifacts
    from hypotrail.core import study as layout
    from hypotrail.ml.tabular.assess import csv_rows

    aggregates = {round(metric["value"], 9) for record in layout.assessment_records(study) for metric in record["metrics"]}
    shown = ["final-7", "final-8", *map(repr, FINAL_TARGETS.values())]
    for attempt_id in layout.attempt_ids(study):
        manifest = layout.read_manifest(study, attempt_id)
        if manifest["effective_config"].get("partition") != "public_check":
            continue
        for ref in layout.observation_set_refs(manifest):
            record = layout.read_record(study, ref["path"])
            for row in csv_rows(artifacts.read_verified(study, record["normalized_ref"])):
                predicted = float(row["y_pred"])
                residual = FINAL_TARGETS[int(row["row_id"].split("-")[1])] - predicted
                shown += [row["y_pred"], repr(predicted)]
                if round(abs(residual), 9) not in aggregates:
                    shown += [repr(residual), repr(-residual)]
    return shown


def test_after_the_opening_the_deliver_tool_writes_the_three_deliverables_with_no_final_test_row(opened_walk, monkeypatch, tmp_path):
    study, _, _ = opened_walk
    attempts = develop(study)
    open_final_test(study, [attempts["mean_baseline"], attempts["linear"]])
    observations = {name: fit(study, name, "public_check")[1]["observation_set_id"] for name in ("linear", "mean_baseline")}
    assessed = {name: assess(study, observation)[1]["assessment"]["assessment_id"] for name, observation in observations.items()}
    assert compare(study, assessed["mean_baseline"], assessed["linear"])[0] == 0
    final_rows = _final_rows(study)
    assert len(final_rows) > 8
    monkeypatch.setenv("HYPOTRAIL_RUN_TOOL", "1")
    out = tmp_path / "deliverables"
    out.mkdir()
    # Without the deliver tool's marker, the run tool's report of the three files still refuses public_check.
    for kind, name in (("lesson", "lesson.html"), ("notebook", "notebook.py"), ("workbench", "workbench.py")):
        code, refused_payload, _ = run_json("report", "--study", study, f"--{kind}", "--out", out / name, "--read-sequence", str(sequence(study)))
        assert code != 0 and refused_payload["error"]["code"] == "PUBLIC_CHECK_REFUSED", (kind, refused_payload)
        assert not (out / name).exists()
    monkeypatch.setenv("HYPOTRAIL_DELIVER_TOOL", "1")
    for kind, name in (("lesson", "lesson.html"), ("notebook", "notebook.py"), ("workbench", "workbench.py")):
        code, printed, err = run_json("report", "--study", study, f"--{kind}", "--out", out / name, "--read-sequence", str(sequence(study)))
        assert code == 0, (kind, printed, err)
        written = (out / name).read_text(encoding="utf-8") + json.dumps(printed)
        # The final test's aggregates may be shown; none of its per-row values is written or printed.
        # A value counts as written when it stands alone, not inside a longer number such as a version string.
        assert [value for value in final_rows if re.search(rf"(?<![\w.]){re.escape(value)}(?![\w])", written)] == [], kind
    # An ordinary report and the handoff pack still refuse public_check, with the marker too.
    for given in (("--out", out / "report.html"), ("--handoff", "--out", out / "handoff")):
        code, refused_payload, _ = run_json("report", "--study", study, *given, "--read-sequence", str(sequence(study)))
        assert code != 0 and refused_payload["error"]["code"] == "PUBLIC_CHECK_REFUSED", refused_payload


def test_the_deliver_tool_writes_nothing_for_a_study_whose_public_check_attempt_has_no_recorded_opening(tmp_path):
    """A non-tabular Study with a public_check Attempt a person ran: no final test was opened through the journey."""
    from test_run_tool_end_to_end import ok

    study = tmp_path / "bike"
    ok("init", "--workload", "bike_day", "--study", study, "--json")
    ok("run", "ml", "--study", study, "--config", "seasonal_7", "--partition", "public_check", "--request-id", "person-public", "--json")
    given = {"study": str(study), "deliverable": "lesson", "read_sequence": sequence(study)}
    refused = the_tool(tmp_path, given, tool="hypotrail_deliver")
    assert "PUBLIC_CHECK_REFUSED" in refused["text"], refused["text"]
    assert not (tmp_path / "bike deliverables" / "lesson.html").exists()


def test_a_notebook_written_with_no_confirmation_still_records_the_chat_s_look_and_says_so(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    at = sequence(study)
    written = the_tool(tmp_path, {"study": str(study), "deliverable": "notebook", "read_sequence": at}, tool="hypotrail_deliver",
                       invoke_alone=True)
    assert written.get("confirmation") is None
    assert _sample_writes(study) == [f"chat-data-card-{at}"] and _target_looks(study) == 1
    assert "The data card's sample is recorded for the notebook by this chat" in written["text"]


def test_the_confirmation_says_a_look_is_counted_even_when_the_notebook_file_exists(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    folder = tmp_path / "study deliverables"
    folder.mkdir()
    (folder / "notebook.py").write_text("# an earlier file\n", encoding="utf-8")
    written = the_tool(tmp_path, {"study": str(study), "deliverable": "notebook", "read_sequence": sequence(study)},
                       tool="hypotrail_deliver")
    assert written.get("confirmation") is not None and "counts the look at the target once, just before the notebook is written" in written["confirmation"]
