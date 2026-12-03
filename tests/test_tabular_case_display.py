"""The Case"s declared display readings use no row data."""

import json
from pathlib import Path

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
    evidence.rows["prediction_time"] = {"decision": {"option": "My own prediction moment."}}
    assert step_cards.f_moment(evidence)["variant"] == "no_timeline"


def test_split_reading_uses_only_the_matching_recorded_draw():
    evidence = _case_evidence()
    fill = step_cards.f_split_sealed(evidence)
    data = fill["chart_data"]
    assert fill["variant"] == "strata" and data["method"] == "quantile_stratified" and data["bins"] == 5
    assert sum(row["development"] for row in data["strata"]) == evidence.dev
    assert sum(row["sealed"] for row in data["strata"]) == evidence.sealed
    assert evidence.derived["workload-test"]["derived"]["sealed_draw_bins"] == 5
    other = step_cards.f_split_sealed(_case_evidence(change_assignment=True))
    assert other["variant"] == "recorded" and other["chart_data"]["strata"] is None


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
