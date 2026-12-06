"""The branch walk of the guided chat at the Model choice (layer 1): each model other than the linear one, adopted, to the end.

The synthetic Study reaches the Model choice through the CLI (`_parity_late_walk`) and is copied once per model. On each copy the
scripted guide picks the model, opens the final test when there is one to open, and adopts the conclusion, through the guide's
tools only; the planned fits between two pauses run through the CLI. The linear model is the trunk's
(`test_parity_branch_trunk.py`).
"""

import pytest
from _parity_branch_walk import CLOSED, GUIDE_SOURCE, answered_walk, fork, fresh_study, message_findings, prefix, recorded

from hypotrail.core import write_journal

OTHER_MODELS = {
    "ridge_nested_cv": "You choose the ridge model whose penalty is chosen by nested cross-validation.",
    "ebm": "You choose the Explainable Boosting Machine.",
    "mean_baseline": "You keep the reference, which predicts the mean.",
}
OPEN_SENTENCE = "You open the final test once, for the model you chose and the criterion fixed in advance."
ADOPT_SENTENCE = "You adopt the model you chose, with the limits the final test shows."


@pytest.fixture(scope="module")
def walks(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        study = fresh_study(tmp_path_factory.mktemp("models"), patch)
        prefix(study, "14-model_choice-pause")
        copies = {"ridge_nested_cv": study, **{model: fork(study, f"model-{model}") for model in ("ebm", "mean_baseline")}}
        yield {
            model: (copy, answered_walk(copy, {
                "model_choice": {"look": False, "pick": model, "restatement": OTHER_MODELS[model]},
                "final_test": {"look": False, "restatement": OPEN_SENTENCE},
                "conclusion": {
                    "look": False, "pick": "keep_baseline" if model == "mean_baseline" else "adopt_model", "restatement": ADOPT_SENTENCE,
                },
            }, first=False))
            for model, copy in copies.items()
        }


def test_each_other_model_leads_to_the_end_with_the_guide_tools_only(walks):
    for model, (_, walked) in walks.items():
        assert walked.get("error") is None, (model, walked.get("error"))
        assert walked["end"] is not None, model
        assert {call["tool"] for call in walked["calls"]} <= {
            "hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_check_text",
        }


def test_each_other_model_is_recorded_with_its_restatement(walks):
    """D-636 on chadlis/hypotrail#75: "every model of step 12 leads to the end, and choosing the reference leaves the final test sealed"."""
    found = {}
    for model, (copy, walked) in walks.items():
        choice = recorded(copy, "model_choice")
        steps = [event["step"] for event in walked["events"]]
        found[model] = (choice["option_id"], choice["source"], steps, recorded(copy, "conclusion")["option_id"])
    # The ridge model has no fixed old text: the guide restates it. The EBM and the reference keep the old engine's sentence.
    assert found == {
        "ridge_nested_cv": ("ridge_nested_cv", GUIDE_SOURCE, ["model_choice", "final_test", "conclusion"], "adopt_model"),
        "ebm": ("ebm", None, ["model_choice", "final_test", "conclusion"], "adopt_model"),
        "mean_baseline": ("mean_baseline", None, ["model_choice", "conclusion"], "keep_baseline"),
    }
    assert recorded(walks["ridge_nested_cv"][0], "model_choice")["question"] == f"{OTHER_MODELS['ridge_nested_cv']}\n\n{CLOSED}"
    assert recorded(walks["ebm"][0], "model_choice")["question"] == f"Choose the Explainable Boosting Machine.\n\n{CLOSED}"
    # Choosing the reference leaves the final test sealed: no Decision opens it, and the extension asks no opening, only the modals
    # of Model choice and Conclusion.
    copy, walked = walks["mean_baseline"]
    assert [row for row in write_journal.entries(copy) if "final_test" in str(row)] == [] and _modals(walked) == [
        ["Record your Decision at Step 12/14 · Model choice?", True, "Record"],
        ["Record your Decision at Step 14/14 · Conclusion?", True, "Record"],
    ]
    for model in ("ridge_nested_cv", "ebm"):
        assert _modals(walks[model][1]) == [
            ["Record your Decision at Step 12/14 · Model choice?", True, "Record"],
            [f"Open the final test once, for {model}?", True, "Open the final test"],
            ["Record your Decision at Step 14/14 · Conclusion?", True, "Record"],
        ]
        assert walks[model][1]["modals"][1] == [f"Open the final test once, for {model}?", {"modal": True}, "Open the final test"]


def _modals(walked):
    """Every modal the walk showed, in order: its message, whether it is modal, and its button."""
    return [[message, shown["modal"], button] for message, shown, button in walked["modals"]]


# The pause messages whose read gives no position line: #504 item 1, pinned (a pick is read through the read with the step
# named). The full messages over spec v2 §4.3's "at most 150 words" use an interim reading, pending owner review.
# D-643 on chadlis/hypotrail#75 (comment 7326443261) applies the bound to the guide's own words. `message_findings`
# keeps those words within 150, and the engine's relayed texts stay whole.
LISTED = {"over_150_words": set(), "no_position": set()}


def test_each_pause_message_is_assembled_from_the_read_at_current_in_the_order_of_section_4_1(walks):
    messages = []
    for model, (_, walked) in walks.items():
        for event in walked["events"]:
            messages.append((f"{model}: {event['step']}", event["message"], event["kind"]))
            if event.get("pick"):
                assert event["pick"]["used"] == "current", (model, event["step"])
                messages.append((f"{model}: {event['step']} = {event['pick']['value']}", event["pick"]["message"], "decision"))
    assert message_findings(messages) == LISTED


# Keep the historical name required by the frozen test manifest.
def test_the_final_test_of_a_model_other_than_the_linear_one_has_no_recommendation_and_asks_the_guides_restatement(walks):
    """#504 item 3: the recommendation is independent of who supplies the opening restatement."""
    expected = (
        "Recommended: This is the configuration you chose; the holdout (final test) measures it once. It holds 40 rows."
    )
    for model in ("ridge_nested_cv", "ebm"):
        pause = next(event["pause"] for event in walks[model][1]["events"] if event["step"] == "final_test")
        digest = "".join(segment["text"] for segment in pause["digest"])
        assert digest.count("Recommended:") == 1 and digest.endswith(expected), model
        assert pause.get("restatement_by") == "guide", model
