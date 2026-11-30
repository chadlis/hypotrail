"""The first Model choice picker uses checked Development evidence."""

import json
from pathlib import Path

import pytest

from hypotrail.ml.tabular import journey


@pytest.mark.parametrize("status", ["met", "not_met", "uncertain", "not_assessed"])
def test_current_model_picker_matches_the_approved_order_independently_of_the_ranking(status):
    captured = json.loads((Path(__file__).parent / "fixtures/parity/reference-en/12-model_choice.chat.json").read_text())
    picker = captured[2]
    evidence = {
        "metric": "mae", "comparison_ids": ("linear-comparison", "ridge-comparison", "ebm-comparison"),
        "configurations": {"linear": [], "ridge_nested_cv": [], "ebm": []},
        "criterion": {"assessment": {"status": status}}, "one_se": {"pick": "ebm"},
    }
    context, templates = journey._model_choice_picker(evidence)
    assert context["question"] == picker["question"]
    assert [(row["id"], row["label"], row["recommended"]) for row in context["choice_options"]] == [
        (row["id"], row["label"], row["rec"]) for row in picker["options"]
    ]
    assert context["cited_ids"] == list(evidence["comparison_ids"])
    assert templates["digest"] == [captured[1]["parts"][1]["text"].replace("is met", f"is {status.replace('_', ' ')}")]


def test_single_variant_and_rmse_follow_the_checked_evidence():
    context, templates = journey._model_choice_picker({
        "metric": "rmse", "comparison_ids": ("linear-comparison", "group-comparison"),
        "configurations": {"linear": [], "drop_group:Engine": []},
        "criterion": {"assessment": {"status": "not_met"}},
    })
    assert [option["label"] for option in context["choice_options"]] == [
        "The linear model", 'The variant · without the group "Engine"', "The mean baseline",
    ]
    assert "the root mean squared error (RMSE) and its paired interval" in templates["digest"][0]
    assert templates["digest"][0].endswith("The success criterion is not met on the development set.")
