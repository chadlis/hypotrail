"""The matrix of the two interaction axes (ADR 0012): five journeys of the synthetic Auto MPG Study of `_parity_late_walk`, walked to
the end without a model, and the checks each of them passes.

The four combinations of the decision authority (`accompanied`, `automatic`) and the guidance depth (`junior`, `senior`) walk the
default path; the alternatives path, walked under `accompanied`, takes at each pause the alternative a choice or "Change something"
offers instead of the proposal, as `test_parity_branch_alternatives.py` does through the guide's tools. Every write goes through the CLI,
with the agent declared in the environment as the chat client declares it. Each test file of the matrix walks one journey once, in a
module fixture, so that the CI job's workers walk the five side by side (`--dist loadfile`).
"""

import ast
import json
import shutil
from pathlib import Path

import pytest
import _parity_late_walk
from _parity_branch_walk import GUIDE_SOURCE
from _parity_late_walk import WORDS, advance, late_walk_study, read_pause
from _study_helpers import run_cli, run_json
from test_report_notebook import _frozen_study
from test_tabular_init import init_arguments

from hypotrail.core import decisions, write_journal
from hypotrail.core import journey as guide
from hypotrail.core import study as layout
from hypotrail.ml.tabular import final_test

# The agent the chat client declares in each command's environment; a declared model name, never one the tests call.
AGENT_ENVIRONMENT = {
    "HYPOTRAIL_AGENT_CLIENT": "vscode", "HYPOTRAIL_AGENT_VERSION": "0.0.1", "HYPOTRAIL_AGENT_MODEL": "declared-model",
    "HYPOTRAIL_AGENT_GUIDE_SHA256": "cd" * 32,
}
DECLARED_AGENT = {"client": "vscode", "version": "0.0.1", "model": "declared-model", "guide_sha256": "cd" * 32, "authenticated": False}

# The steps of the journey, in the order of their Decisions on both paths.
STEPS = (
    "discover_data", "prediction_time", "feature_availability", "split", "error_metric", "success_criterion", "preprocessing",
    "train_eda", "model_variant", "model_choice", "final_test", "conclusion",
)

# The alternatives path, as `test_parity_branch_alternatives.py` walks it through the guide's tools: at each pause the value the person
# picks instead of the proposal, the guide's restatement where the read asks for one, and the person's own prediction moment.
MOMENT = "When the technical characteristics are fixed, before the fuel efficiency is measured."
THREE = 'variants:["ridge_stronger","ridge_weaker","hgb"]'
ALTERNATIVES = {
    "prediction_time": {"restatement": MOMENT, "moment": MOMENT},
    "feature_availability": {"pick": 'keep:["acceleration"]', "restatement": "You keep acceleration as a model input, with the other variables."},
    "error_metric": {"pick": "rmse"},
    "success_criterion": {"pick": "0.2"},
    "preprocessing": {"pick": "default", "restatement": "You keep the default preparation, with no transformation of any column."},
    "model_variant": {"pick": THREE, "restatement": "You compare a stronger penalty, a weaker penalty and gradient boosting with the linear model."},
    "model_choice": {"pick": "hgb", "restatement": "You choose gradient boosting."},
    "final_test": {"restatement": "You open the final test once, for gradient boosting and the criterion fixed in advance."},
    "conclusion": {"pick": "adopt_model", "restatement": "You adopt gradient boosting, with the limits the final test shows."},
}
# The replies of the default path under `accompanied`, as `_parity_late_walk.STATES` gives them: the proposal at every other pause.
DEFAULT_MOVES = {
    "success_criterion": {"pick": "0.1"},
    "model_choice": {"pick": "linear", "words": WORDS["14-model_choice-pause"]},
    "final_test": {"words": WORDS["16-final_test-pause"]},
    "conclusion": {"pick": "adopt_model", "words": WORDS["17-conclusion-pause"]},
}
# The option each step records on the alternatives path.
ALTERNATIVE_OPTIONS = {
    "discover_data": "continue", "prediction_time": "declared", "feature_availability": 'keep:["acceleration"]', "split": "declared",
    "error_metric": "rmse", "success_criterion": "rmse_reduction:0.2", "preprocessing": "default", "train_eda": "continue",
    "model_variant": THREE, "model_choice": "hgb", "final_test": "open", "conclusion": "adopt_model",
}
# The option each step records on the default path: the person's replies of `_parity_late_walk.STATES` under `accompanied`, the engine's
# defaults under `automatic`.
DEFAULT_OPTIONS = {
    "discover_data": "continue", "prediction_time": "declared", "feature_availability": "keep:[]", "split": "declared",
    "error_metric": "mae", "success_criterion": "mae_reduction:0.1", "preprocessing": "draft", "train_eda": "continue",
    "model_variant": 'variants:["ridge_nested_cv","ebm"]', "model_choice": "linear", "final_test": "open", "conclusion": "adopt_model",
}


def _created_with(*flags):
    """`_parity_late_walk.initialize`, with `flags` added to `init`."""

    def initialize(inputs, study):
        code, payload, err = run_json(*init_arguments(inputs, study), "--memberships-file", inputs[2], *flags)
        assert code == 0, (payload, err)
        return payload

    return initialize


def _walk(study, moves: dict) -> tuple:
    """Answer each pause through `journey answer` with the reply `moves` gives for its step, and run the planned work between two pauses
    through `journey advance`, from the current pause to the end: (the pause ids answered in order, every pause served, in order).
    Each write's reply serves the next pause and its Write sequence, so the walk reads no pause of its own."""
    read = read_pause(study)
    pause, sequence, answered, served = read["pause"], read["write_sequence"], [], []
    for number in range(60):
        if pause is not None:
            served.append(pause)
        if pause is None:
            code, reply = advance(study, sequence, f"matrix-work-{number}")
        elif pause["kind"] == "complete":
            return answered, served
        else:
            move = moves.get(pause["id"], {})
            arguments = [
                "journey", "answer", "--study", study, "--pause", pause["id"], "--option", "continue" if pause["kind"] == "action" else "adopt",
                "--channel", "chat_relayed" if "words" in move else "chat_choice", "--read-sequence", sequence,
                "--request-id", f"matrix-answer-{number}", "--json",
            ]
            arguments += ["--value", move["pick"]] if "pick" in move else []
            arguments += ["--restatement", move["restatement"]] if "restatement" in move else []
            arguments += ["--moment-message", move["moment"]] if "moment" in move else []
            arguments += ["--words", move["words"]] if "words" in move else []
            code, raw, err = run_cli(*arguments)
            assert err == "", err
            reply = json.loads(raw)
            answered.append(pause["id"])
        assert code == 0, (pause and pause["id"], reply)
        pause, sequence = reply["pause"], reply["write_sequence"]
    raise AssertionError("the walk did not end within 60 writes")


def walked_journey(root: Path, authority: str, depth: str, *, path: str = "default"):
    """Yield (the Study of one journey of the matrix, walked to the end on a synthetic final export, every pause the journey served to
    the chat in order), while its export and its final rows stay authorized and the agent stays declared. Under `automatic` the chat is
    served the pause before the automation runs and the pause after it."""
    with pytest.MonkeyPatch.context() as patch:
        for name, value in AGENT_ENVIRONMENT.items():
            patch.setenv(name, value)
        patch.setattr(_parity_late_walk, "initialize", _created_with("--decision-authority", authority, "--guidance-depth", depth))
        study = late_walk_study(root, patch)
        if authority == "automatic":
            served = [read_pause(study)["pause"]]
            code, payload, err = run_json("journey", "automatic", "--study", study, "--read-sequence", write_journal.write_sequence(study))
            assert code == 0, (payload, err)
            assert payload["stopped"]["reason"] == "end", payload["stopped"]
            served.append(read_pause(study)["pause"])
        else:
            answered, served = _walk(study, ALTERNATIVES if path == "alternatives" else DEFAULT_MOVES)
            assert answered == list(STEPS), answered
        pause = served[-1]
        if authority == "automatic":
            # Every step is complete; the pause the read serves is the first engine default waiting for the person's review.
            assert pause["position"]["completed"] == pause["position"]["total"] and pause["automatic_review"] is True, pause
        else:
            assert pause["kind"] == "complete", pause
        yield study, served


# --- the guidance depth -------------------------------------------------------------------------------------------------------------


def check_served_pauses(served: list, authority: str, depth: str):
    """Under `senior` no pause served carries the data card fold or offers "Explain first", and each says `guidance_depth` "senior";
    under `junior` none says a guidance depth, some offer "Explain first" and, on a walk the person answers from step 1, one carries
    the data card fold."""
    pauses = [pause for pause in served if pause["kind"] != "complete"]
    assert pauses
    folds = sum("data_card_fold" in pause for pause in pauses)
    explains = sum("explain" in [option["id"] for option in pause["options"]] for pause in pauses)
    if depth == "senior":
        assert (folds, explains) == (0, 0) and {pause.get("guidance_depth") for pause in pauses} == {"senior"}
    else:
        assert explains > 0 and folds == (1 if authority == "accompanied" else 0)
        assert not any("guidance_depth" in pause for pause in pauses)


# --- the Decisions ------------------------------------------------------------------------------------------------------------------


def journey_decisions(study) -> dict:
    """The one applicable Decision of each journey step, by step."""
    found = {}
    for row in decisions.history(study):
        if row["question_id"].startswith("journey:") and row["applies"]:
            step = row["question_id"].removeprefix("journey:")
            assert step not in found, (step, row)
            found[step] = row
    return found


def check_decisions(study, authority: str, depth: str, *, path: str = "default"):
    """Every step of the journey decided once, by the person under `accompanied` and by the engine's default under `automatic`, each
    Decision keeping the decision authority and the guidance depth in force; the final test opened once and the conclusion recorded."""
    every = decisions.records(study)
    assert every and {(record["decision_authority"], record["guidance_depth"]) for record in every} == {(authority, depth)}
    by_step = journey_decisions(study)
    assert list(by_step) == list(STEPS), list(by_step)
    if authority == "accompanied":
        assert {record["author"] for record in every} == {"human"}
        assert all(record["rationale"]["origin"] == "person" and record["words"]["texts"] for record in every)
    else:
        assert {record["author"] for record in every} == {"proxy"}
        assert all(record["source"] == guide.AUTOMATION_SOURCE and record["words"] is None for record in every)
        assert all(record["rationale"]["origin"] == "engine" and record["rationale"]["texts"] for record in every)
    expected = ALTERNATIVE_OPTIONS if path == "alternatives" else DEFAULT_OPTIONS
    assert {step: row["option_id"] for step, row in by_step.items()} == expected
    if path == "alternatives":
        # The person's own moment is the option recorded; each value with no fixed old text keeps the guide's restatement as its question.
        assert by_step["prediction_time"]["option"] == MOMENT
        restated = {step: move["restatement"] for step, move in ALTERNATIVES.items() if "restatement" in move and "moment" not in move}
        assert {step: (by_step[step]["source"], by_step[step]["question"].split("\n\n")[0]) for step in restated} == {
            step: (GUIDE_SOURCE, sentence) for step, sentence in restated.items()
        }
    assert sum("final_test_opening" in entry for entry in write_journal.entries(study)) == 1
    opened = final_test.opening(study, layout.read_spec(study), {"final_test": {"opened_in_walk": True}})
    assert opened is not None and opened.decision_id == by_step["final_test"]["decision_id"]


# --- the provenance -----------------------------------------------------------------------------------------------------------------


def check_provenance(study):
    """Each Decision names the agent the client declared, never authenticated, and the person's words are never authenticated."""
    every = decisions.records(study)
    assert every and all(record["agent"] == DECLARED_AGENT for record in every)
    assert all(record["words"] is None or record["words"]["authenticated"] is False for record in every)


# --- the audit ----------------------------------------------------------------------------------------------------------------------


def audit_read(study) -> dict:
    code, read, err = run_json("journey", "--study", study, "--part", "audit")
    assert code == 0, (read, err)
    return read


def check_audit(study, authority: str, depth: str):
    """`journey --part audit`: one line per write of the journal, in write order, each Decision under the write that recorded it with
    the values its record keeps, and the decision authority and the guidance depth in force at the end."""
    journal = write_journal.entries(study)
    read = audit_read(study)
    assert (read["decision_authority"], read["guidance_depth"]) == (authority, depth)
    lines = read["audit"]
    assert read["write_sequence"] == len(journal)
    assert [position for line in lines for position in (line["write_sequence"], line["end_sequence"])] == list(range(1, len(journal) + 1))
    for line in lines:
        begin, end = journal[line["write_sequence"] - 1], journal[line["end_sequence"] - 1]
        assert (begin["phase"], end["phase"], line["command"], line["request_id"]) == ("begin", "end", begin["command"], end["request_id"])
        assert (line["outcome"], line["written"]) == (end["outcome"], end["written"])
    records = decisions.history(study)
    shown = [decision for line in lines for decision in line["decisions"]]
    assert [decision["decision_id"] for decision in shown] == [record["decision_id"] for record in records]
    for decision, record in zip(shown, records, strict=True):
        assert (decision["author"], decision["question_id"], decision["option_id"]) == (record["author"], record["question_id"], record["option_id"])
        assert (decision["option"], decision["applies"]) == (record["option"], record["applies"])
        assert (decision["authority"], decision["guidance"], decision["agent"]) == (authority, depth, DECLARED_AGENT)
        assert decision["rationale"] == record["rationale"]


# --- the notebook -------------------------------------------------------------------------------------------------------------------


def check_notebook(study, folder: Path):
    """`report --notebook` writes a Python file that parses and whose Decisions chapter has one row per Decision of the audit, in its
    order, with its author, decision authority and guidance depth. It runs on a copy: the report is a write of its own."""
    copy = folder / "study"
    shutil.copytree(study, copy)
    out = folder / "notebook.py"
    code, payload, err = run_json("report", "--study", copy, "--notebook", "--out", out, "--read-sequence", write_journal.write_sequence(copy))
    assert code == 0, (payload, err)
    assert out.suffix == ".py"
    ast.parse(out.read_text(encoding="utf-8"))
    rows = _frozen_study(out)["decisions"]["rows"]
    audited = [(line["write_sequence"], decision) for line in audit_read(copy)["audit"] for decision in line["decisions"]]
    assert [(row["write_sequence"], row["decision_id"]) for row in rows] == [(at, decision["decision_id"]) for at, decision in audited]
    for row, (_, decision) in zip(rows, audited, strict=True):
        assert (row["author"], row["option"], row["question_id"]) == (decision["author"], decision["option"], decision["question_id"])
        assert (row["decision_authority"], row["guidance_depth"]) == (decision["authority"], decision["guidance"])
        assert row["rationale_origin"] == decision["rationale"]["origin"]
