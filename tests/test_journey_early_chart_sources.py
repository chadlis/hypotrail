"""Fresh Journey reads supply the Auto MPG display scenario without opening a dataset."""

from _parity_late_walk import answer, read_pause
from test_final_test_gate import _development_study, command


def test_the_prediction_and_variables_charts_get_the_pinned_display_scenario(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="first-step")[0] == 0

    def chart_for(step, *flags):
        read = command("journey", "--study", study, "--part", "all", *flags)
        card = next(card for card in read["cards"]["steps"] if card["step"] == step)
        return card["questions"][0]["chart_data"]

    assert "milestones" not in chart_for("prediction_time")
    timeline = chart_for("prediction_time", "--opening-history")
    assert timeline["status"] == "scenario_assumption"
    assert timeline["slider"] is True
    assert [stop["id"] for stop in timeline["milestones"]] == ["design", "body", "tests", "measured"]
    assert timeline["positions"][0]["dropped"] == ["weight"]
    assert timeline["positions"][1]["uncertain"] == ["acceleration"]

    assert answer(study, read_pause(study), option="adopt", request_id="prediction-moment")[0] == 0
    variables = chart_for("feature_availability", "--opening-history")
    assert variables["slider"] is False
    assert [(col["column"], col["group"]) for col in variables["columns"]][:3] == [
        ("mpg", "Outcome"), ("cylinders", "Engine"), ("displacement", "Engine"),
    ]
