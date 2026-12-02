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
    assert chart_for("prediction_time", "--opening-history")["decided"] is True
    assert variables["decided"] is False
    assert variables["slider"] is False
    assert [(col["column"], col["group"]) for col in variables["columns"]][:3] == [
        ("mpg", "Outcome"), ("cylinders", "Engine"), ("displacement", "Engine"),
    ]


def test_data_preview_only_uses_the_authenticated_development_look(tmp_path, monkeypatch):
    from hypotrail.core import explorations
    from test_final_test_gate import sequence

    study, _ = _development_study(tmp_path, monkeypatch)

    def data():
        return command("journey", "--study", study, "--part", "data")["sample"]

    dictionary = command("journey", "--study", study, "--part", "data")["columns"]
    target = next(column for column in dictionary if column["name"] == "mpg")
    assert target["description"] == "Miles per gallon: higher values mean lower fuel consumption."
    displacement = next(column for column in dictionary if column["name"] == "displacement")
    assert displacement["n_missing"] is None

    command("explore", "--study", study, "--analysis", "quality",
            "--read-sequence", str(sequence(study)), "--request-id", "quality-preview")
    dictionary = command("journey", "--study", study, "--part", "data")["columns"]
    displacement = next(column for column in dictionary if column["name"] == "displacement")
    assert displacement["n_missing"] == 0
    assert next(column for column in dictionary if column["name"] == "mpg")["n_missing"] is None

    assert data() is None
    recorded = command("explore", "--study", study, "--analysis", "data_card",
                       "--read-sequence", str(sequence(study)), "--request-id", "data-preview")
    sample = data()
    assert sample["result_id"] == recorded["exploration"]["exploration_id"]
    assert {row["row_key"] for row in sample["items"]} == {f"dev-{n}" for n in range(1, 7)}

    def forbidden(*args):
        raise AssertionError("an unverified exploration body was opened")

    monkeypatch.setattr(explorations, "read_header", lambda *args, **kwargs: None)
    monkeypatch.setattr(explorations, "verify_body", forbidden)
    assert data() is None
