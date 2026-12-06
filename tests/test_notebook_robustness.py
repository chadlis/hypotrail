"""The Marimo files survive what happens to them between two writes: Marimo's own save, an edit while one is replaced,
and data whose column names Altair would misread (#620)."""

import json
import os
import re
from pathlib import Path

import pytest

from _parity_late_walk import answer, read_pause
from test_final_test_gate import _development_study, command, sequence  # noqa: F401
from test_report_notebook import kept, run_with_fake_marimo

from hypotrail.ml.tabular.journey import lesson_catalog
from hypotrail.report import frames, marimo, notebook

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "marimo"

# The cells of `fixtures/marimo/`: each kind of cell the notebook writes, a comment and a blank line inside a cell
# included. The fixtures are this file as `marimo.source` writes it and as Marimo 0.17.0 and 0.26.1 saved it unchanged.
SAVED_CELLS = [
    marimo.Cell("import json\n\nimport marimo as mo", (), ("json", "mo")),
    marimo.markdown("# A title\n\nTwo paragraphs, the second\n\nafter a blank line."),
    marimo.Cell('DATA = json.loads("[1, 2]")', ("json",), ("DATA",), hide_code=True),
    marimo.Cell('def draw(values):\n    """A sum."""\n    if not values:\n        return 0\n    return sum(values)',
                (), ("draw",), hide_code=True),
    marimo.Cell("# a comment first\ntotal = draw(DATA)\nmo.md(str(total))", ("DATA", "draw", "mo"), ("total",)),
    marimo.Cell("unused = 1", (), ("unused",)),
]


def saved_by_marimo(text: str, *, version: str = "0.26.1") -> str:
    """What Marimo's save does to a file whose content it does not change, as Marimo 0.17.0 and 0.26.1 did to the
    fixtures: a new version stamp, no blank line after the header, `return a, b` for `return (a, b,)`, a blank line
    before it, and no bare `return`."""
    text = re.sub(r'__generated_with = "[^"]*"', f'__generated_with = "{version}"', text)
    text = re.sub(r"(\n#[^\n]*\n)\n(import marimo\n)", r"\1\2", text)
    text = re.sub(r"\n    return \(([^)]*),\)\n", lambda found: f"\n\n    return {found.group(1)}\n", text)
    return re.sub(r"\n    return\n", "\n", text)


def test_marimo_saves_of_an_unchanged_file_have_its_content():
    written = marimo.source(SAVED_CELLS, header="A header line.")
    assert written == (FIXTURES / "written.py").read_bytes()
    content = marimo.content(written)
    for version in ("0.17.0", "0.26.1"):
        saved = (FIXTURES / f"saved-by-{version}.py").read_bytes()
        assert saved != written and marimo.content(saved) == content, version
        assert marimo.content(saved_by_marimo(written.decode(), version=version).encode()) == content, version
    # A change a person makes is content: a word, a comment, a blank line inside a text, a cell, a hidden cell shown.
    text = written.decode()
    for edited in (text.replace("Two paragraphs", "Two short paragraphs"), text.replace("# a comment first", "# my comment"),
                   text.replace("second\n\n    after", "second\n    after"), text + "\n# my note\n",
                   text.replace("@app.cell(hide_code=True)\ndef _(json)", "@app.cell\ndef _(json)"),
                   text.replace("if __name__", "@app.cell\ndef _():\n    mine = 2\n    return (mine,)\n\n\nif __name__")):
        assert edited != text and marimo.content(edited.encode()) != content, edited
    assert marimo.content(b"not python (") != content and marimo.content(b"\xff") != content


def _write(study, out, kind="notebook"):
    return command("report", "--study", study, f"--{kind}", "--out", out / f"{kind}.py", "--read-sequence", str(sequence(study)))


def test_a_marimo_save_that_changes_no_content_is_no_edit(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="step-one-done")[0] == 0
    out = tmp_path / "deliverables"
    out.mkdir()
    for kind in ("notebook", "workbench"):
        _write(study, out, kind)
    for kind in ("notebook", "workbench"):
        path = out / f"{kind}.py"
        saved = saved_by_marimo(path.read_text(encoding="utf-8"))
        assert saved.encode() != path.read_bytes()
        path.write_text(saved, encoding="utf-8")
        # Written again at a later Write sequence: the file Marimo saved is Hypotrail's, and no copy is kept.
        again = _write(study, out, kind)
        assert again["report"]["kept_edits"] is None, kind
        assert not list(out.glob("*.user-edits-*")) and path.read_bytes() != saved.encode(), kind
    # Saved by Marimo with a change of the person's, it is kept.
    path = out / "notebook.py"
    edited = saved_by_marimo(path.read_text(encoding="utf-8")).replace("## The plan", "## My plan")
    path.write_text(edited, encoding="utf-8")
    assert _write(study, out)["report"]["kept_edits"] == str(out / "notebook.user-edits-1.py")
    assert (out / "notebook.user-edits-1.py").read_text(encoding="utf-8") == edited


def test_an_edit_written_while_the_notebook_is_replaced_is_kept(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    target = out / "notebook.py"
    edited = target.read_bytes() + b"\n# saved by Marimo while the report replaced the file\n"
    replace, raced = os.replace, []

    def replace_after_an_edit(source, destination):
        # Marimo saves in place: the edit lands after every check `report` made of the file, just before the rename.
        if Path(destination) == target and not raced:
            raced.append(True)
            with open(target, "r+b") as handle:
                handle.truncate(0)
                handle.write(edited)
        return replace(source, destination)

    monkeypatch.setattr(os, "replace", replace_after_an_edit)
    again = _write(study, out)
    assert raced == [True]
    assert again["report"]["kept_edits"] == str(out / "notebook.user-edits-1.py")
    assert (out / "notebook.user-edits-1.py").read_bytes() == edited
    assert b"saved by Marimo while" not in target.read_bytes()
    assert [path.name for path in out.iterdir() if path.name.startswith(".")] == []


CHARTS = json.loads((Path(__file__).resolve().parent / "fixtures" / "notebook" / "charts.json").read_text(encoding="utf-8"))


def test_the_distribution_before_and_after_preparation_has_two_facets():
    rows, chart = frames.frame(CHARTS["distribution_before_after"])
    data = CHARTS["distribution_before_after"]["chart_data"]
    assert [row["stage"] for row in rows] == ["before"] * len(data["bins"]) + ["after"] * len(data["log_bins"])
    assert rows[len(data["bins"])]["bin"] == "1 to 3" and rows[-1]["rows"] == data["log_bins"][-1]["n_rows"]
    assert chart["column"] == {"field": "stage", "type": "nominal"} and chart["color"] == chart["column"]


@pytest.mark.parametrize(("name", "fields"), [("residual_by_feature", ["mean_residual", "engine.size:cc"]),
                                             ("dev_vs_final", ["MAE (mpg).fold:1", "rows", "model"]),
                                             ("distribution_before_after", ["bin", "rows", "stage", "stage"])])
def test_a_column_name_holding_a_dot_or_a_colon_is_drawn_from_its_own_column(name, fields, tmp_path):
    question = CHARTS[name]
    rows, chart = frames.frame(question)
    assert rows and chart
    # The recorded walk's own question of that chart, with the fixture's data in place of its recorded data.
    journey = kept("18-done")
    recorded = next(item for card in journey["cards"]["steps"] for item in card["questions"] if item["chart"] == name)
    recorded["chart_data"] = question["chart_data"]
    written, _ = notebook.render_notebook(journey, lesson_catalog(), None)
    path = tmp_path / "notebook.py"
    path.write_bytes(written)
    done = run_with_fake_marimo(path, tmp_path)
    assert done.returncode == 0, done.stderr
    drawn = json.loads(done.stdout.strip().splitlines()[-1])
    assert drawn and all(set(drawn_fields) <= set(columns) for drawn_fields, columns in drawn), drawn
    assert sorted(fields) in [sorted(drawn_fields) for drawn_fields, _ in drawn], drawn


def test_a_refused_delivery_leaves_no_deliverables_folder(tmp_path):
    from test_run_tool_end_to_end import ok, the_tool

    study = tmp_path / "bike"
    ok("init", "--workload", "bike_day", "--study", study, "--json")
    ok("run", "ml", "--study", study, "--config", "seasonal_7", "--partition", "public_check", "--request-id", "person-public", "--json")
    for deliverable in ("lesson", "notebook"):
        refused = the_tool(tmp_path, {"study": str(study), "deliverable": deliverable, "read_sequence": sequence(study)}, tool="hypotrail_deliver")
        assert "The CLI refused" in refused["text"] and "PUBLIC_CHECK_REFUSED" in refused["text"], refused["text"]
        assert not (tmp_path / "bike deliverables").exists(), deliverable
    # A folder that was there before is left as it was, with what it holds.
    (tmp_path / "bike deliverables").mkdir()
    (tmp_path / "bike deliverables" / "mine.txt").write_text("kept", encoding="utf-8")
    refused = the_tool(tmp_path, {"study": str(study), "deliverable": "lesson", "read_sequence": sequence(study)}, tool="hypotrail_deliver")
    assert "PUBLIC_CHECK_REFUSED" in refused["text"]
    assert [path.name for path in (tmp_path / "bike deliverables").iterdir()] == ["mine.txt"]
