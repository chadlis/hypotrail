"""T19c: the defensibility pill's derivation beyond the walk's states (a reopened step, the end, a sealed split)."""

import json

from hypotrail.ml.tabular import claims

from _study_helpers import EXAMPLES, ROOT

COPY = json.loads((ROOT / "src" / "hypotrail" / "ml" / "tabular" / "journey" / "texts.json").read_bytes())["data"]["python"]
DECLARATION = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
STEPS = (
    "discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion",
    "structural_eda", "preprocessing", "train_eda", "models", "model_variant", "model_choice", "final_test", "conclusion",
)


def _steps(done, current=None, reopened=(), results=None):
    rows = [{
        "step": step, "state": "done" if step in done else "current" if step == current else "upcoming",
        "decision": {"decision_id": "d", "level": "relayed", "option_id": "x"} if step in done else None,
        "reopened": step in reopened, "results": (results or {}).get(step, []),
    } for step in STEPS]
    return {"current": None if current is None else {"step": current}, "list": rows}


def test_a_reopened_step_turns_the_pill_to_a_warning():
    steps = _steps(STEPS[:4], current="error_metric", reopened=("error_metric",))
    pill = claims.defensible(steps, DECLARATION, {"state": "sealed"}, COPY)
    assert pill["state"] == "warn" and pill["items"][0] == {
        "id": "unconfirmed_decisions", "severity": "blocking",
        "text": "Not confirmed by you yet: the error measure, the success criterion, the preparation of the variables, "
                "the variant to compare, the model choice, the opening of the final test and the conclusion.",
    }
    assert pill["count"] == 4  # every limit that is not context: the blocking one, the caveat and the two not final


def test_before_the_split_the_limits_speak_of_two_partitions():
    pill = claims.defensible(_steps(STEPS[:1], current="prediction_time"), DECLARATION, {"state": "sealed"}, COPY)
    texts = {item["id"]: item["text"] for item in pill["items"]}
    assert texts["validation_is_not_independent"].startswith("Validation rows are used")
    assert "fall in both partitions" in texts["grouped_split_unsupported"] and "car_name" in texts["grouped_split_unsupported"]


def test_the_end_counts_its_caveats_and_ticks_the_opening():
    steps = _steps(STEPS, results={"models": ["a", "b"]})
    pill = claims.defensible(steps, DECLARATION, {"state": "opened"}, COPY)
    assert (pill["state"], pill["count"]) == ("limits", 2)
    assert [item["id"] for item in pill["items"]] == [
        "stale_results", "validation_is_not_independent", "public_data_already_explored", "grouped_split_unsupported",
        "no_causality", "workbench_not_tracked",
    ]
    assert [point["done"] for point in pill["points"]] == [False, False, True, False, True]


def test_a_conclusion_that_came_back_is_outdated_and_blocks():
    steps = _steps(STEPS[:-1], current="conclusion", reopened=("conclusion",), results={"models": ["a", "b"]})
    pill = claims.defensible(steps, DECLARATION, {"state": "opened"}, COPY)
    assert pill["state"] == "warn"
    assert [item["id"] for item in pill["items"] if item["severity"] == "blocking"] == [
        "conclusion_outdated", "unconfirmed_decisions",
    ]


def test_a_changed_final_test_does_not_tick_the_opening():
    pill = claims.defensible(_steps(STEPS), DECLARATION, {"state": "changed"}, COPY)
    assert pill["points"][2] == {"id": "final_test_opened_once", "done": False}
