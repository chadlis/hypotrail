"""The `data` part of the journey read, through the CLI: the step 1 columns fold's definitions and missing counts, and the
counted sample, each from its own source (chadlis/hypotrail#563)."""

import json
from pathlib import Path

from _parity_late_walk import late_walk_development_study, walk
from test_final_test_gate import _authorize, _development_study, _row, _write_export, command, sequence

ROOT = Path(__file__).resolve().parent.parent
CASE_DISPLAY = ROOT / "src" / "hypotrail" / "ml" / "tabular" / "journey" / "case_display.json"


def _columns(study) -> dict:
    return {column["name"]: column for column in command("journey", "--study", study, "--part", "data")["columns"]}


def test_each_column_carries_the_definition_of_the_twins_step_1_card(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    content = json.loads(CASE_DISPLAY.read_bytes())
    # The definitions are a capture of the twin: the file names its step 1 card, which prints each one after the column.
    twin = json.loads((ROOT / content["sources"]["dictionary"]).read_bytes())["data_card"]
    columns = _columns(study)
    assert set(columns) == set(content["data"]["auto_mpg"]["dictionary"])
    for name, column in columns.items():
        assert column["description"], name
        assert f"): {column['description']}\n    fr: {column['description_fr']}\n" in twin, name
    assert columns["mpg"]["description"] == "Miles per gallon: higher values mean lower fuel consumption."


def test_missing_counts_come_from_the_quality_look_of_the_structural_step(tmp_path, monkeypatch):
    study = late_walk_development_study(tmp_path, monkeypatch)
    seen = {}

    def observe(state, read):
        if state in ("01-discover_data", "07-structural_eda-run", "08-preprocessing-pause"):
            seen[state] = {name: column["n_missing"] for name, column in _columns(study).items()}

    for state, _, _ in walk(study, observe):
        if state == "08-preprocessing-pause":
            break
    # No record holds the missing counts before the structural step's Quality look.
    assert set(seen["01-discover_data"].values()) == {None}
    assert set(seen["07-structural_eda-run"].values()) == {None}
    # The Quality look counts every column but the target, which it does not read; the synthetic rows miss no cell.
    counts = seen["08-preprocessing-pause"]
    assert counts.pop("mpg") is None
    assert counts == dict.fromkeys(counts, 0) and len(counts) == 8


def test_the_sample_is_served_only_from_the_authenticated_development_look(tmp_path, monkeypatch):
    from hypotrail.core import explorations

    study, _ = _development_study(tmp_path, monkeypatch)

    def sample():
        return command("journey", "--study", study, "--part", "data")["sample"]

    assert sample() is None
    recorded = command("explore", "--study", study, "--analysis", "data_card",
                       "--read-sequence", str(sequence(study)), "--request-id", "data-preview")
    served = sample()
    assert served is not None
    assert served["result_id"] == recorded["exploration"]["exploration_id"]
    assert {row["row_key"] for row in served["items"]} == {f"dev-{n}" for n in range(1, 7)}

    def forbidden(*args):
        raise AssertionError("an unverified exploration body was opened")

    monkeypatch.setattr(explorations, "read_header", lambda *args, **kwargs: None)
    monkeypatch.setattr(explorations, "verify_body", forbidden)
    assert sample() is None


def test_the_rows_with_a_declared_special_value_are_served_without_the_target_from_the_same_look(tmp_path, monkeypatch):
    study, development = _development_study(tmp_path, monkeypatch)
    # Auto MPG declares "?" in horsepower; the export carries it as an empty cell, here in two development rows.
    rows = [_row(f"dev-{item}", (item - 1) // 3 + 1, item, 2 * item + 1) for item in range(6, 0, -1)]
    for row in rows:
        if row["row_id"] in ("dev-2", "dev-5"):
            row["horsepower"] = ""
    _write_export(development, rows)
    _authorize(monkeypatch, development)

    def special():
        return command("journey", "--study", study, "--part", "data")["special_rows"]

    assert special() is None
    recorded = command("explore", "--study", study, "--analysis", "data_card",
                       "--read-sequence", str(sequence(study)), "--request-id", "data-preview")
    served = special()
    assert served["result_id"] == recorded["exploration"]["exploration_id"] and served["n_rows"] == 2
    assert "mpg" not in served["columns"] and all("mpg" not in item["values"] for item in served["items"])
    assert [(item["row_key"], item["values"]["horsepower"]) for item in served["items"]] == [("dev-2", None), ("dev-5", None)]
    # The look stays one look at the target: the sample's eight rows at most.
    assert recorded["exploration"]["rows_read"] == 6
