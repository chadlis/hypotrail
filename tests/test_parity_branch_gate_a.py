"""The branch walk of the guided chat at Gate A, steps 1 to 6 (layer 1), through the guide's tools on the real CLI.

Two walks of a fresh synthetic Study reach the Preparation pause: one adopts every proposal, the other takes every alternative
"Change something" offers (the person's own prediction moment, acceleration kept, the RMSE, a 5 % criterion), with the
refusals the tools must give on the way. At each pause the scripted guide reads the pause at `current` and with the step named,
reads every offered value both ways, tries "Explain first" and "Change something", and assembles the picker's message of spec
v2 §4.1. The other branches, past step 6, are walked by `test_parity_branch_trunk.py` and `test_parity_branch_alternatives.py`.
"""

import json

import pytest
from _parity_branch_walk import (
    CLOSED,
    GUIDE_SOURCE,
    branch,
    fresh_study,
    masked,
    message_findings,
    recorded,
    refusal_code,
    served_texts,
    twin_chat,
    unserved,
)
from _study_helpers import run_json

from hypotrail.core import write_journal

MOMENT = '  "When the technical characteristics are fixed, before the fuel efficiency is measured."  '
RESTATED_MOMENT = "When the technical characteristics are fixed, before the fuel efficiency is measured."
MOMENT_ADOPTED = "Yes, that is the moment."
KEEP_ACCELERATION = 'keep:["acceleration"]'
KEEP_SENTENCE = "You keep acceleration as a model input, with the other variables."

# The alternatives branch: the person's reply at each pause, and the calls the tools must refuse there.
ALTERNATIVES = {
    "prediction_time": {
        "moment": MOMENT, "words": [MOMENT_ADOPTED],
        "probes": [
            {"name": "a fragment of the moment", "tool": "answer", "input": {
                "option_id": "adopt", "moment_message": MOMENT, "restatement": "When the technical characteristics are fixed",
            }},
            {"name": "the moment typed again as the adoption", "tool": "answer", "input": {
                "option_id": "adopt", "moment_message": MOMENT, "restatement": RESTATED_MOMENT, "words": [MOMENT],
            }},
            {"name": "a restatement at a pause with a fixed text", "tool": "answer", "input": {
                "option_id": "adopt", "restatement": "You predict when the car is designed.",
            }},
        ],
    },
    "feature_availability": {
        "pick": KEEP_ACCELERATION, "restatement": KEEP_SENTENCE, "halt": True,
        "probes": [
            {"name": "no restatement where the guide's is required", "tool": "answer", "input": {
                "option_id": "adopt", "value_id": KEEP_ACCELERATION,
            }},
            {"name": "an invented value", "tool": "answer", "input": {"option_id": "adopt", "value_id": "keep:[\"mpg\"]"}},
        ],
    },
    "error_metric": {
        "pick": "rmse",
        "probes": [
            {"name": "a value no pause offers", "tool": "answer", "input": {"option_id": "adopt", "value_id": "mape"}},
            {"name": "a read with a value no pause offers", "tool": "read", "input": {"value": "mape"}},
            {"name": "the engine's restatement given again by the guide", "tool": "answer", "input": {
                "option_id": "adopt", "value_id": "rmse", "restatement": "You measure the error with the RMSE.",
            }},
        ],
    },
    "success_criterion": {
        "pick": "0.05",
        "probes": [
            {"name": "a share the choice does not offer", "tool": "answer", "input": {"option_id": "adopt", "value_id": "0.3"}},
            {"name": "the choice adopted before a pick", "tool": "answer", "input": {"option_id": "adopt"}},
        ],
    },
}
DEFAULTS = {"success_criterion": {"pick": "0.1"}}


@pytest.fixture(scope="module")
def walks(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        default = fresh_study(tmp_path_factory.mktemp("gate-a-default"), patch)
        walked = {"default": (default, branch(default, DEFAULTS, stop="preprocessing"))}
        other = fresh_study(tmp_path_factory.mktemp("gate-a-alternatives"), patch)
        halted = branch(other, ALTERNATIVES)
        # `decide` cannot say who wrote a restatement: a value the guide restates is refused there (owner decision "A", D-636 on chadlis/hypotrail#75).
        read = json.loads(halted["calls"][-1]["text"].split("\n", 1)[1])
        before = write_journal.entries(other)
        denied = run_json(
            "decide", "--study", other, "--author", "human", "--question-id", "journey:feature_availability",
            "--option-id", KEEP_ACCELERATION, "--question", f"{KEEP_SENTENCE}\n\n{CLOSED}", "--option", "I adopt this decision",
            "--words", "I adopt this decision", "--channel", "chat_choice",
            "--read-sequence", read["write_sequence"], "--request-id", "synthetic-decide-guide-value",
            *(argument for cited in read["pause"]["cited_ids"] for argument in ("--artifact", cited)),
        )
        unchanged = write_journal.entries(other) == before
        moves = {**ALTERNATIVES, "feature_availability": {**ALTERNATIVES["feature_availability"], "halt": False, "look": False, "probes": []}}
        moves.pop("prediction_time")
        rest = branch(other, moves, stop="preprocessing", first=False)
        # The halted pause's looks and probes, then the answer the second walk gave there.
        answered = {key: rest["events"][0][key] for key in ("pick", "check", "answer", "recorded", "advances") if key in rest["events"][0]}
        merged = [*halted["events"][:-1], {**halted["events"][-1], **answered}, *rest["events"][1:]]
        walked["alternatives"] = (other, {**rest, "events": merged, "calls": halted["calls"] + rest["calls"]})
        walked["decide"] = (denied, unchanged, rest["events"][0])
        yield walked


GATE_A = ("discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion")


def test_both_walks_reach_the_preparation_with_the_guide_tools_only(walks):
    for name in ("default", "alternatives"):
        _, walked = walks[name]
        assert walked.get("error") is None, (name, walked.get("error"))
        assert walked["stopped"] == "preprocessing", name
        assert [event["step"] for event in walked["events"]] == list(GATE_A), name
        assert {call["tool"] for call in walked["calls"]} <= {
            "hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_check_text",
        }


# --- a pick read at `current` ------------------------------------------------------------------------------------------------


def test_every_offered_value_read_at_current_gives_its_adoption_pause(walks):
    """Spec v2 §4.1: "A pick records nothing: the guide reads the pause again with the picked value"; the guide reads at `current`."""
    verdicts = {}
    for name in ("default", "alternatives"):
        for event in walks[name][1]["events"]:
            for look in event["values"]:
                pause = look["current"].get("pause") or {}
                verdicts[(name, event["step"], look["value"])] = (
                    look["current"]["text"].split("\n")[-1][:120] if not look["current"]["ok"]
                    else "adoption" if (pause.get("id"), pause.get("kind")) == (event["step"], "decision")
                    and str((pause.get("value") or {}).get("id", "")).endswith(look["value"]) else "another pause"
                )
    assert verdicts and {key: verdict for key, verdict in verdicts.items() if verdict != "adoption"} == {}


# --- the pause, read both ways, and every answer it offers ---------------------------------------------------------------------


# #504 item 1, pinned: what the read with the step named gives instead of the pause at `current`. The named read leaves out
# the pause's texts, counts the completed steps from one, or refuses a step that waits. The fix of #504 item 1 empties it.
NAMED_READ_DIFFERS = {
    "discover_data": ["position"],
    "prediction_time": "refused",
    "feature_availability": ["digest", "explain", "position", "proposal", "then"],
    "split": "refused",
    "error_metric": ["digest", "position", "proposal"],
    "success_criterion": ["digest", "explain", "position", "recommended"],
    **{f"success_criterion = {share}": ["explain", "position", "proposal"] for share in ("0.05", "0.1", "0.2")},
}


def test_the_pause_read_with_the_step_named_is_the_pause_at_current_but_for_the_listed_differences(walks):
    for name in ("default", "alternatives"):
        found = {}
        for event in walks[name][1]["events"]:
            if event["same"]:
                continue
            if not event["named"]["ok"]:
                found[event["step"]] = "refused"
                continue
            current, named = event["pause"], event["named"]["pause"]
            found[event["step"]] = sorted(key for key in set(current) | set(named) if current.get(key) != named.get(key))
        for event in walks[name][1]["events"]:
            for look in event["values"]:
                if look["current"]["ok"] and not look["same"]:
                    current, named = look["current"]["pause"], look["named"]["pause"]
                    found[f"{event['step']} = {look['value']}"] = sorted(
                        key for key in set(current) | set(named) if current.get(key) != named.get(key)
                    )
        assert found == NAMED_READ_DIFFERS, name


def test_explain_first_and_change_something_record_nothing_and_say_what_the_guide_does_next(walks):
    for name in ("default", "alternatives"):
        study, walked = walks[name]
        for event in walked["events"]:
            if "explain" in event["options"]:
                assert event["explain"] == "Refused (OPTION_RECORDS_NOTHING): Show the explanation, then offer the pause again."
            if "change" in event["options"]:
                assert event["change"] == "Refused (OPTION_RECORDS_NOTHING): What do you want to change?"
            assert event["options"] == (
                ["continue", "explain"] if event["kind"] == "action"
                else event["choices"] if event["kind"] == "choice" else ["adopt", "change", "explain"]
            ), event["step"]
        # One Decision per step answered, and nothing from the probes.
        assert sum(1 for step in GATE_A if recorded(study, step)) == len(GATE_A)


def test_each_step_offers_the_alternatives_change_something_names(walks):
    offered = {event["step"]: event["choices"] for event in walks["default"][1]["events"]}
    assert offered == {
        "discover_data": [], "prediction_time": [], "feature_availability": [KEEP_ACCELERATION], "split": [],
        "error_metric": ["rmse"], "success_criterion": ["0.05", "0.1", "0.2"],
    }
    # The split has no alternative in the chat: the guide relays its note (spec v2 §4.1).
    split = next(event for event in walks["default"][1]["events"] if event["step"] == "split")
    assert split["pause"]["change_note"]


def _decision(study, step):
    row = recorded(study, step)
    return {key: row[key] for key in ("option", "option_id", "source")} | {
        "texts": row["words"]["texts"], "channel": row["words"]["channel"], "author": row["author"],
        "authenticated": row["words"]["authenticated"], "question": row["question"],
    }


def test_the_default_walk_records_each_proposal_with_the_label_picked(walks):
    study, walked = walks["default"]
    rows = {step: _decision(study, step) for step in GATE_A}
    assert {step: (row["option_id"], row["texts"], row["channel"], row["source"]) for step, row in rows.items()} == {
        "discover_data": ("continue", ["Let's continue"], "chat_choice", None),
        "prediction_time": ("declared", ["I adopt this decision"], "chat_choice", None),
        "feature_availability": ("keep:[]", ["I adopt this decision"], "chat_choice", None),
        "split": ("declared", ["I adopt this decision"], "chat_choice", None),
        "error_metric": ("mae", ["I adopt this decision"], "chat_choice", None),
        "success_criterion": ("mae_reduction:0.1", ["I adopt this decision"], "chat_choice", None),
    }
    assert all(row["author"] == "human" and row["authenticated"] is False for row in rows.values())
    cards = {event["step"]: event["recorded"] for event in walked["events"]}
    assert all(" · endorsed · guided · picked in the chat, relayed, not authenticated" in card for card in cards.values())


def test_the_alternatives_walk_records_the_persons_moment_and_the_guides_restatement_as_decision_a_says(walks):
    study, walked = walks["alternatives"]
    moment = _decision(study, "prediction_time")
    # The moment the person restated is the option and the restatement of the question; their typed adoption is the words.
    assert (moment["option"], moment["option_id"], moment["source"]) == (RESTATED_MOMENT, "declared", None)
    assert (moment["texts"], moment["channel"]) == ([MOMENT_ADOPTED], "chat_relayed")
    assert moment["question"] == f"{RESTATED_MOMENT}\n\n{CLOSED}"
    kept = _decision(study, "feature_availability")
    # Decision A (D-636 on chadlis/hypotrail#75): the guide's sentence is the restatement, its source says so, and the person's words stay theirs.
    assert (kept["option_id"], kept["source"], kept["texts"], kept["channel"]) == (
        KEEP_ACCELERATION, GUIDE_SOURCE, ["I adopt this decision"], "chat_choice",
    )
    assert kept["question"] == f"{KEEP_SENTENCE}\n\n{CLOSED}"
    measure, criterion = _decision(study, "error_metric"), _decision(study, "success_criterion")
    assert (measure["option_id"], measure["source"]) == ("rmse", None)
    assert (criterion["option_id"], criterion["source"]) == ("rmse_reduction:0.05", None)
    cards = {event["step"]: event["recorded"] for event in walked["events"]}
    assert f' · {RESTATED_MOMENT} · your words: "{MOMENT_ADOPTED}" · endorsed · guided · typed in the chat, relayed' in cards["prediction_time"]
    assert f' · {KEEP_SENTENCE} · your words: "I adopt this decision" · endorsed · guided · picked' in cards["feature_availability"]
    # The guide checks its own sentence for figures before it shows it (guide §2).
    assert next(event for event in walked["events"] if event["step"] == "feature_availability")["check"] == '{"findings":[]}'


# --- the refusals ------------------------------------------------------------------------------------------------------------


REFUSED = {
    "a fragment of the moment": "RESTATEMENT_NOT_ACCEPTED",
    "the moment typed again as the adoption": "RESTATEMENT_NOT_ACCEPTED",
    "a restatement at a pause with a fixed text": "RESTATEMENT_NOT_ACCEPTED",
    "no restatement where the guide's is required": "RESTATEMENT_REQUIRED",
    "an invented value": "OPTION_NOT_OFFERED",
    "a value no pause offers": "OPTION_NOT_OFFERED",
    "a read with a value no pause offers": "INVALID_ARGUMENTS",
    "the engine's restatement given again by the guide": "RESTATEMENT_NOT_ACCEPTED",
    "a share the choice does not offer": "OPTION_NOT_OFFERED",
    "the choice adopted before a pick": "OPTION_NOT_OFFERED",
}


def test_each_refusal_names_its_code_and_writes_nothing(walks):
    _, walked = walks["alternatives"]
    probes = {probe["name"]: probe for event in walked["events"] for probe in event["probes"]}
    assert {name: refusal_code(probe["text"]) for name, probe in probes.items()} == REFUSED
    assert all(probe["after"] == probe["before"] for probe in probes.values())


def test_decide_refuses_a_value_the_guide_restates(walks):
    (code, denied, _), unchanged, _ = walks["decide"]
    assert code == 2 and denied["error"]["code"] == "INVALID_ARGUMENTS", denied
    assert "journey answer --restatement" in denied["error"]["message"]
    assert unchanged


# --- the picker's message ------------------------------------------------------------------------------------------------------


# The pause messages whose read gives no position line: #504 item 1, pinned (a pick is read through the read with the step
# named). And the whole messages over spec v2 §4.3's "at most 150 words", which are not a defect: by the reading recorded on
# chadlis/hypotrail#75 (comment 7326443261, D-643), the bound covers the guide's own words, which `message_findings` keeps
# within 150, and the engine's texts it relays are not shortened.
LISTED = {
    "over_150_words": {"default: success_criterion", "alternatives: success_criterion"},
    "no_position": {'alternatives: feature_availability = keep:["acceleration"]', "alternatives: error_metric = rmse"},
}


def test_each_pause_message_is_assembled_from_the_read_at_current_in_the_order_of_section_4_1(walks):
    messages, unassembled = [], []
    for name in ("default", "alternatives"):
        for event in walks[name][1]["events"]:
            messages.append((f"{name}: {event['step']}", event["message"], event["kind"]))
            pick = event.get("pick")
            if pick is None or not pick["value"]:
                continue
            if pick["used"] != "current":
                # The guide reads a pick at `current`: a pick it cannot read there leaves it no message to assemble.
                unassembled.append((name, event["step"], pick["value"]))
                continue
            messages.append((f"{name}: {event['step']} = {pick['value']}", pick["message"], "decision"))
    assert unassembled == []
    assert message_findings(messages) == LISTED


def test_the_first_message_holds_the_twins_plan_and_step_zero_digest_above_the_data_card_question(walks):
    twin = [part["text"] for turn in twin_chat("01-discover_data") if turn["t"] == "agent" for part in turn["parts"] if "text" in part]
    recap, digest = twin
    first = walks["default"][1]["events"][0]["message"]
    assert [part["name"] for part in first["parts"]] == ["position", "digest", "question"]
    assert [masked(part["text"]) for part in first["parts"][:2]] == [masked(recap), masked(digest)]


# --- no twin item of steps 1 to 6 left out --------------------------------------------------------------------------


# The twin's items of steps 1 to 6 that a chat tool does not serve whole on this head: why, and each line left out, by its exact text.
# A line that is not listed here and that no tool serves fails the test, and so does a listed line that a tool serves.
GATE_A_LEFT_OUT = {
    ("01-discover_data", "fold: The data card as returned by the engine (the agent sum"): {
        # #503 serves the card from the frozen Workload alone; what it lacks against the twin is the Pending row G-18 of
        # docs/parity/table.md: the descriptions and `fr:` lines, the counts, examples and sample, the "Outcome" group and the note.
        "why": "the card lacks what docs/parity/table.md G-18 (Pending) lists",
        "lines": (
            'No two development rows are identical.',
            'car_name: 254 distinct values; 107 rows share their value with another row, so the folds can put a group on both sides.',
            'Target: mpg (in mpg): Miles per gallon: higher values mean lower fuel consumption.',
            '## Outcome',
            '- mpg (numeric, mpg, target): Miles per gallon: higher values mean lower fuel consumption.',
            'fr: Miles par gallon : une valeur plus élevée signifie une consommation de carburant plus faible.',
            'missing 0, distinct 117, examples 18, 15, 16',
            '- cylinders (integer, cylinders, feature): Number of cylinders.',
            'fr: Nombre de cylindres.',
            'missing 0, distinct 5, examples 8, 6, 4',
            '- displacement (numeric, cubic inches (assumed), feature): Engine displacement.',
            'fr: Cylindrée du moteur.',
            'missing 0, distinct 78, examples 307, 350, 318',
            '- horsepower (numeric, horsepower (assumed), feature): Engine horsepower.',
            'fr: Puissance du moteur.',
            "special value '?': Missing value. (6 rows)",
            'missing 6, distinct 84, examples 130, 165, 150',
            '- weight (numeric, pounds (assumed), feature): Vehicle weight.',
            'fr: Poids du véhicule.',
            'missing 0, distinct 290, examples 3504, 3693, 3436',
            '- acceleration (numeric, seconds (assumed), feature): Acceleration time; not used by models in this exercise.',
            "fr: Temps d'accélération ; non utilisé par les modèles dans cet exercice.",
            'missing 0, distinct 90, examples 12, 11.5, 11',
            '- model_year (integer, year (19xx), time): Model year, coded 70 to 82 (read as 1970 to 1982).',
            'fr: Année du modèle, codée de 70 à 82 (lue comme 1970 à 1982).',
            'missing 0, distinct 13, examples 70, 71, 72',
            '- origin (category, feature): Origin code 1, 2, or 3.',
            "fr: Code d'origine 1, 2 ou 3.",
            'missing 0, distinct 3, examples 1, 2, 3',
            '- car_name (string, group_id): Car model name. The documentation states that it is unique for each instance, but some names occur in several rows.',
            "fr: Nom du modèle de voiture. La documentation indique qu'il est unique pour chaque ligne, mais certains noms apparaissent sur plusieurs lignes.",
            "missing 0, distinct 254, examples 'chevrolet chevelle malibu', 'buick skylark 320', 'plymouth satellite'",
            '8 development rows drawn at random, target included (a counted look at the target), seed 4d71c351a5cda578:',
            'row | mpg | cylinders | displacement | horsepower | weight | acceleration | model_year | origin | car_name',
            'L3 | 18 | 8 | 318 | 150 | 3436 | 11 | 70 | 1 | plymouth satellite',
            'L86 | 13 | 8 | 350 | 175 | 4100 | 13 | 73 | 1 | buick century 350',
            'L127 | 21 | 6 | 200 | None | 2875 | 17 | 74 | 1 | ford maverick',
            'L144 | 26 | 4 | 97 | 78 | 2300 | 14.5 | 74 | 2 | opel manta',
            'L147 | 28 | 4 | 90 | 75 | 2125 | 14.5 | 74 | 1 | dodge colt',
            'L187 | 27 | 4 | 101 | 83 | 2202 | 15.3 | 76 | 2 | renault 12tl',
            'L244 | 21.5 | 3 | 80 | 110 | 2720 | 13.5 | 77 | 3 | mazda rx-4',
            'L347 | 32.3 | 4 | 97 | 67 | 2065 | 17.8 | 81 | 3 | subaru',
            'These are development rows only; the final test stays sealed. The card shows what the columns mean and a few rows, never how often the outcome occurs: that is explored after the split, on the rows it leaves for exploration. The test is reserved by the protocol; the local source file remains accessible. Confirmations are agent-reported, not independently authenticated. Cross-study history is not enforced.',
        ),
    },
}


def test_every_text_the_twin_shows_at_steps_1_to_6_is_served_by_a_chat_tool(walks):
    texts = served_texts(walks["default"][1]["calls"])
    missing = {}
    for screen in ("01-discover_data", "02-prediction_time", "03-feature_availability", "04-split", "05-error_metric", "06-success_criterion"):
        for turn in twin_chat(screen):
            parts = turn.get("parts", []) if turn["t"] == "agent" else []
            for part in parts:
                if part.get("tool") is not None or part.get("k") == "mock":
                    continue
                if "fold" in part:
                    text, label = part["pre"], f"fold: {part['fold']}"
                else:
                    text = part["text"]
                    # The guide's own lines (§4.1): the position and "Recommended: " around an engine's sentence.
                    if text.startswith("Current step: ") or text.startswith("The plan, in order: "):
                        continue
                    text, label = text.removeprefix("Recommended: "), text
                if lines := unserved(text, texts):
                    missing[(screen, label[:60])] = tuple(lines)
    assert missing == {key: entry["lines"] for key, entry in GATE_A_LEFT_OUT.items()}


# --- a pinned defect of the success criterion -----------------------------------------------------------------------------------


# Keep the historical name required by the frozen test manifest.
def test_under_the_rmse_only_the_ten_percent_criterion_reads_the_full_sentence(walks):
    """#504 item 2: each offered RMSE share uses the full mean-baseline sentence."""
    event = next(event for event in walks["alternatives"][1]["events"] if event["step"] == "success_criterion")
    words = {look["value"]: "".join(segment["text"] for segment in look["current"]["pause"]["value"]["words"]) for look in event["values"]}
    assert words == {
        "0.05": "You call the model useful if its out-of-fold root mean squared error is at least 5% below that of the mean baseline.",
        "0.1": "You call the model useful if its out-of-fold root mean squared error is at least 10% below that of the mean baseline.",
        "0.2": "You call the model useful if its out-of-fold root mean squared error is at least 20% below that of the mean baseline.",
    }
