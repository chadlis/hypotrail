"""A person may delegate an offered default or record a condition on a Decision."""

from _parity_late_walk import answer, read_pause
from _study_helpers import run_json
from test_final_test_gate import _development_study, command, sequence

from hypotrail.core import deviations, write_journal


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
