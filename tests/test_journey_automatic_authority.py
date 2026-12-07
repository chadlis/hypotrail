"""The automatic decision authority in the chat (chadlis/hypotrail#629) and its bounds (chadlis/hypotrail#630): `journey automatic`
takes the journey's Decisions with the engine's defaults, the opening of the final test included, while the decision authority in force
is automatic, and stops on a refusal, an interrupted Attempt or the end. A journey test without a model: every write goes through the CLI.
"""

import subprocess
import sys

import pytest
from _journey_states import KILL, KILL_AT, KILLED_EXIT
from _parity_late_walk import answer, late_walk_study, read_pause
from _study_helpers import run_json
from test_final_test_gate import OPTION, QUESTION, _development_study
from test_final_test_gate import pause as final_test_pause

from hypotrail.core import decisions, write_journal
from hypotrail.core import journey as guide
from hypotrail.core import study as layout
from hypotrail.core.errors import HypotrailError
from hypotrail.ml.tabular import final_test

HANDED_BACK = "Take the decisions from here."


def files(study) -> dict:
    return {path.relative_to(study).as_posix(): path.read_bytes() for path in sorted(study.rglob("*")) if path.is_file()}


def change(study, value, words, request_id):
    """The person's recorded act on the decision authority, as the chat relays it."""
    code, payload, err = run_json(
        "journey", "answer", "--study", study, "--pause", "decision_authority", "--option", value, "--words", words,
        "--channel", "chat_relayed", "--read-sequence", write_journal.write_sequence(study), "--request-id", request_id,
    )
    assert code == 0, (payload, err)


def automatic(study, sequence=None):
    sequence = write_journal.write_sequence(study) if sequence is None else sequence
    return run_json("journey", "automatic", "--study", study, "--read-sequence", sequence)


def defaults(study) -> list:
    return [record for record in decisions.history(study) if record["author"] == "proxy"]


def test_handed_back_mid_study_the_automation_decides_every_step_opens_the_final_test_and_stops_at_the_end(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    # The person takes the first two steps themselves, then hands the decisions back: the automation continues from the current step.
    for step, request in (("continue", "data-card"), ("adopt", "moment")):
        read = read_pause(study)
        assert answer(study, read, option=step, words=("I take this step myself.",), request_id=request)[0] == 0
    change(study, "automatic", HANDED_BACK, "hand-back")
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)

    recorded = defaults(study)
    steps = [record["question_id"].removeprefix("journey:") for record in recorded]
    assert {"model_choice", "final_test", "conclusion"} <= set(steps)
    assert steps[0] == "feature_availability"  # the step after the two the person answered
    taken_by_the_person = [record["question_id"] for record in decisions.history(study) if record["author"] == "human"]
    assert taken_by_the_person == ["journey:discover_data", "journey:prediction_time", "interaction:decision_authority"]
    assert all(record["decision_authority"] == "automatic" and record["rationale"]["origin"] == "engine" for record in recorded)
    assert all(record["source"] == guide.AUTOMATION_SOURCE and record["words"] is None for record in recorded)
    assert final_test.recorded_opening(write_journal.entries(study)) is not None
    spec = layout.read_spec(study)
    opened = final_test.opening(study, spec, {"final_test": {"opened_in_walk": True}})
    assert opened is not None and opened.decision_id == next(r["decision_id"] for r in recorded if r["question_id"] == "journey:final_test")

    # One line per Decision, with its reason, in the order they were taken; then why it stopped and how many defaults wait for review.
    assert [line["decision_id"] for line in payload["decisions"]] == [record["decision_id"] for record in recorded]
    rationale = recorded[0]["rationale"]["texts"][0]
    assert all(line["line"].count("\n") == 0 and line["line"].endswith(rationale) for line in payload["decisions"])
    assert payload["stopped"]["reason"] == "end"
    assert payload["to_review"]["count"] == len(recorded)
    assert payload["to_review"]["line"].startswith(f"Decisions to review ({len(recorded)}): ")

    read = run_json("journey", "--study", study, "--part", "all")[1]
    assert [item["decision_id"] for item in read["automation"]["to_review"]] == [record["decision_id"] for record in recorded]
    audit = run_json("journey", "--study", study, "--part", "audit")[1]["audit"]
    audited = {d["decision_id"] for line in audit for d in line["decisions"]}
    assert {record["decision_id"] for record in recorded} <= audited

    before = files(study)
    code, again, _ = automatic(study, payload["write_sequence"])
    assert code == 0 and again["decisions"] == [] and again["stopped"]["reason"] == "end", again
    assert files(study) == before


def test_the_same_study_and_version_give_the_same_decisions(tmp_path, monkeypatch):
    taken = []
    for name in ("first", "second"):
        study = late_walk_study(tmp_path / name, monkeypatch)
        change(study, "automatic", HANDED_BACK, "hand-back")
        code, payload, err = automatic(study)
        assert code == 0, (payload, err)
        taken.append([(r["question_id"], r["option_id"], r["option"], r["question"]) for r in defaults(study)])
    assert taken[0] == taken[1] and len(taken[0]) >= 12


def test_under_the_accompanied_decision_authority_or_after_a_take_over_nothing_is_decided_and_the_final_test_stays_sealed(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    before = files(study)
    code, payload, _ = automatic(study)
    assert (code, payload["error"]["code"]) == (2, "AUTOMATION_NOT_IN_FORCE"), payload
    assert files(study) == before

    change(study, "automatic", HANDED_BACK, "hand-back")
    change(study, "accompanied", "I take the decisions back.", "take-over")
    before = files(study)
    code, payload, _ = automatic(study)
    assert (code, payload["error"]["code"]) == (2, "AUTOMATION_NOT_IN_FORCE"), payload
    assert files(study) == before
    assert defaults(study) == [] and final_test.recorded_opening(write_journal.entries(study)) is None


def test_an_engine_default_is_refused_under_the_lock_while_the_decision_authority_in_force_is_accompanied(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    spec = layout.read_spec(study)
    answer = {
        "author": "proxy", "source": guide.AUTOMATION_SOURCE, "words": None, "question_id": "journey:final_test", "option_id": "open",
        "question": "Open the final test?", "option": "I adopt this decision", "cited_ids": [spec["revision"]],
        "rationale": {"origin": decisions.ENGINE, "texts": ["The engine's default."]},
    }
    before = files(study)
    with pytest.raises(HypotrailError) as refused:
        decisions.decide(study, author="proxy", request_id="engine-default", read_sequence=write_journal.write_sequence(study),
                         prepare_answer=lambda _: answer)
    assert refused.value.code == "AUTOMATION_NOT_IN_FORCE"
    assert files(study) == before


def test_a_hand_written_proxy_never_opens_the_final_test_even_in_an_automatic_study(tmp_path, monkeypatch):
    study, _ = _development_study(tmp_path, monkeypatch)
    change(study, "automatic", HANDED_BACK, "hand-back")
    before = files(study)
    for source in ("rule: I open it myself", guide.AUTOMATION_SOURCE):
        code, payload, _ = run_json(
            "decide", "--study", study, "--question", "Do you open the holdout (final test) now, once?",
            "--option", "Open the final test once", "--author", "proxy", "--source", source,
            "--question-id", "journey:final_test", "--option-id", "continue",
            "--artifact", layout.read_spec(study)["revision"], "--request-id", f"hand-written-{len(source)}",
            "--read-sequence", write_journal.write_sequence(study),
        )
        assert code == 2 and payload["error"]["code"] in ("INVALID_ARGUMENTS", "OPTION_NOT_OFFERED"), payload
        # At the final test's own pause too, where only the author is wrong.
        with pytest.raises(HypotrailError) as refused:
            decisions.decide(
                study, question=QUESTION, option=OPTION, author="proxy", source=source, cited_ids=[layout.read_spec(study)["revision"]],
                request_id=f"hand-written-at-the-pause-{len(source)}", read_sequence=write_journal.write_sequence(study),
                question_id="journey:final_test", option_id="continue", words=[], journey_pause=final_test_pause,
            )
        assert refused.value.code == "INVALID_ARGUMENTS"
    assert files(study) == before
    assert final_test.opening(study, layout.read_spec(study), {"final_test": {"opened_in_walk": True}}) is None


def test_it_stops_on_an_attempt_that_did_not_finish_before_any_decision(tmp_path, monkeypatch):
    for name in ("HYPOTRAIL_TABULAR_FINAL_FILE", "HYPOTRAIL_TABULAR_FINAL_SHA256", "HYPOTRAIL_RUN_TOOL", "HYPOTRAIL_RUN_TOOL_RECEIPT"):
        monkeypatch.delenv(name, raising=False)
    study, _ = _development_study(tmp_path, monkeypatch)
    died = subprocess.run(
        [sys.executable, "-B", "-c", KILL, str(KILL_AT), "run", "ml", "--config=mean_baseline", "--partition=dev",
         f"--study={study}", "--request-id=killed-development-fit", f"--read-sequence={write_journal.write_sequence(study)}", "--json"],
        capture_output=True, text=True, timeout=30,
    )
    assert died.returncode == KILLED_EXIT, died.stderr
    change(study, "automatic", HANDED_BACK, "hand-back")
    before = files(study)
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "interrupted" and payload["decisions"] == []
    assert payload["to_review"]["count"] == 0
    assert files(study) == before


def test_it_stops_on_a_refusal_and_says_how_many_defaults_wait_for_review(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    monkeypatch.delenv("HYPOTRAIL_TABULAR_FINAL_FILE")  # the final test's rows cannot be read: its fit is refused
    change(study, "automatic", HANDED_BACK, "hand-back")
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "refused" and payload["stopped"]["step"] == "final_test"
    assert payload["stopped"]["error"]["code"]
    recorded = defaults(study)
    assert payload["to_review"]["count"] == len(recorded) > 0
    assert not any(record["question_id"] == "journey:conclusion" for record in recorded)


def study_created_with(tmp_path, monkeypatch, *flags):
    """The late walk's Study, created by `init` with these flags."""
    import _parity_late_walk
    from test_tabular_init import init_arguments

    def initialize(inputs, study):
        code, payload, err = run_json(*init_arguments(inputs, study), "--memberships-file", inputs[2], *flags)
        assert code == 0, (payload, err)
        return payload

    monkeypatch.setattr(_parity_late_walk, "initialize", initialize)
    return late_walk_study(tmp_path, monkeypatch)


def test_a_study_created_to_stop_before_the_final_test_stops_there_and_its_opening_is_refused_under_the_lock(tmp_path, monkeypatch):
    study = study_created_with(tmp_path, monkeypatch, "--automation", "until_final_test")
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "final_test_bound" and payload["stopped"]["step"] == "final_test", payload["stopped"]
    assert "created to stop before the final test" in payload["stopped"]["line"]
    assert "model_choice" in [line["step"] for line in payload["decisions"]]
    assert not any(record["question_id"] in ("journey:final_test", "journey:conclusion") for record in defaults(study))
    assert final_test.recorded_opening(write_journal.entries(study)) is None
    spec = layout.read_spec(study)
    answer = {
        "author": "proxy", "source": guide.AUTOMATION_SOURCE, "words": None, "question_id": "journey:final_test", "option_id": "continue",
        "question": "Open the final test?", "option": "I adopt this decision", "cited_ids": [spec["revision"]],
        "rationale": {"origin": decisions.ENGINE, "texts": ["The engine's default."]},
    }
    before = files(study)
    with pytest.raises(HypotrailError) as refused:
        decisions.decide(study, author="proxy", request_id="bounded-opening", read_sequence=write_journal.write_sequence(study),
                         prepare_answer=lambda _: answer)
    assert refused.value.code == "FINAL_TEST_BOUND"
    assert files(study) == before


def test_the_person_s_hand_back_lifts_the_bound_of_a_study_created_to_stop_before_the_final_test(tmp_path, monkeypatch):
    study = study_created_with(tmp_path, monkeypatch, "--automation", "until_final_test")
    change(study, "accompanied", "I take the decisions back.", "take-over")
    change(study, "automatic", HANDED_BACK, "hand-back")
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "end", payload["stopped"]
    assert final_test.recorded_opening(write_journal.entries(study)) is not None


def test_a_study_created_with_the_automatic_decision_authority_goes_to_the_end(tmp_path, monkeypatch):
    study = study_created_with(tmp_path, monkeypatch, "--decision-authority", "automatic")
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "end", payload["stopped"]
    assert {"final_test", "conclusion"} <= {record["question_id"].removeprefix("journey:") for record in defaults(study)}
    assert final_test.recorded_opening(write_journal.entries(study)) is not None
    # The conclusion is the automation's, with no words: the lesson page and the notebook still render.
    for kind, out in (("--lesson", "lesson.html"), ("--notebook", "notebook.py")):
        code, payload, err = run_json("report", "--study", study, kind, "--out", tmp_path / out,
                                      "--read-sequence", write_journal.write_sequence(study))
        assert code == 0, (kind, payload, err)


def test_the_recorded_hand_back_says_that_the_final_test_will_be_opened_once_for_good(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    cards = {}
    for value, words in (("automatic", HANDED_BACK), ("accompanied", "I take the decisions back.")):
        code, payload, err = run_json(
            "journey", "answer", "--study", study, "--pause", "decision_authority", "--option", value, "--words", words,
            "--channel", "chat_relayed", "--read-sequence", write_journal.write_sequence(study), "--request-id", f"card-{value}",
        )
        assert code == 0, (payload, err)
        cards[value] = payload["recorded"]
    assert cards["automatic"].endswith(" · it will also open the final test once, which cannot be undone")
    assert "final test" not in cards["accompanied"]


def test_in_a_bound_study_one_hand_back_is_accepted_and_lifts_the_bound_and_a_second_is_refused_as_in_force(tmp_path, monkeypatch):
    study = study_created_with(tmp_path, monkeypatch, "--automation", "until_final_test")
    code, payload, _ = automatic(study)
    assert code == 0 and payload["stopped"]["reason"] == "final_test_bound", payload
    assert payload["stopped"]["line"].endswith("To let the automation open it, hand the decisions back in your own words.")
    change(study, "automatic", HANDED_BACK, "hand-back")
    assert [r["option_id"] for r in decisions.history(study) if r["question_id"] == "interaction:decision_authority"] == ["automatic"]
    before = files(study)
    code, payload, _ = run_json(
        "journey", "answer", "--study", study, "--pause", "decision_authority", "--option", "automatic", "--words", HANDED_BACK,
        "--channel", "chat_relayed", "--read-sequence", write_journal.write_sequence(study), "--request-id", "hand-back-again",
    )
    assert (code, payload["error"]["code"]) == (2, "OPTION_NOT_OFFERED"), payload
    assert files(study) == before
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "end", payload["stopped"]
    assert final_test.recorded_opening(write_journal.entries(study)) is not None


def test_in_an_unbound_automatic_study_a_hand_back_is_refused_as_already_in_force(tmp_path, monkeypatch):
    study = study_created_with(tmp_path, monkeypatch, "--decision-authority", "automatic")
    before = files(study)
    code, payload, _ = run_json(
        "journey", "answer", "--study", study, "--pause", "decision_authority", "--option", "automatic", "--words", HANDED_BACK,
        "--channel", "chat_relayed", "--read-sequence", write_journal.write_sequence(study), "--request-id", "hand-back",
    )
    assert (code, payload["error"]["code"]) == (2, "OPTION_NOT_OFFERED"), payload
    assert files(study) == before


def bound_study_opened_by_the_person(tmp_path, monkeypatch):
    """A Study created to stop before the final test, the automation stopped there, the person's own opening recorded."""
    study = study_created_with(tmp_path, monkeypatch, "--automation", "until_final_test")
    code, payload, _ = automatic(study)
    assert code == 0 and payload["stopped"]["reason"] == "final_test_bound", payload
    # The person reviews each default in their own words, then reaches the final test's own pause.
    for index in range(20):
        read = read_pause(study)
        if read["pause"]["id"] == "final_test":
            break
        code, reviewed = answer(study, read, option="adopt", words=("I keep this default.",), request_id=f"review-{index}")
        assert code == 0, reviewed
    assert read["pause"]["id"] == "final_test"
    code, opened = answer(study, read, option="adopt", words=("Yes, I open the final test now, because my choices are fixed.",), request_id="human-opening")
    assert code == 0, opened
    return study


def test_the_bound_holds_only_the_opening_after_the_person_opens_the_final_test_the_automation_concludes(tmp_path, monkeypatch):
    study = bound_study_opened_by_the_person(tmp_path, monkeypatch)
    code, payload, err = automatic(study)
    assert code == 0, (payload, err)
    assert payload["stopped"]["reason"] == "end", payload["stopped"]
    assert [line["step"] for line in payload["decisions"]] == ["conclusion"]
    # Once the final test is opened, a hand-back no longer announces its opening.
    change(study, "accompanied", "I take the decisions back.", "take-over")
    code, payload, err = run_json(
        "journey", "answer", "--study", study, "--pause", "decision_authority", "--option", "automatic", "--words", HANDED_BACK,
        "--channel", "chat_relayed", "--read-sequence", write_journal.write_sequence(study), "--request-id", "hand-back-after-opening",
    )
    assert code == 0, (payload, err)
    assert "final test" not in payload["recorded"]


def test_after_the_person_opens_the_final_test_a_hand_back_no_longer_announces_an_opening(tmp_path, monkeypatch):
    study = bound_study_opened_by_the_person(tmp_path, monkeypatch)
    # Opened by the person, before any fit read its rows.
    code, payload, err = run_json(
        "journey", "answer", "--study", study, "--pause", "decision_authority", "--option", "automatic", "--words", HANDED_BACK,
        "--channel", "chat_relayed", "--read-sequence", write_journal.write_sequence(study), "--request-id", "hand-back-after-human-opening",
    )
    assert code == 0, (payload, err)
    assert "final test" not in payload["recorded"]