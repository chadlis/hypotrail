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
from _parity_late_walk import advance, late_walk_study, read_pause, walk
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
    "prediction_time": {"moment": MOMENT},
    "feature_availability": {"pick": 'keep:["acceleration"]', "restatement": "You keep acceleration as a model input, with the other variables."},
    "error_metric": {"pick": "rmse"},
    "success_criterion": {"pick": "0.2"},
    "preprocessing": {"pick": "default", "restatement": "You keep the default preparation, with no transformation of any column."},
    "model_variant": {"pick": THREE, "restatement": "You compare a stronger penalty, a weaker penalty and gradient boosting with the linear model."},
    "model_choice": {"pick": "hgb", "restatement": "You choose gradient boosting."},
    "final_test": {"restatement": "You open the final test once, for gradient boosting and the criterion fixed in advance."},
    "conclusion": {"pick": "adopt_model", "restatement": "You adopt gradient boosting, with the limits the final test shows."},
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


def _work(study):
    """The planned work, through `journey advance`, until a pause waits."""
    while (read := read_pause(study))["pause"] is None:
        code, reply = advance(study, read["write_sequence"], f"matrix-work-{read['write_sequence']}")
        assert code == 0, reply


def _walk_alternatives(study) -> list:
    """Answer each pause of the alternatives path through `journey answer`, from step 1 to the end: the pause ids answered, in order."""
    answered = []
    for number in range(40):
        _work(study)
        read = read_pause(study)
        pause = read["pause"]
        if pause["kind"] == "complete":
            return answered
        move = ALTERNATIVES.get(pause["id"], {})
        target = read_pause(study, "--value", move["pick"]) if "pick" in move else read
        adoption = target["pause"]
        assert adoption["id"] == pause["id"], (pause["id"], adoption)
        arguments = [
            "journey", "answer", "--study", study, "--pause", adoption["id"],
            "--option", "continue" if adoption["kind"] == "action" else "adopt", "--channel", "chat_choice",
            "--read-sequence", target["write_sequence"], "--request-id", f"matrix-alternative-{number}", "--json",
        ]
        if "pick" in move:
            arguments += ["--value", move["pick"]]
        if adoption.get("restatement_by") == "guide":
            arguments += ["--restatement", move["restatement"]]
        if "moment" in move:
            arguments += ["--restatement", move["moment"], "--moment-message", move["moment"]]
        code, raw, err = run_cli(*arguments)
        assert code == 0 and err == "", (pause["id"], raw, err)
        answered.append(pause["id"])
    raise AssertionError("the alternatives path did not end within 40 pauses")


def walked_journey(root: Path, authority: str, depth: str, *, path: str = "default"):
    """Yield the Study of one journey of the matrix, walked to the end on a synthetic final export, while its export and its final
    rows stay authorized and the agent stays declared."""
    with pytest.MonkeyPatch.context() as patch:
        for name, value in AGENT_ENVIRONMENT.items():
            patch.setenv(name, value)
        patch.setattr(_parity_late_walk, "initialize", _created_with("--decision-authority", authority, "--guidance-depth", depth))
        study = late_walk_study(root, patch)
        if authority == "automatic":
            code, payload, err = run_json("journey", "automatic", "--study", study, "--read-sequence", write_journal.write_sequence(study))
            assert code == 0, (payload, err)
            assert payload["stopped"]["reason"] == "end", payload["stopped"]
        elif path == "alternatives":
            assert _walk_alternatives(study) == list(STEPS)
        else:
            for _ in walk(study):
                pass
        pause = read_pause(study)["pause"]
        if authority == "automatic":
            # Every step is complete; the pause the read serves is the first engine default waiting for the person's review.
            assert pause["position"]["completed"] == pause["position"]["total"] and pause["automatic_review"] is True, pause
        else:
            assert pause["kind"] == "complete", pause
        yield study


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
        restated = {step: move["restatement"] for step, move in ALTERNATIVES.items() if "restatement" in move}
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
    records = decisions.records(study)
    shown = [decision for line in lines for decision in line["decisions"]]
    assert [decision["decision_id"] for decision in shown] == [record["decision_id"] for record in records]
    for decision, record in zip(shown, records, strict=True):
        assert (decision["author"], decision["question_id"], decision["option_id"]) == (record["author"], record["question_id"], record["option_id"])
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
    return json.loads(json.dumps(rows))
