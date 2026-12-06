"""The Marimo files survive what happens to them between two writes: Marimo's own save, an edit while one is replaced,
and data whose column names Altair would misread (#620)."""

import errno
import json
import os
import re
from pathlib import Path

import pytest

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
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


def test_every_real_edit_changes_the_content_marimo_reads():
    text = (FIXTURES / "written.py").read_text(encoding="utf-8")
    saved = (FIXTURES / "saved-by-0.26.1.py").read_text(encoding="utf-8")
    one_line_return = text.replace("    unused = 1\n    return (unused,)", "    unused = 1; return (unused,)")
    on_def_line = text.replace("def _():\n    unused = 1\n    return (unused,)", "def _(): unused = 1")
    edits = {
        "a cell renamed": (text, text.replace("def _(json):", "def load(json):")),
        "a comment on a cell's def line": (text, text.replace("def _(json):", "def _(json):  # loads the data")),
        "a decorator above a function cell": (saved, saved.replace("@app.function(hide_code=True)\ndef draw",
                                                                   "@functools.cache\n@app.function(hide_code=True)\ndef draw")),
        "a decorator below a function cell's": (saved, saved.replace("@app.function(hide_code=True)\ndef draw",
                                                                     "@app.function(hide_code=True)\n@functools.cache\ndef draw")),
        "code on the return line": (one_line_return, one_line_return.replace("unused = 1; return", "unused = 2; return")),
        "a comment on the return line": (text, text.replace("    return (total,)", "    return (total,)  # the sum")),
        "a cell's settings": (text, text.replace("@app.cell\ndef _(DATA, draw, mo)", "@app.cell(disabled=True)\ndef _(DATA, draw, mo)")),
        "a comment": (text, text.replace("# a comment first", "# my comment")),
        "a markdown text": (text, text.replace("Two paragraphs", "Two short paragraphs")),
        "a comment between decorators": (text, text.replace("@app.cell\ndef _():\n    unused", "@app.cell\n# mine\ndef _():\n    unused")),
        "code after the version stamp": (text, text.replace('__generated_with = "0.17.0"', '__generated_with = "0.17.0"; secret = 1')),
        "a cell's code on its def line": (on_def_line, on_def_line.replace("def _(): unused = 1", "def _(): unused = 2")),
    }
    for name, (before, after) in edits.items():
        assert before != after, name
        assert marimo.content(after.encode()) != marimo.content(before.encode()), name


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


def _edit(out) -> bytes:
    target = out / "notebook.py"
    edited = target.read_bytes() + b"\n# my note\n"
    target.write_bytes(edited)
    return edited


def _files(out) -> dict:
    return {path.name: path.read_bytes() for path in out.iterdir()}


def test_a_failed_copy_of_an_edited_notebook_loses_no_edit(tmp_path, monkeypatch):
    from hypotrail.core import artifacts

    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    edited = _edit(out)

    def no_space(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(artifacts, "create_exclusively", no_space)
    code, printed, _ = run_json("report", "--study", study, "--notebook", "--out", out / "notebook.py", "--read-sequence", str(sequence(study)))
    # The edit is in a file the person can find, whether the write succeeded or not.
    assert edited in _files(out).values(), (code, printed, sorted(_files(out)))
    assert [name for name in _files(out) if name.startswith(".")] == []


def _path_of(descriptor) -> str:
    return os.readlink(f"/proc/self/fd/{descriptor}")


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="reads the path of a descriptor from /proc")
def test_without_hard_links_an_edited_notebook_is_copied_and_a_failed_copy_leaves_no_part(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    edited = _edit(out)

    def no_link(*args, **kwargs):
        raise NotImplementedError("link: follow_symlinks unavailable on this platform")

    monkeypatch.setattr(os, "link", no_link)
    fsync = os.fsync

    def no_space_for_a_copy(descriptor):
        if ".user-edits-" in _path_of(descriptor):
            raise OSError(errno.ENOSPC, "No space left on device")
        return fsync(descriptor)

    monkeypatch.setattr(os, "fsync", no_space_for_a_copy)
    code, printed, _ = run_json("report", "--study", study, "--notebook", "--out", out / "notebook.py", "--read-sequence", str(sequence(study)))
    assert code != 0 and printed["error"]["code"] == "INFRASTRUCTURE_FAILURE", printed
    # Nothing was replaced, and no part of a copy is left.
    assert _files(out) == {"notebook.py": edited}
    monkeypatch.setattr(os, "fsync", fsync)
    again = _write(study, out)
    assert again["report"]["kept_edits"] == str(out / "notebook.user-edits-1.py")
    assert (out / "notebook.user-edits-1.py").read_bytes() == edited and (out / "notebook.py").read_bytes() != edited
    assert [name for name in _files(out) if name.startswith(".")] == []


def _report(study, out):
    return run_json("report", "--study", study, "--notebook", "--out", out / "notebook.py", "--read-sequence", str(sequence(study)))


@pytest.mark.parametrize(("edited_before", "failure"), [(True, OSError(errno.EIO, "Input/output error")), (False, OSError(errno.EIO, "Input/output error")),
                                                     (True, RuntimeError("a bug")), (False, RuntimeError("a bug"))])
def test_a_failure_after_the_rename_says_where_each_file_is_and_the_next_write_claims_no_edit(edited_before, failure, tmp_path, monkeypatch):
    from hypotrail.report import command as report_command

    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    replaced = _edit(out) if edited_before else (out / "notebook.py").read_bytes()
    edited, calls = report_command._edited, []

    def fails_once(*args):
        if not calls:
            calls.append(True)
            raise failure
        return edited(*args)

    monkeypatch.setattr(report_command, "_edited", fails_once)
    code, printed, _ = _report(study, out)
    assert calls == [True] and code != 0, printed
    leftover = out / "notebook.user-edits-1.py"
    details = printed["error"]["details"]
    # The answer says the new file is written and where the replaced one is kept.
    assert (details.get("written"), details.get("kept_edits")) == (str(out / "notebook.py"), str(leftover)), printed
    assert str(leftover) in printed["error"]["message"] and _files(out).get(leftover.name) == replaced
    assert (out / "notebook.py").read_bytes() != replaced
    assert [name for name in _files(out) if name.startswith(".")] == []
    # Written again with no edit, the file is Hypotrail's: no edit of the person's is claimed, and the leftover stays.
    again = _write(study, out)
    assert again["report"]["kept_edits"] is None and not (out / "notebook.user-edits-2.py").exists(), again
    assert leftover.read_bytes() == replaced
    # The person's edit after that is kept under the next free name, the leftover unchanged.
    edited_later = _edit(out)
    assert _write(study, out)["report"]["kept_edits"] == str(out / "notebook.user-edits-2.py")
    assert (out / "notebook.user-edits-2.py").read_bytes() == edited_later and leftover.read_bytes() == replaced


@pytest.mark.parametrize("edited_before", [True, False])
def test_an_end_entry_that_cannot_be_appended_after_the_rename_leaves_the_next_write_claiming_no_edit(edited_before, tmp_path, monkeypatch):
    from hypotrail.core import write_journal

    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    replaced = _edit(out) if edited_before else (out / "notebook.py").read_bytes()
    end, calls = write_journal._Session.end, []

    def no_space_once(self, outcome):
        if not calls:
            calls.append(outcome)
            raise OSError(errno.ENOSPC, "No space left on device")
        return end(self, outcome)

    monkeypatch.setattr(write_journal._Session, "end", no_space_once)
    code, printed, _ = _report(study, out)
    assert calls and code != 0, printed
    assert (out / "notebook.py").read_bytes() != replaced
    if edited_before:
        assert (out / "notebook.user-edits-1.py").read_bytes() == replaced
    # The Write has a begin and no end: its receipt still names the file as Hypotrail's.
    again = _write(study, out)
    assert again["report"]["kept_edits"] is None, again
    assert sorted(name for name in _files(out) if "user-edits" in name) == (["notebook.user-edits-1.py"] if edited_before else [])
    assert printed["error"]["details"].get("written") == str(out / "notebook.py"), printed
    assert printed["error"]["details"].get("kept_edits") == (str(out / "notebook.user-edits-1.py") if edited_before else None), printed


def test_an_interrupt_after_the_rename_leaves_the_next_write_claiming_no_edit(tmp_path, monkeypatch):
    from hypotrail.core import artifacts

    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    sync, calls = artifacts.sync_folder, []

    def interrupt_once(path):
        if not calls:
            calls.append(path)
            raise KeyboardInterrupt
        return sync(path)

    monkeypatch.setattr(artifacts, "sync_folder", interrupt_once)
    with pytest.raises(KeyboardInterrupt):
        _report(study, out)
    assert calls
    again = _write(study, out)
    assert again["report"]["kept_edits"] is None, again


def test_a_failure_before_the_rename_leaves_the_folder_as_it_was(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    edited = _edit(out)
    fsync = os.fsync

    def no_space_for_the_new_file(descriptor):
        if _path_of(descriptor).startswith(f"{out}/.notebook.py.") and _path_of(descriptor).endswith(".tmp"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return fsync(descriptor)

    monkeypatch.setattr(os, "fsync", no_space_for_the_new_file)
    code, printed, _ = _report(study, out)
    assert code != 0 and printed["error"]["details"] == {"type": "OSError"}, printed
    assert _files(out) == {"notebook.py": edited}


def test_a_file_that_goes_away_while_it_is_linked_is_looked_at_again(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    edited = _edit(out)
    link, calls = os.link, []

    def missing_once(source, destination, **kwargs):
        if not calls:
            calls.append(destination)
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")
        return link(source, destination, **kwargs)

    monkeypatch.setattr(os, "link", missing_once)
    assert _write(study, out)["report"]["kept_edits"] == str(out / "notebook.user-edits-1.py")
    assert calls and (out / "notebook.user-edits-1.py").read_bytes() == edited


def test_the_handbook_row_of_infrastructure_failure_names_the_details_of_an_unfinished_write(tmp_path, monkeypatch):
    from hypotrail.report import command as report_command

    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    _edit(out)

    def fails(*args):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(report_command, "_edited", fails)
    _, printed, _ = _report(study, out)
    chapter = (Path(__file__).resolve().parent.parent / "docs" / "handbook" / "chapters" / "04-study-and-attempts.html").read_text(encoding="utf-8")
    row = re.search(r'<tr data-code="INFRASTRUCTURE_FAILURE"[^>]*data-details="([^"]*)"', chapter)
    assert printed["error"]["code"] == "INFRASTRUCTURE_FAILURE" and set(row.group(1).split()) == set(printed["error"]["details"]), (row.group(1), printed)


def test_a_receipt_that_cannot_be_recorded_leaves_the_edited_notebook_in_place(tmp_path, monkeypatch):
    from hypotrail.core import artifacts

    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    edited = _edit(out)
    publish = artifacts.publish_record

    def no_space(study_folder, relative, record, *, role):
        if relative.startswith("deliverables/"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return publish(study_folder, relative, record, role=role)

    monkeypatch.setattr(artifacts, "publish_record", no_space)
    code, printed, _ = _report(study, out)
    assert code != 0 and printed["error"]["code"] == "INFRASTRUCTURE_FAILURE", printed
    # The receipt is recorded before the file is replaced: nothing was replaced, and the edit is where it was.
    assert _files(out) == {"notebook.py": edited}


def test_an_interrupt_just_after_the_rename_loses_no_edit(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    out = tmp_path / "deliverables"
    out.mkdir()
    _write(study, out)
    edited = _edit(out)
    target, replace = out / "notebook.py", os.replace

    def rename_then_interrupt(source, destination):
        replace(source, destination)
        if Path(destination) == target:
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", rename_then_interrupt)
    with pytest.raises(KeyboardInterrupt):
        _report(study, out)
    assert edited in _files(out).values(), sorted(_files(out))
    assert (out / "notebook.user-edits-1.py").read_bytes() == edited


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
