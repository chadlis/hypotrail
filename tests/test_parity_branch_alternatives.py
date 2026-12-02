"""The branch walk of the guided chat on its alternatives (layer 1), from step 1 to the end, through the guide's tools.

One synthetic Study takes, at each pause, the alternative "Change something" or a choice offers instead of the proposal: the
person's own prediction moment, acceleration kept, the RMSE, a 20 % criterion, the default preparation, a set of three
variants composed by the person, another model than the linear one, the final test opened for it, and its adoption concluded
in the guide's words. Each value without a fixed old text is restated by the guide and recorded as decision A says (D-636 on chadlis/hypotrail#75).
Steps 1 to 6 are looked at closely by `test_parity_branch_gate_a.py`, the final test and the conclusion by the trunk; this walk
looks at the pauses from the Preparation to the Model choice. The planned work between two pauses runs through the CLI.
"""

import pytest
from _parity_branch_walk import (
    answered_walk,
    CLOSED,
    GUIDE_SOURCE,
    fresh_study,
    message_findings,
    recorded,
)

MOMENT = "When the technical characteristics are fixed, before the fuel efficiency is measured."
THREE = 'variants:["ridge_stronger","ridge_weaker","hgb"]'
SENTENCES = {
    "feature_availability": "You keep acceleration as a model input, with the other variables.",
    "preprocessing": "You keep the default preparation, with no transformation of any column.",
    "model_variant": "You compare a stronger penalty, a weaker penalty and gradient boosting with the linear model.",
    "model_choice": "You choose gradient boosting.",
    "final_test": "You open the final test once, for gradient boosting and the criterion fixed in advance.",
    "conclusion": "You adopt gradient boosting, with the limits the final test shows.",
}
MOVES = {
    "discover_data": {"look": False},
    "prediction_time": {"look": False, "moment": MOMENT},
    "feature_availability": {"look": False, "pick": 'keep:["acceleration"]', "restatement": SENTENCES["feature_availability"]},
    "split": {"look": False},
    "error_metric": {"look": False, "pick": "rmse"},
    "success_criterion": {"look": False, "pick": "0.2"},
    "preprocessing": {"pick": "default", "restatement": SENTENCES["preprocessing"]},
    "model_variant": {"pick": THREE, "restatement": SENTENCES["model_variant"]},
    "model_choice": {"pick": "hgb", "restatement": SENTENCES["model_choice"]},
    "final_test": {"look": False, "restatement": SENTENCES["final_test"]},
    "conclusion": {"look": False, "pick": "adopt_model", "restatement": SENTENCES["conclusion"]},
}


@pytest.fixture(scope="module")
def walked(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        study = fresh_study(tmp_path_factory.mktemp("alternatives"), patch)
        yield study, answered_walk(study, MOVES)


def test_the_alternatives_reach_the_end_with_the_guide_tools_only(walked):
    _, walk = walked
    assert walk.get("error") is None, walk.get("error")
    assert walk["end"] is not None
    assert [event["step"] for event in walk["events"]] == [
        "discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion",
        "preprocessing", "train_eda", "model_variant", "model_choice", "final_test", "conclusion",
    ]
    assert {call["tool"] for call in walk["calls"]} <= {
        "hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_check_text",
    }


def test_the_models_compared_are_the_variants_the_person_composed(walked):
    _, walk = walked
    choice = next(event for event in walk["events"] if event["step"] == "model_choice")
    assert choice["choices"] == ["linear", "ridge_stronger", "ridge_weaker", "hgb", "mean_baseline"]


def test_every_value_read_at_current_gives_its_adoption_pause(walked):
    _, walk = walked
    verdicts = {}
    for event in walk["events"]:
        for look in [*event["values"], *([event["pick"]] if event.get("pick", {}).get("value") else [])]:
            pause = look["current"].get("pause") or {}
            verdicts[(event["step"], look["value"])] = (
                look["current"]["text"].split("\n")[-1][:120] if not look["current"]["ok"]
                else "adoption" if (pause.get("id"), pause.get("kind")) == (event["step"], "decision") else "another pause"
            )
    assert len(verdicts) >= 15 and {key: verdict for key, verdict in verdicts.items() if verdict != "adoption"} == {}


def test_each_value_is_recorded_as_decision_a_says(walked):
    study, _ = walked
    found = {}
    for step in ("prediction_time", "feature_availability", "error_metric", "success_criterion", "preprocessing",
                 "model_variant", "model_choice", "final_test", "conclusion"):
        row = recorded(study, step)
        found[step] = (row["option_id"], row["source"], row["question"].split("\n\n")[0], row["words"]["texts"], row["words"]["channel"])
    picked = (["I adopt this decision"], "chat_choice")
    assert {step: value[:2] for step, value in found.items()} == {
        "prediction_time": ("declared", None), "feature_availability": ('keep:["acceleration"]', GUIDE_SOURCE),
        "error_metric": ("rmse", None), "success_criterion": ("rmse_reduction:0.2", None), "preprocessing": ("default", GUIDE_SOURCE),
        "model_variant": (THREE, GUIDE_SOURCE), "model_choice": ("hgb", GUIDE_SOURCE), "final_test": ("open", GUIDE_SOURCE),
        "conclusion": ("adopt_model", GUIDE_SOURCE),
    }
    # The guide's sentence is the restatement of the question, never the person's words.
    for step, sentence in SENTENCES.items():
        assert found[step][2:] == (sentence, *picked), step
        assert recorded(study, step)["question"] == f"{sentence}\n\n{CLOSED}", step
    assert found["prediction_time"][2:] == (MOMENT, *picked)
    # At the conclusion the guide's sentence is also the conclusion's text (spec v2 §4.2, decision A).
    assert recorded(study, "conclusion")["option"] == SENTENCES["conclusion"]
    assert recorded(study, "prediction_time")["option"] == MOMENT


def test_the_guide_checks_each_of_its_sentences_for_figures(walked):
    _, walk = walked
    checks = {event["step"]: event.get("check") for event in walk["events"] if event["step"] in SENTENCES}
    assert checks == {step: '{"findings":[]}' for step in SENTENCES}


# The pause messages whose read gives no position line: #504 item 1, pinned (a pick is read through the read with the step
# named). And the whole messages over spec v2 §4.3's "at most 150 words", which are not a defect: by the reading recorded on
# chadlis/hypotrail#75 (comment 7326443261, D-643), the bound covers the guide's own words, which `message_findings` keeps
# within 150, and the engine's texts it relays are not shortened.
LISTED = {
    "over_150_words": {"success_criterion", "model_variant"},
    "no_position": {
        'feature_availability = keep:["acceleration"]', "error_metric = rmse", "preprocessing = default", f"model_variant = {THREE}",
    },
}


def test_each_pause_message_is_assembled_from_the_read_at_current_in_the_order_of_section_4_1(walked):
    _, walk = walked
    messages, unassembled = [], []
    for event in walk["events"]:
        messages.append((event["step"], event["message"], event["kind"]))
        if event.get("pick"):
            if event["pick"]["used"] != "current":
                unassembled.append(event["step"])
                continue
            messages.append((f"{event['step']} = {event['pick']['value'] or 'the moment'}", event["pick"]["message"], "decision"))
    assert unassembled == []
    assert message_findings(messages) == LISTED
