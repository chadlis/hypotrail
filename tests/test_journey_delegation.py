"""A person may delegate an offered default or record a condition on a Decision."""

import json
from pathlib import Path

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.cli import _automatic_choice
from hypotrail.core import decisions, deviations, journey as guide, study as layout, write_journal


def test_a_person_can_delegate_an_offered_default_and_hold_the_decision(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="read-data")[0] == 0
    current = command("journey", "--study", study, "--part", "pause", "--delegation")
    pause = current["pause"]
    assert pause["id"] == "prediction_time" and pause["delegable"] is True

    words = "Go with your recommendation for the prediction moment."
    common = ("journey", "answer", "--study", study, "--option", "adopt", "--delegated",
              "--channel", "chat_relayed", "--words", words, "--read-sequence", str(current["write_sequence"]))
    before = write_journal.entries(study)
    code, failure, _ = run_json(*common, "--pause", "model_choice", "--request-id", "refused-model-delegation")
    assert code != 0 and failure["error"]["code"] == "DELEGATION_REFUSED"
    assert write_journal.entries(study) == before

    result = command(*common, "--pause", pause["id"], "--request-id", "delegated-prediction")
    assert " · delegated · guided · " in result["recorded"]
    recorded = result["decision"]
    assert recorded["author"] == "human" and recorded["source"] == "delegated: journey default"
    assert recorded["words"]["texts"] == [words] and recorded["words"]["channel"] == "chat_relayed"

    current = command("journey", "--study", study, "--part", "pause", "--delegation")["pause"]
    assert current["id"] == "feature_availability"
    assert current["value"]["id"] == "keep:[]" and current["delegable"] is True
    selected = command("journey", "--study", study, "--part", "pause", "--step", "feature_availability",
                       "--value", 'keep:["acceleration"]', "--delegation")["pause"]
    assert selected["value"]["id"] == 'keep:["acceleration"]'
    assert selected["delegable"] is False

    conditions = ["Use this moment only once I have confirmed the inventory timing.", "Confirm the calendar before moving on."]
    for index, condition in enumerate(conditions):
        command("deviation", "--study", study, "--text", condition, "--author", "human", "--source", "journey condition",
                "--artifact", recorded["decision_id"], "--read-sequence", str(sequence(study)), "--request-id", f"hold-{index}")
    holds = deviations.in_force(study)
    assert [hold["text"] for hold in holds] == conditions
    assert all(hold["cited_ids"] == [recorded["decision_id"]] for hold in holds)
    view = command("journey", "--study", study, "--part", "all")
    row = next(row for row in view["steps"]["list"] if row["step"] == pause["id"])
    assert row["decision"]["basis"] == "delegated"
    assert [hold["text"] for hold in row["holds"]] == conditions
    assert all(hold["label"] == "your condition on hold" for hold in row["holds"])
    assert view["pause"]["kind"] == "blocked"
    before = write_journal.entries(study)
    code, refused, _ = run_json("journey", "advance", "--study", study, "--request-id", "advance-during-hold",
                               "--read-sequence", str(view["write_sequence"]))
    assert code != 0 and refused["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == before
    for index, hold in enumerate(holds):
        command("deviation", "--study", study, "--text", "I withdraw this condition.", "--author", "human",
                "--artifact", hold["declared_deviation_id"], "--read-sequence", str(sequence(study)), "--request-id", f"release-{index}")
        assert read_pause(study)["pause"]["kind"] == ("blocked" if index == 0 else "decision")


def test_a_condition_blocks_automatic_review_until_withdrawn(tmp_path, monkeypatch):
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE", raising=False)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_SHA256", raising=False)
    study, _ = _development_study(tmp_path, monkeypatch)
    assert answer(study, read_pause(study), option="continue", request_id="read-data")[0] == 0
    pause = read_pause(study)["pause"]
    selected = _automatic_choice(study, layout.read_spec(study), pause)
    question = selected["question"]
    if isinstance(question, list):
        question = "".join(part["text"] for part in question)
    wanted = {key: selected[key] for key in ("option", "option_id", "cited_ids")}
    wanted.update(author="proxy", question_id="journey:prediction_time", question=question,
                  source=guide.AUTOMATION_SOURCE, words=None)
    proxy, _ = decisions.decide(study, author="proxy", request_id="record-automatic-default", read_sequence=sequence(study),
                                prepare_answer=lambda _: wanted)
    monkeypatch.setattr(guide, "automation_mode", lambda *_: guide.AUTOMATION_MODE)
    condition = command("deviation", "--study", study, "--text", "Check inventory before proceeding.", "--author", "human",
                        "--source", guide.CONDITION_SOURCE, "--artifact", proxy["decision_id"],
                        "--read-sequence", str(sequence(study)), "--request-id", "hold-automatic-default")
    view = read_pause(study)
    assert view["pause"]["kind"] == "blocked"
    assert view["automation"]["to_review"][0]["decision_id"] == proxy["decision_id"]
    review = ("journey", "answer", "--study", study, "--pause", "prediction_time", "--option", "adopt", "--channel",
              "chat_relayed", "--words", "I adopt the automatic default.", "--request-id", "review-automatic-default")
    before = write_journal.entries(study)
    code, refused, _ = run_json(*review, "--read-sequence", str(view["write_sequence"]))
    assert code != 0 and refused["error"]["code"] == "PAUSE_NOT_WAITING"
    assert write_journal.entries(study) == before

    command("deviation", "--study", study, "--text", "I withdraw this condition.", "--author", "human",
            "--artifact", condition["declared_deviation"]["declared_deviation_id"], "--read-sequence", str(sequence(study)),
            "--request-id", "release-automatic-default")
    adopted = command(*review, "--read-sequence", str(sequence(study)))["decision"]
    assert adopted["source"] == guide.AUTOMATION_ADOPTION_SOURCE
    assert proxy["decision_id"] in adopted["cited_ids"]


def test_the_client_contract_lists_the_core_person_only_steps():
    # The chat tools confirm a human answer at these steps in the extension's own modal: their list is the core's.
    contract = json.loads((Path(__file__).resolve().parent.parent / "clients" / "vscode" / "contract.json").read_text(encoding="utf-8"))
    assert contract["person_only_steps"] == list(guide.PERSON_ONLY_STEPS)


def test_the_client_derives_the_level_of_its_cases_as_the_core_does():
    # `clients/vscode/test/decision-levels.test.ts` checks the client's rule on the same cases.
    cases = json.loads((Path(__file__).resolve().parent.parent / "clients" / "vscode" / "test" / "decision-levels.json").read_text(encoding="utf-8"))
    for case in cases:
        record = {"author": "human", "source": case["source"],
                  "words": {"texts": ["Yes."], "channel": "chat_relayed"} if case["words"] else None}
        assert decisions.level(record) == case["level"], case
