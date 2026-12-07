"""Review and change afterwards (chadlis/hypotrail#631): after `journey automatic` went to the end, the person adopts or changes each
default of the review queue from the chat's pause; a change names what no longer applies and offers to redo it, and the history is only
appended to. A journey test without a model: every write goes through the CLI the chat's tools call.
"""

import shutil

import pytest
from _study_helpers import run_json
from test_journey_automatic_authority import automatic, defaults, files, study_created_with

from hypotrail.core import decisions, write_journal
from hypotrail.core import journey as guide
from hypotrail.ml.tabular import final_test

KEEP = "I keep this one."


@pytest.fixture(scope="module")
def ended(tmp_path_factory):
    """A Study created with the automatic decision authority, which `journey automatic` took to the end; each test works on a copy."""
    with pytest.MonkeyPatch.context() as patch:
        study = study_created_with(tmp_path_factory.mktemp("ended"), patch, "--decision-authority", "automatic")
        code, payload, err = automatic(study)
        assert code == 0 and payload["stopped"]["reason"] == "end", (payload, err)
        yield study


@pytest.fixture
def study(ended, tmp_path):
    copy = tmp_path / "study"
    shutil.copytree(ended, copy)
    return copy


def pause_read(study, *selectors):
    code, read, err = run_json("journey", "--study", study, "--part", "pause", *selectors)
    assert code == 0, (read, err)
    return read


def answer(study, read, words, request_id, *extra):
    return run_json(
        "journey", "answer", "--study", study, "--pause", read["pause"]["id"], "--option", "adopt", *extra, "--words", words,
        "--channel", "chat_relayed", "--read-sequence", read["write_sequence"], "--request-id", request_id,
    )


def adopt_until(study, step):
    """Adopt each default of the queue in the person's words, in the queue's order, until `step`'s review is the pause."""
    for _ in range(20):
        read = pause_read(study)
        if read["pause"]["id"] == step:
            return read
        # The Write sequence keeps each request ID new across calls, so no adoption replays an earlier one.
        code, payload, err = answer(study, read, KEEP, f"keep-{read['write_sequence']}")
        assert code == 0, (payload, err)
    raise AssertionError(f"no review of {step}")


def change(study, read, value, words, request_id):
    """Read the alternative back at the current pause, as the chat does after "Change something", then adopt it in the person's words."""
    selected = pause_read(study, "--step", "current", "--value", value)
    assert selected["pause"]["automatic_review"] and selected["write_sequence"] == read["write_sequence"]
    code, payload, err = answer(study, read, words, request_id, "--value", value)
    assert code == 0, (payload, err)
    return selected, payload


def audit_decisions(study) -> dict:
    code, read, err = run_json("journey", "--study", study, "--part", "audit")
    assert code == 0, (read, err)
    return {decision["decision_id"]: decision for line in read["audit"] for decision in line["decisions"]}


def journal_and_decisions(study) -> tuple:
    entries = write_journal.entries(study)
    decided = {path: content for path, content in files(study).items() if path.startswith("decisions/")}
    return entries, decided


def assert_only_appended(before, study):
    entries, decided = journal_and_decisions(study)
    assert entries[:len(before[0])] == before[0]
    assert {path: decided.get(path) for path in before[1]} == before[1]
    assert len(decided) > len(before[1])


def test_each_default_of_the_queue_is_reviewed_from_the_pause_with_its_count_and_reason_the_opening_adopted_only(study):
    recorded = defaults(study)
    opening = final_test.recorded_opening(write_journal.entries(study))
    assert {"model_choice", "final_test", "conclusion"} <= {record["question_id"].removeprefix("journey:") for record in recorded}
    for index in range(len(recorded) + 2):
        read = pause_read(study)
        pause = read["pause"]
        if not pause.get("automatic_review"):
            break
        waiting = [record for record in recorded if record["decision_id"] in pause["cited_ids"]]
        assert len(waiting) == 1 and waiting[0]["question_id"] == f"journey:{pause['id']}"
        # The pause says how many defaults wait, names them in the ported line, and gives the engine's reason for this one.
        remaining = len(recorded) - index
        assert pause["review_queue"]["count"] == remaining
        assert pause["review_queue"]["line"].startswith(f"Decisions to review ({remaining}): ")
        assert pause["review_reason"] == waiting[0]["rationale"]["texts"][0]
        assert "no_longer_applies" not in pause  # every step still holds its default
        if pause["id"] == "final_test":
            assert "cannot be undone" in pause["change_note"]
            before = files(study)
            code, refusal, _ = answer(study, read, "Do not open it.", "undo-the-opening", "--value", "sealed")
            assert code == 2 and "cannot be undone" in refusal["error"]["message"], refusal
            assert files(study) == before
        if pause["id"] == "conclusion":
            offered = {option["id"] for option in pause["choice_options"]}
            assert waiting[0]["option_id"] not in offered and "inconclusive" in offered
            selected, payload = change(study, read, "inconclusive", "I find it inconclusive.", "change-conclusion")
            record = payload["decision"]
            assert (record["author"], record["source"], record["option_id"]) == ("human", guide.AUTOMATION_CHANGE_SOURCE, "inconclusive")
            assert record["option"] == selected["pause"]["conclusion_text"]
            assert waiting[0]["decision_id"] in record["cited_ids"]
            continue
        code, payload, err = answer(study, read, KEEP, f"keep-{index}")
        assert code == 0, (payload, err)
        assert payload["decision"]["source"] == guide.AUTOMATION_ADOPTION_SOURCE
    read = pause_read(study)
    assert read["automation"]["to_review"] == [] and read["pause"]["kind"] == "complete"
    assert final_test.recorded_opening(write_journal.entries(study)) == opening


def test_a_change_names_what_no_longer_applies_and_the_automatic_redo_only_appends_and_never_opens_the_final_test_again(study):
    read = adopt_until(study, "error_metric")
    replaced = {record["question_id"].removeprefix("journey:"): record for record in defaults(study)}
    opening = final_test.recorded_opening(write_journal.entries(study))
    before = journal_and_decisions(study)
    _, payload = change(study, read, "rmse", "I want the root mean squared error.", "change-measure")

    gone = payload.get("no_longer_apply")
    assert gone is not None, sorted(payload)
    named = [item["step"] for item in gone["steps"]]
    assert {"success_criterion", "model_choice", "final_test", "conclusion"} <= set(named)
    by_step = {item["step"]: item for item in gone["steps"]}
    assert by_step["final_test"]["decisions"] == [replaced["final_test"]["decision_id"]] and by_step["final_test"]["results"]
    assert all(item["name"] in gone["line"] for item in gone["steps"])
    assert "redo" in gone["redo"] and "is not opened again" in gone["redo"]
    assert_only_appended(before, study)

    # The earlier Decisions stay, marked as no longer applying.
    audited = audit_decisions(study)
    for step in ("error_metric", "success_criterion", "final_test", "conclusion"):
        assert audited[replaced[step]["decision_id"]]["step_applies"] is False, step
    assert audited[replaced["error_metric"]["decision_id"]]["automation_review"] == "reviewed"
    assert audited[replaced["split"]["decision_id"]]["step_applies"] is True

    # Under the automatic decision authority, the redo takes the engine's defaults again, up to the opened final test.
    before = journal_and_decisions(study)
    code, redo, err = automatic(study)
    assert code == 0, (redo, err)
    assert redo["stopped"]["reason"] == "final_test_opened", redo["stopped"]
    assert "is not opened again" in redo["stopped"]["line"]
    assert "success_criterion" in [line["step"] for line in redo["decisions"]]
    assert "final_test" not in [line["step"] for line in redo["decisions"]]
    assert_only_appended(before, study)
    assert final_test.recorded_opening(write_journal.entries(study)) == opening
    # A redone default takes the place of the earlier one, which leaves the queue; the new one waits for the person's review.
    redone = next(line["decision_id"] for line in redo["decisions"] if line["step"] == "success_criterion")
    assert audit_decisions(study)[replaced["success_criterion"]["decision_id"]]["automation_review"] == "superseded"
    waiting = [item["decision_id"] for item in pause_read(study)["automation"]["to_review"]]
    assert redone in waiting and replaced["success_criterion"]["decision_id"] not in waiting
    snapshot = files(study)
    code, again, _ = automatic(study)
    assert code == 0 and again["decisions"] == [] and files(study) == snapshot


def test_a_changed_model_choice_after_the_opening_is_redone_to_the_end_by_the_automatic_decision_authority(study):
    read = adopt_until(study, "model_choice")
    replaced = {record["question_id"].removeprefix("journey:"): record for record in defaults(study)}
    _, payload = change(study, read, "mean_baseline", "I keep the mean baseline.", "change-model")
    assert "conclusion" in [item["step"] for item in payload["no_longer_apply"]["steps"]]
    assert "engine's defaults" in payload["no_longer_apply"]["redo"]
    before = journal_and_decisions(study)
    code, redo, err = automatic(study)
    assert code == 0 and redo["stopped"]["reason"] == "end", (redo, err)
    assert [line["step"] for line in redo["decisions"]] == ["conclusion"]
    assert_only_appended(before, study)
    concluded = [record for record in decisions.history(study, question_id="journey:conclusion") if record["author"] == "proxy"]
    assert concluded[0]["decision_id"] == replaced["conclusion"]["decision_id"]
    assert concluded[-1]["option_id"] == "keep_baseline"
    waiting = [item["decision_id"] for item in pause_read(study)["automation"]["to_review"]]
    assert concluded[-1]["decision_id"] in waiting and replaced["conclusion"]["decision_id"] not in waiting
    # The reference is chosen: the conclusion's review offers no verdict that adopts the model.
    review = adopt_until(study, "conclusion")["pause"]
    assert review["value"]["id"] == "keep_baseline"
    assert [option["id"] for option in review["choice_options"]] == ["inconclusive"]


def test_a_default_whose_step_a_change_reopened_is_reviewed_as_no_longer_applying_and_offers_no_value_it_cannot_read(study):
    read = adopt_until(study, "error_metric")
    change(study, read, "rmse", "I want the root mean squared error.", "change-measure")
    opening = adopt_until(study, "final_test")["pause"]
    assert "no longer applies" in (opening.get("no_longer_applies") or "")
    conclusion = adopt_until(study, "conclusion")
    pause = conclusion["pause"]
    assert "no longer applies" in (pause.get("no_longer_applies") or "")
    # The conclusion step is not done, so no other verdict can be read back: none is offered.
    assert pause["choice_options"] == []
    code, refusal, _ = answer(study, conclusion, "It is inconclusive.", "refused-verdict", "--value", "inconclusive")
    assert code == 2 and refusal["error"]["code"] == "OPTION_NOT_OFFERED", refusal
