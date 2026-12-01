"""The branch walk of the guided chat past Gate A (layer 1): the default path from the Preparation to the end, and every
branch that leaves it at the Variants, the Model choice and the Conclusion, through the guide's tools on the real CLI.

The synthetic Study reaches the Preparation pause through the CLI (`_parity_late_walk`), then the scripted guide walks on with
the read, answer, advance and number-check tools only. At the Variants it tries the sets the tools must refuse, one of them on
a copy where a variant was already run; at the Model choice the Study is copied once per model, and each copy is walked to the
end with that model adopted; at the Conclusion it is copied once per other conclusion. The final test is tried before its
Decision, through a closed modal, and again once it is open.
"""

import json

import pytest

from _parity_branch_walk import (
    CLOSED, GUIDE_SOURCE, PART_ORDER, branch, events, fork, fresh_study, masked, prefix, recorded, refusal_code, served,
    served_texts, twin_chat, unserialized,
)
from test_tabular_run import execute

from hypotrail.core import write_journal

MODEL_WORDS = "Yes, I adopt the linear model, because it is the simplest within one standard error of the best."
OPEN_WORDS = "Yes, I open the final test now, because my choices are fixed."
CONCLUSION_WORDS = "Yes, I adopt the linear model, because the criterion fixed in advance is met on the final test, with its limits."
DRAFT_VARIANTS = 'variants:["ridge_nested_cv","ebm"]'
THREE = 'variants:["ridge_stronger","ridge_weaker","hgb"]'
OTHER_MODELS = {
    "ridge_nested_cv": "You choose the ridge model whose penalty is chosen by nested cross-validation.",
    "ebm": "You choose the Explainable Boosting Machine.",
    "mean_baseline": "You keep the reference, which predicts the mean.",
}
OPEN_SENTENCE = "You open the final test once, for the model you chose and the criterion fixed in advance."
ADOPT_SENTENCE = "You adopt the model you chose, with the limits the final test shows."

VARIANT_PROBES = [
    {"name": "more than three variants", "tool": "answer", "input": {
        "option_id": "adopt", "value_id": 'variants:["ridge_nested_cv","ridge_stronger","ridge_weaker","hgb"]', "restatement": "You compare four variants.",
    }},
    {"name": "variants in another order than the declared one", "tool": "answer", "input": {
        "option_id": "adopt", "value_id": 'variants:["hgb","ridge_stronger"]', "restatement": "You compare two variants.",
    }},
    {"name": "a read of variants in another order", "tool": "read", "input": {"value": 'variants:["hgb","ridge_stronger"]'}},
    {"name": "a variant kind no Workload declares", "tool": "answer", "input": {
        "option_id": "adopt", "value_id": 'variants:["random_forest"]', "restatement": "You compare a random forest.",
    }},
]


@pytest.fixture(scope="module")
def walks(tmp_path_factory):
    walked = {}
    with pytest.MonkeyPatch.context() as patch:
        study = fresh_study(tmp_path_factory.mktemp("trunk"), patch)
        prefix(study, "08-preprocessing-pause")
        first = branch(study, {
            "preprocessing": {"probes": [
                {"name": "the default preparation without the guide's restatement", "tool": "answer", "input": {
                    "option_id": "adopt", "value_id": "default",
                }},
                {"name": "a restatement of the drafted preparation", "tool": "answer", "input": {
                    "option_id": "adopt", "restatement": "You apply a signed log to horsepower.",
                }},
            ]},
            "model_variant": {"values": [THREE, DRAFT_VARIANTS], "probes": VARIANT_PROBES, "halt": True},
        })
        # One kind already run in this revision leaves two slots: a set of three new kinds is over them.
        slots = fork(study, "slots")
        code, result, error = execute(slots, "ridge_weaker", sequence=json.loads(first["calls"][-1]["text"].split("\n", 1)[1])["write_sequence"])
        assert code == 0, (result, error)
        walked["slots"] = branch(slots, {"model_variant": {"look": False, "halt": True, "probes": [
            {"name": "a set over the variant slots left", "tool": "answer", "input": {
                "option_id": "adopt", "value_id": 'variants:["ridge_nested_cv","ridge_stronger","hgb"]', "restatement": "You compare three variants.",
            }},
        ]}}, first=False)
        second = branch(study, {"model_variant": {"look": False}}, stop="model_choice", first=False)
        models = {model: fork(study, f"model-{model}") for model in OTHER_MODELS}
        third = branch(study, {
            "model_choice": {"pick": "linear", "words": [MODEL_WORDS], "values": ["hgb"], "probes": [
                {"name": "a model the comparison does not offer", "tool": "answer", "input": {"option_id": "adopt", "value_id": "hgb"}},
            ]},
            "final_test": {"halt": True, "probes": [
                {"name": "the final test advanced before its Decision", "tool": "advance", "input": {}},
            ]},
        }, first=False)
        # The person closes the extension's modal: the final test stays sealed and nothing is recorded.
        closed = branch(study, {"final_test": {"look": False, "halt": True, "probes": [
            {"name": "the final test with its modal closed", "tool": "answer", "input": {"option_id": "adopt", "words": [OPEN_WORDS]}},
        ]}}, first=False, modal=None)
        fourth = branch(study, {"final_test": {"look": False, "words": [OPEN_WORDS]}}, stop="conclusion", first=False)
        conclusions = {value: fork(study, f"conclusion-{value}") for value in ("keep_baseline", "inconclusive")}
        last = branch(study, {"conclusion": {"pick": "adopt_model", "words": [CONCLUSION_WORDS], "probes": [
            {"name": "a second opening of the final test", "tool": "answer", "input": {
                "pause_id": "final_test", "option_id": "adopt", "words": [OPEN_WORDS],
            }},
            {"name": "an advance at the conclusion", "tool": "advance", "input": {}},
        ]}}, first=False)
        walked["trunk"] = (study, [first, second, third, closed, fourth, last])
        walked["models"] = {
            model: (copy, branch(copy, {
                "model_choice": {"look": False, "pick": model, "restatement": sentence},
                "final_test": {"look": False, "restatement": OPEN_SENTENCE},
                "conclusion": {"look": False, "pick": "keep_baseline" if model == "mean_baseline" else "adopt_model", "restatement": ADOPT_SENTENCE},
            }, first=False))
            for (model, copy), sentence in zip(models.items(), OTHER_MODELS.values())
        }
        walked["conclusions"] = {
            value: (copy, branch(copy, {"conclusion": {"look": False, "pick": value, "restatement": ADOPT_SENTENCE}}, first=False))
            for value, copy in conclusions.items()
        }
        yield walked


def _trunk_events(walks):
    """The trunk's events, a halted pause merged with the answer the next walk gave there."""
    merged = {}
    for walked in walks["trunk"][1]:
        for event in walked["events"]:
            previous = merged.get(event["step"], {})
            merged[event["step"]] = {**previous, **{key: value for key, value in event.items() if value is not None}}
            if not event["values"]:
                merged[event["step"]]["values"] = previous.get("values", [])
            merged[event["step"]]["probes"] = previous.get("probes", []) + event["probes"]
    return merged


def _calls(walks):
    return [call for walked in walks["trunk"][1] for call in walked["calls"]]


STEPS = ("preprocessing", "train_eda", "model_variant", "model_choice", "final_test", "conclusion")


def test_the_trunk_and_each_branch_reach_the_end_with_the_guide_tools_only(walks):
    study, walked = walks["trunk"]
    assert [each.get("error") for each in walked] == [None] * len(walked)
    assert walked[-1]["end"] is not None
    for family in ("models", "conclusions"):
        for name, (_, each) in walks[family].items():
            assert each.get("error") is None, (family, name, each.get("error"))
            assert each["end"] is not None, (family, name)
    assert walks["slots"].get("error") is None
    tools = {call["tool"] for call in _calls(walks)}
    assert tools <= {"hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_check_text"}


# --- (1) and (a): the pause and each value, read at `current` and with the step named -------------------------------------------


def test_every_offered_value_read_at_current_gives_its_adoption_pause(walks):
    verdicts = {}
    for step, event in _trunk_events(walks).items():
        for look in event.get("values", []):
            if look["value"] == "hgb":
                continue  # a model the comparison does not offer: refused below
            pause = look["current"].get("pause") or {}
            verdicts[(step, look["value"])] = (
                look["current"]["text"].split("\n")[-1][:120] if not look["current"]["ok"]
                else "adoption" if (pause.get("id"), pause.get("kind")) == (step, "decision") else "another pause"
            )
    assert len(verdicts) >= 15 and {key: verdict for key, verdict in verdicts.items() if verdict != "adoption"} == {}


# What the read with the step named gives instead of the pause at `current` (a defect this walk found; see the gate A walk).
NAMED_READ_DIFFERS = {
    "preprocessing": ["comparison_option", "digest", "explain", "position", "proposal", "quality_fold"],
    "train_eda": ["digest", "evidence", "explain", "panel_line"],
    "model_variant": ["digest", "position", "proposal", "then"],
    "final_test": "refused",
}


def test_the_pause_read_with_the_step_named_is_the_pause_at_current_but_for_the_listed_differences(walks):
    found = {}
    for step, event in _trunk_events(walks).items():
        if "named" not in event:
            continue
        if not event["named"]["ok"]:
            found[step] = "refused"
        elif not event["same"]:
            current, named = event["pause"], event["named"]["pause"]
            found[step] = sorted(key for key in set(current) | set(named) if current.get(key) != named.get(key))
        for look in event.get("values", []):
            if look["current"]["ok"] and look["named"]["ok"] and not look["same"]:
                current, named = look["current"]["pause"], look["named"]["pause"]
                found[f"{step} = {look['value']}"] = sorted(key for key in set(current) | set(named) if current.get(key) != named.get(key))
    assert found == NAMED_READ_DIFFERS


def test_each_step_offers_its_answers_and_records_nothing_for_explain_or_change(walks):
    merged = _trunk_events(walks)
    assert {step: (event["kind"], event["options"], event["choices"]) for step, event in merged.items()} == {
        "preprocessing": ("decision", ["adopt", "change", "explain"], ["default"]),
        "train_eda": ("action", ["continue", "explain"], []),
        "model_variant": ("decision", ["adopt", "change", "explain"], [
            "ridge_nested_cv", "ridge_stronger", "ridge_weaker", "drop_group:Engine", "drop_group:Body and performance",
            "drop_group:Model", "ebm", "hgb",
        ]),
        "model_choice": ("choice", ["linear", "ridge_nested_cv", "ebm", "mean_baseline"], ["linear", "ridge_nested_cv", "ebm", "mean_baseline"]),
        "final_test": ("decision", ["adopt", "change", "explain"], []),
        "conclusion": ("choice", ["adopt_model", "keep_baseline", "inconclusive"], ["adopt_model", "keep_baseline", "inconclusive"]),
    }
    for step, event in merged.items():
        if "explain" in event["options"]:
            assert event["explain"] == "Refused (OPTION_RECORDS_NOTHING): Show the explanation, then offer the pause again.", step
        if "change" in event["options"]:
            assert event["change"] == "Refused (OPTION_RECORDS_NOTHING): What do you want to change?", step


# --- the recorded Decisions -----------------------------------------------------------------------------------------------------


def _row(study, step):
    row = recorded(study, step)
    return (row["option_id"], row["words"]["texts"], row["words"]["channel"], row["source"], row["author"], row["words"]["authenticated"])


def test_the_trunk_records_the_persons_picks_and_typed_words(walks):
    study, _ = walks["trunk"]
    assert {step: _row(study, step) for step in STEPS} == {
        "preprocessing": ("draft", ["I adopt this decision"], "chat_choice", None, "human", False),
        "train_eda": ("continue", ["Let's continue"], "chat_choice", None, "human", False),
        "model_variant": (DRAFT_VARIANTS, ["I adopt this decision"], "chat_choice", None, "human", False),
        "model_choice": ("linear", [MODEL_WORDS], "chat_relayed", None, "human", False),
        "final_test": ("open", [OPEN_WORDS], "chat_relayed", None, "human", False),
        "conclusion": ("adopt_model", [CONCLUSION_WORDS], "chat_relayed", None, "human", False),
    }
    # The conclusion's text is recorded as the option (spec v2 §4.2).
    assert recorded(study, "conclusion")["option"].startswith("On the ")
    cards = {step: event.get("recorded", "") for step, event in _trunk_events(walks).items()}
    assert f'your words: "{MODEL_WORDS}" · restated · guided · typed in the chat, relayed, not authenticated' in cards["model_choice"]
    # The final test opened through the extension's own modal, once, when the person kept its button.
    modals = [each["modals"] for each in walks["trunk"][1] if each["modals"]]
    assert modals == [[["Open the final test once, for linear?", {"modal": True}, "Open the final test"]]] * 2


def test_each_other_model_leads_to_the_end_with_the_guides_restatement(walks):
    """D-636: "every model of step 12 leads to the end, and choosing the reference leaves the final test sealed"."""
    found = {}
    for model, (copy, walked) in walks["models"].items():
        choice = recorded(copy, "model_choice")
        steps = [event["step"] for event in walked["events"]]
        found[model] = (choice["option_id"], choice["source"], choice["question"], steps, recorded(copy, "conclusion")["option_id"])
    # The ridge model has no fixed old text: the guide restates it. The EBM and the reference keep the old engine's sentence.
    assert {model: (row[0], row[1], row[3], row[4]) for model, row in found.items()} == {
        "ridge_nested_cv": ("ridge_nested_cv", GUIDE_SOURCE, ["model_choice", "final_test", "conclusion"], "adopt_model"),
        "ebm": ("ebm", None, ["model_choice", "final_test", "conclusion"], "adopt_model"),
        "mean_baseline": ("mean_baseline", None, ["model_choice", "conclusion"], "keep_baseline"),
    }
    assert found["ridge_nested_cv"][2] == f"{OTHER_MODELS['ridge_nested_cv']}\n\n{CLOSED}"
    assert found["ebm"][2] == f"Choose the Explainable Boosting Machine.\n\n{CLOSED}"
    # Choosing the reference leaves the final test sealed: no Decision opens it.
    copy, _ = walks["models"]["mean_baseline"]
    assert [row for row in write_journal.entries(copy) if "final_test" in json.dumps(row)] == []


def test_keeping_the_reference_or_not_concluding_is_recorded_as_the_persons_conclusion(walks):
    found = {}
    for value, (copy, walked) in walks["conclusions"].items():
        row = recorded(copy, "conclusion")
        found[value] = (row["option_id"], row["words"]["texts"], row["words"]["channel"], row["author"])
    assert found == {value: (value, ["I adopt this decision"], "chat_choice", "human") for value in ("keep_baseline", "inconclusive")}


# --- (b) the refusals ------------------------------------------------------------------------------------------------------------


REFUSED = {
    "the default preparation without the guide's restatement": "RESTATEMENT_REQUIRED",
    "a restatement of the drafted preparation": "RESTATEMENT_NOT_ACCEPTED",
    "more than three variants": "OPTION_NOT_OFFERED",
    "variants in another order than the declared one": "OPTION_NOT_OFFERED",
    "a read of variants in another order": "INVALID_ARGUMENTS",
    "a variant kind no Workload declares": "OPTION_NOT_OFFERED",
    "a model the comparison does not offer": "OPTION_NOT_OFFERED",
    "the final test advanced before its Decision": "NOTHING_TO_ADVANCE",
    "the final test with its modal closed": "FINAL_TEST_NOT_CONFIRMED",
    "a second opening of the final test": "PAUSE_NOT_WAITING",
    "an advance at the conclusion": "NOTHING_TO_ADVANCE",
}


def test_each_refusal_names_its_code_and_writes_nothing(walks):
    probes = {probe["name"]: probe for event in _trunk_events(walks).values() for probe in event["probes"]}
    assert {name: refusal_code(probe["text"]) for name, probe in probes.items()} == REFUSED
    assert all(probe["after"] == probe["before"] for probe in probes.values())


def test_a_variant_set_over_the_slots_left_is_refused(walks):
    probe, = walks["slots"]["events"][0]["probes"]
    assert refusal_code(probe["text"]) == "INVALID_ARGUMENTS" and "limit" in probe["text"]
    assert probe["after"] == probe["before"]


# --- (c) the picker's message ------------------------------------------------------------------------------------------------------


OVER_150_WORDS = {"preprocessing", "model_variant"}


def test_each_pause_message_is_assembled_from_the_read_at_current_in_the_order_of_section_4_1(walks):
    messages = {}
    for step, event in _trunk_events(walks).items():
        messages[step] = (event["message"], event["kind"])
        if "pick" in event:
            assert event["pick"]["used"] == "current", (step, event["pick"]["current"]["text"][-200:])
            messages[f"{step} = {event['pick']['value']}"] = (event["pick"]["message"], "decision")
    for family in ("models", "conclusions"):
        for name, (_, walked) in walks[family].items():
            for event in walked["events"]:
                if "pick" in event:
                    assert event["pick"]["used"] == "current", (name, step)
                    messages[f"{name}: {event['step']} = {event['pick']['value']}"] = (event["pick"]["message"], "decision")
                else:
                    messages[f"{name}: {event['step']}"] = (event["message"], event["kind"])
    over = set()
    for label, (message, kind) in messages.items():
        names = [part["name"] for part in message["parts"]]
        assert names == sorted(names, key=PART_ORDER.index) and names[0] in ("panel_line", "position") and names[-1] == "question", (label, names)
        if kind == "decision":
            assert names[-2:] == ["block", "question"] and message["parts"][-1]["text"] == CLOSED, (label, names)
            assert message["parts"][-2]["text"].strip() != ">", label
        if message["words"] > 150:
            over.add(label)
    assert over == OVER_150_WORDS


# --- (e) the Debt of #476 to #480 on a text the twin has, as guards ---------------------------------------------------------------


def _twin_parts(screen):
    for turn in twin_chat(screen):
        if turn["t"] == "agent":
            yield from turn["parts"]


def _sentences(text):
    """The sentences and lines of a twin text long enough to be its own (six words or more)."""
    lines = unserialized(text).split("\n")
    units = [line.strip() for line in lines] if len(lines) > 1 else [unit.strip() for unit in lines[0].split(". ")]
    return [unit for unit in units if len(unit.split()) >= 6]


# Each Debt item: the twin's text no chat tool serves on this head. A guard turns red the day a tool serves any sentence of it:
# the item then leaves the Debt and the walk compares it.
DEBT = {
    "#478: the quality check's fold at step 8": lambda: [p["pre"] for p in _twin_parts("08-preprocessing") if "fold" in p],
    "#478: the panel lines between the analyses of step 9": lambda: [
        p["text"] for p in _twin_parts("09-train_eda") if "text" in p and p["text"].startswith("> 🧭 **Panel** · the path, Quality → ")
    ][:-1],
    "#478: \"No pause at this step\" at step 10": lambda: [
        p["text"] for p in _twin_parts("10-models") if "text" in p and p["text"].startswith("No pause at this step:")
    ],
    "#478: the end's \"What comes next\" text": lambda: [
        p["text"].split(" The chosen model")[0] for p in _twin_parts("15-done") if "text" in p and p["text"].startswith("What comes next:")
    ],
    "#478: the handoff pack's fold at the end": lambda: [p["pre"] for p in _twin_parts("15-done") if "fold" in p],
}


def test_each_debt_item_on_a_twin_text_is_still_not_served(walks):
    texts = served_texts(_calls(walks))
    found = {}
    for name, twin in DEBT.items():
        units = [unit for text in twin() for unit in _sentences(text)]
        assert units, name
        found[name] = [unit for unit in units if served(unit, texts)]
    assert found == {name: [] for name in DEBT}


def test_the_model_choices_explanation_states_the_cases_intended_use_as_the_twin_does(walks):
    """#479 listed the fallback "not stated by the case" here as Debt; the twin's sentence is served on this head."""
    twin = "The intended use is: Exercise: estimate a future model fuel efficiency from technical characteristics."
    explain = "".join(segment["text"] for segment in _trunk_events(walks)["model_choice"]["pick"]["current"]["pause"]["explain"])
    assert twin in explain and "not stated by the case" not in explain


def test_the_conclusions_explanation_is_still_not_served_at_its_adoption_picker(walks):
    """#478 Debt: the adoption read with a picked conclusion carries no `explain`; the twin shows its explanation there."""
    event = _trunk_events(walks)["conclusion"]
    assert event["pick"]["current"]["pause"]["explain"] in ([], None)
    twin = next(
        turn for turn in twin_chat("14-conclusion")
        if turn["t"] == "picker" and turn["kind"] == "decision" and turn.get("explain")
    )
    assert masked(unserialized(twin["explain"][0]["text"])).startswith("**Confirmed decision**")


def test_a_debt_guard_catches_its_twin_text_once_a_tool_serves_it():
    """Each guard reads the twin's own text: served in a tool's JSON answer, as segments or a plain string, it is found."""
    for name, twin in DEBT.items():
        unit = next(unit for text in twin() for unit in _sentences(text))
        half = len(unit) // 2
        planted = [{"text": "Write sequence 3. 0 to handle.\n" + json.dumps({"pause": {"explain": [{"text": unit[:half]}, {"text": unit[half:]}]}})}]
        assert served(unit, served_texts(planted)), name
        assert not served(unit, served_texts([{"text": unit[:half]}])), name
