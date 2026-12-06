"""Verify the Case readings with declarations and early Study Decisions."""

import json
from pathlib import Path

import pytest

from _study_helpers import run_json
from test_tabular_prediction_time import _continue_from_data_card
from test_tabular_split_pause import _split_inputs

from hypotrail.ml.tabular import journey, step_cards

WORKLOAD = Path(__file__).resolve().parents[1] / "examples" / "auto_mpg" / "workload.json"


def _case_evidence(*, change_prediction=False, change_assignment=False):
    declaration = json.loads(WORKLOAD.read_bytes())
    if change_prediction:
        declaration["prediction_moment"] = "A different prediction moment."
    if change_assignment:
        declaration["memberships"]["sha256"] = "0" * 64
    return step_cards.Evidence(
        None, {"workload": "auto_mpg"}, declaration, "workload-test", {"list": []},
        [], {}, None, None, 0, journey._panel_catalogs(),
    )


def test_prediction_reading_uses_the_declared_timeline_only_for_its_moment():
    evidence = _case_evidence()
    fill = step_cards.f_moment(evidence)
    assert fill["variant"] == "timeline"
    data = fill["chart_data"]
    assert [milestone["id"] for milestone in data["milestones"]] == ["design", "body", "tests", "measured"]
    assert data["moment_after"] == "body" and data["status"] == "scenario_assumption"
    assert _case_evidence(change_prediction=True).declaration["data_source"] == evidence.declaration["data_source"]
    assert step_cards.f_moment(_case_evidence(change_prediction=True))["variant"] == "no_timeline"


def test_split_reading_uses_only_the_matching_recorded_draw():
    evidence = _case_evidence()
    fill = step_cards.f_split_sealed(evidence)
    data = fill["chart_data"]
    assert fill["variant"] == "strata" and data["method"] == "quantile_stratified" and data["bins"] == 5
    assert sum(row["development"] for row in data["strata"]) == evidence.dev
    assert sum(row["sealed"] for row in data["strata"]) == evidence.sealed
    # The band count is the Case display's, captured from the old tool, not a value of the Workload record.
    assert fill["values"]["bins"].record_id == "case_display" and fill["values"]["bins"].path == "auto_mpg.sealed_draw.bins"
    assert evidence.derived["case_display"]["auto_mpg"]["sealed_draw"]["bins"] == 5
    assert "workload-test" not in evidence.derived
    other = step_cards.f_split_sealed(_case_evidence(change_assignment=True))
    assert other["variant"] == "recorded" and other["chart_data"]["strata"] is None


def test_the_case_display_draw_is_the_old_split_pause_chart_it_cites():
    case = journey._panel_catalogs()["case_display"]["auto_mpg"]
    sources = json.loads((WORKLOAD.parents[2] / "src" / "hypotrail" / "ml" / "tabular" / "journey" / "case_display.json")
                         .read_bytes())["sources"]
    recorded, = [
        question["chart_data"]
        for step in json.loads((WORKLOAD.parents[2] / sources["sealed_draw"]).read_bytes())["digest"]["texts"]["en"]["step_cards"]["steps"]
        for question in step["questions"] if question["id"] == "split.sealed"
    ]
    draw = case["sealed_draw"]
    assert {key: draw[key] for key in ("method", "bins", "strata")} == {key: recorded[key] for key in ("method", "bins", "strata")}


def test_the_final_test_partition_draws_the_same_matching_recorded_draw_as_the_split():
    """Step 13's partition chart is the old engine's: the split's strata on the pinned assignment, the strip without them."""
    evidence = _case_evidence()
    split = step_cards.f_split_sealed(evidence)["chart_data"]
    final = step_cards.f_final_what(evidence)["chart_data"]
    assert final == split and [row["sealed"] for row in final["strata"]] == [17, 15, 16, 17, 15]
    other = step_cards.f_final_what(_case_evidence(change_assignment=True))["chart_data"]
    assert other["strata"] is None and other["method"] is None and other["development"] == evidence.dev


def test_another_target_uses_neither_case_reading():
    evidence = _case_evidence()
    evidence.declaration["target_column"] = "weight"
    evidence.declaration["columns"]["mpg"]["role"] = "feature"
    evidence.declaration["columns"]["weight"]["role"] = "target"

    assert step_cards.f_moment(evidence)["variant"] == "no_timeline"
    assert step_cards.f_split_sealed(evidence)["variant"] == "recorded"


def test_another_availability_declaration_uses_the_recorded_moment():
    evidence = _case_evidence()
    evidence.declaration["columns"]["horsepower"]["availability"]["value"] = "unknown"

    assert step_cards.f_moment(evidence)["variant"] == "no_timeline"
    assert step_cards.f_split_sealed(evidence)["variant"] == "strata"


@pytest.mark.parametrize("moment", [None, "My own prediction moment.", step_cards.adoption_label()])
def test_timeline_reads_the_moment_recorded_by_the_study(tmp_path, moment):
    reference = WORKLOAD.parents[2] / "tests" / "fixtures" / "parity" / "reference-en"
    study = tmp_path / "study"
    _continue_from_data_card(study, _split_inputs(tmp_path / "inputs"))
    selectors = ("journey", "--study", study)
    code, waiting, err = run_json(*selectors, "--part", "pause")
    assert code == 0 and not err
    assert waiting["pause"]["id"] == "prediction_time"

    for capture in ("02-prediction_time-pause.json", "04-split-pause.json"):
        recorded = json.loads((reference / capture).read_bytes())
        expected, = [
            question["chart_data"] for step in recorded["digest"]["texts"]["en"]["step_cards"]["steps"]
            for question in step["questions"] if question["id"] == "moment.when"
        ]
        if expected["decided"]:
            custom = ("--moment-message", moment, "--restatement", moment) if moment else ()
            code, adopted, err = run_json(
                "journey", "answer", "--study", study, "--pause", "prediction_time", "--option", "adopt",
                "--channel", "chat_choice", "--request-id", "case-timeline-adoption",
                "--read-sequence", waiting["write_sequence"], *custom,
            )
            assert code == 0 and not err, adopted
        code, result, err = run_json(*selectors, "--part", "cards", "--step", "prediction_time")
        assert code == 0 and not err, result
        actual, = [
            question["chart_data"] for step in result["cards"]["steps"]
            for question in step["questions"] if question["id"] == "moment.when"
        ]
        if expected["decided"] and moment:
            assert set(actual) == {"columns"}
        else:
            assert actual == expected


@pytest.mark.parametrize("change", ["order", "group"])
def test_timeline_falls_back_when_its_ordering_or_groups_change(change):
    evidence = _case_evidence()
    if change == "order":
        evidence.declaration.pop("split_order_column")
    else:
        evidence.declaration["columns"]["weight"]["group"] = "A custom group"

    assert step_cards.f_moment(evidence)["variant"] == "no_timeline"
    assert step_cards.f_split_sealed(evidence)["variant"] == "strata"


def test_variables_reading_uses_the_declared_timeline_without_its_slider():
    evidence = _case_evidence()
    timeline = step_cards.f_moment(evidence)["chart_data"]
    data = step_cards.f_variables(evidence)["chart_data"]
    assert data == {**timeline, "slider": False, "decided": False}
    assert set(step_cards.f_variables(_case_evidence(change_prediction=True))["chart_data"]) == {"columns"}


def test_variables_reading_is_decided_once_the_kept_variables_are(monkeypatch):
    evidence = _case_evidence()
    # The kept lists and the counts read the Decision's record, which this Study-less evidence does not hold.
    declared = step_cards._availability(evidence)
    monkeypatch.setattr(step_cards, "_availability", lambda x: declared)
    monkeypatch.setattr(step_cards, "_derived", lambda *args: None)
    evidence.rows["feature_availability"] = {"step": "feature_availability", "decision": {"decision_id": "decision-test"}}
    assert step_cards.f_variables(evidence)["chart_data"]["decided"] is True


def test_metric_example_gives_the_case_unit_note_only_for_its_unit():
    reference = WORKLOAD.parents[2] / "tests" / "fixtures" / "parity" / "reference-en" / "05-error_metric-pause.json"
    recorded, = [
        question["chart_data"]["unit_note"]
        for step in json.loads(reference.read_bytes())["digest"]["texts"]["en"]["step_cards"]["steps"]
        for question in step["questions"] if question["id"] == "metric.weigh"
    ]
    assert step_cards.f_metric(_case_evidence())["chart_data"]["unit_note"] == recorded
    other = _case_evidence()
    other.unit = "km/l"
    assert step_cards.f_metric(other)["chart_data"]["unit_note"] is None
    other = _case_evidence()
    other.declaration["target_column"] = "weight"
    assert step_cards.f_metric(other)["chart_data"]["unit_note"] is None


def test_data_view_gives_the_twins_column_definitions_and_the_quality_missing_counts(monkeypatch):
    """#563: the step 1 dictionary fold reads each column's definition and missing count from the `data` part."""
    card = json.loads((WORKLOAD.parents[2] / "tests" / "fixtures" / "parity" / "reference-en" / "01-discover_data.json")
                      .read_bytes())["data_card"]
    evidence = _case_evidence()
    monkeypatch.setattr(evidence, "explored", lambda step, analysis: None)
    columns = step_cards.data(evidence)["columns"]
    assert {column["name"] for column in columns} == set(evidence.declaration["columns"])
    for column in columns:
        assert f"): {column['description']}\n    fr: {column['description_fr']}\n" in card, column["name"]
        assert column["n_missing"] is None

    quality = {"missing": [{"column": "horsepower", "n_missing": 6, "share": 0.02}, {"column": "weight", "n_missing": 0}]}
    monkeypatch.setattr(evidence, "explored", lambda step, analysis: ("exploration-test", quality)
                        if (step, analysis) == ("structural_eda", "quality") else None)
    counts = {column["name"]: column["n_missing"] for column in step_cards.data(evidence)["columns"]}
    assert counts["horsepower"] == 6 and counts["weight"] == 0 and counts["mpg"] is None


def test_data_view_gives_no_definition_for_another_case():
    evidence = _case_evidence()
    evidence.declaration["target_column"] = "weight"
    assert all(column["description"] is None for column in step_cards.data(evidence)["columns"])
