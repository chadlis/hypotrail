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

    recorded = command(*common, "--pause", pause["id"], "--request-id", "delegated-prediction")["decision"]
    assert recorded["author"] == "human" and recorded["source"] == "delegated: journey default"
    assert recorded["words"]["texts"] == [words] and recorded["words"]["channel"] == "chat_relayed"

    condition = "Use this moment only once I have confirmed the inventory timing."
    command("deviation", "--study", study, "--text", condition, "--author", "human", "--source", "journey condition",
            "--artifact", recorded["decision_id"], "--read-sequence", str(sequence(study)), "--request-id", "hold-prediction")
    [hold] = deviations.in_force(study)
    assert hold["text"] == condition and hold["cited_ids"] == [recorded["decision_id"]]
    view = command("journey", "--study", study, "--part", "all")
    row = next(row for row in view["steps"]["list"] if row["step"] == pause["id"])
    assert row["decision"]["basis"] == "delegated"
    assert row["hold"]["text"] == condition and row["hold"]["label"] == "your condition on hold"
    assert view["pause"]["kind"] == "blocked"
