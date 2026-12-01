import json
from pathlib import Path

from hypotrail.core.journey import steps


_CATALOG = Path(__file__).resolve().parents[1] / "src" / "hypotrail" / "ml" / "tabular" / "journey"
_MOMENTS = {
    "frame": ("discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion"),
    "evidence": ("structural_eda", "preprocessing", "train_eda"),
    "compare": ("models", "model_variant", "model_choice"),
    "conclude": ("final_test", "conclusion"),
}


def _metadata():
    return json.loads((_CATALOG / "step_order.json").read_bytes())


def _catalogs():
    words = json.loads((_CATALOG / "texts.json").read_bytes())["data"]["python"]["companion"]
    work = json.loads((_CATALOG / "steps.json").read_bytes())["data"]
    return words, work


def _order():
    words, work = _catalogs()
    return [
        {**row, "name": words["step_names"][row["step"]], "short": words["step_labels"][row["step"]],
         "title": work["engine"][row["step"]]["title"]}
        for row in _metadata()
    ], work["moments"]


def _decision(step, value, sequence):
    return {"question_id": f"journey:{step}", "decision_id": f"test-decision-{sequence}",
            "option_id": value, "option": value, "write_sequence": sequence, "applies": True, "level": "panel"}


def test_tabular_plan_covers_the_catalog_in_the_four_legacy_moments():
    order, moments = _order()
    exact = [(step, moment) for moment, steps_in_moment in _MOMENTS.items() for step in steps_in_moment]
    assert len(order) == 14
    assert [(row["step"], row["moment"]) for row in order] == exact
    assert [moment["id"] for moment in moments] == list(_MOMENTS)
    words, work = _catalogs()
    assert {row["step"] for row in order} == set(words["step_names"]) == set(words["step_labels"]) == set(work["engine"])
    assert [row["step"] for row in order if not row["decision"]] == ["structural_eda", "models"]

    earlier_decisions = set()
    for row in _metadata():
        assert row.keys() == {"step", "moment", "decision", "depends_on"}
        assert type(row["decision"]) is bool
        assert len(row["depends_on"]) == len(set(row["depends_on"]))
        assert set(row["depends_on"]) <= earlier_decisions
        if row["decision"]:
            earlier_decisions.add(row["step"])
        else:
            assert row["depends_on"] == []


def test_latest_twenty_percent_criterion_reopens_only_model_choice_and_conclusion():
    order, moments = _order()
    facts = {row["step"]: {"complete": True, "results": []} for row in order}
    history = [_decision(row["step"], "10%" if row["step"] == "success_criterion" else "adopted", n)
               for n, row in enumerate(order, start=1) if row["decision"]]
    initial = steps({"decisions": history}, order, moments, facts)
    assert initial["current"] is None
    assert all(row["state"] == "done" for row in initial["list"])

    new = _decision("success_criterion", "20%", 15)
    reconsidered = steps({"decisions": [new, *history]}, order, moments, facts)
    assert reconsidered["current"] == {"step": "model_choice", "n": 12}
    assert reconsidered["list"][5]["decision"]["option_id"] == "20%"
    assert [row["n"] for row in reconsidered["list"] if row["reopened"]] == [12, 14]
    assert reconsidered["list"][12]["state"] == "done"


def test_completion_facts_and_decision_reopening_are_independent():
    order, moments = _order()
    facts = {row["step"]: {"complete": True, "results": []} for row in order}
    history = [_decision(row["step"], "adopted", n) for n, row in enumerate(order, start=1) if row["decision"]]
    facts["structural_eda"] = {"complete": False, "results": []}
    current = steps({"decisions": history}, order, moments, facts)
    assert current["current"] == {"step": "structural_eda", "n": 7}
    assert current["list"][6]["decision"] is None
    assert not any(row["reopened"] for row in current["list"])

    new_moment = _decision("prediction_time", "new moment", 15)
    reconsidered = steps({"decisions": [*history, new_moment]}, order, moments, facts)
    assert reconsidered["current"] == {"step": "feature_availability", "n": 3}
    # The split waits for the availability step to be completed. Its Decision does not reopen on a new moment.
    assert reconsidered["list"][3]["state"] == "done"
    assert not reconsidered["list"][3]["reopened"]
