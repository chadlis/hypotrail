"""The first Model choice picker uses checked Development evidence."""

import json
from pathlib import Path

import pytest

from hypotrail.ml.tabular import journey
from hypotrail.core import journey as guide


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
    summary, outcome = captured[1]["parts"][1]["text"].split(" The success criterion")
    status_words = {"met": "met", "not_met": "not met", "uncertain": "uncertain (its confidence interval includes 0)"}
    if status in status_words:
        summary += " The success criterion" + outcome.replace("is met", f"is {status_words[status]}")
    assert templates["digest"] == [summary]


def test_single_variant_and_rmse_keep_the_original_regression_summary():
    context, templates = journey._model_choice_picker({
        "metric": "rmse", "comparison_ids": ("linear-comparison", "group-comparison"),
        "configurations": {"linear": [], "drop_group:Engine": []},
        "criterion": {"assessment": {"status": "not_met"}},
    })
    assert [option["label"] for option in context["choice_options"]] == [
        "The linear model", 'The variant · without the group "Engine"', "The mean baseline",
    ]
    assert "the mean absolute error (MAE) and its paired interval" in templates["digest"][0]
    assert templates["digest"][0].endswith("The success criterion is not met on the development set.")


@pytest.mark.parametrize("objective", ["Test a synthetic prediction.", "Aim for {target_error}.", "Predict within 3 units."])
def test_model_choice_explanation_cites_the_checked_comparison(objective):
    checked = {"verified_comparison": {
        "comparison_id": "synthetic-comparison",
        "tabular": {
            "models": {"control": {"mae": 7.25}, "candidate": {"mae": 3.75, "mean_residual": 0.25}},
            "differences": {"mae": {"point": -3.50, "low": -4.0, "high": -3.0}},
        },
    }}
    declaration = {
        "target_unit": "mpg", "brief": {"objective": objective},
    }
    templates, facts, resolver = journey._model_choice_explanation(checked, declaration, workload_id="synthetic")
    explanation = guide.enrich({}, {"explain": templates}, resolver, facts=facts)["explain"]
    cited = [part for part in explanation if "record_id" in part]
    assert [(part["path"], part["text"]) for part in cited] == [
        ("tabular.models.candidate.mae", "3.75"),
        ("tabular.models.control.mae", "7.25"),
        ("tabular.differences.mae.point", "-3.50"),
        ("tabular.differences.mae.low", "-4.00"),
        ("tabular.differences.mae.high", "-3.00"),
        ("tabular.models.candidate.mean_residual", "0.25"),
    ]
    assert {part["record_id"] for part in cited} == {"synthetic-comparison"}
    text = "".join(part["text"] for part in explanation)
    assert ("The intended use is: " in text) == (objective == "Test a synthetic prediction.")
    assert "{target_error}" not in text and "Predict within 3 units" not in text
    assert text.endswith("Changing the model choice reuses the stored predictions and the evaluation; nothing is refitted.")
