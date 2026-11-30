"""Check the first journey Decision through the ordinary Study writer."""

from contextlib import contextmanager

import pytest

from _study_helpers import run_json
from test_tabular_init import initialize, inputs

from hypotrail.core import lock, study_write, write_journal


@pytest.fixture
def first_pause(tmp_path, inputs):
    folder = tmp_path / "study"
    initialize(inputs, folder)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    return folder, read


def decide_arguments(
    folder, read, *, step="discover_data", option_id="continue", question=None, option=None,
    request_id="synthetic-journey-reply",
):
    pause = read["pause"]
    return (
        "decide", "--study", folder, "--author", "human",
        "--question-id", f"journey:{step}", "--option-id", option_id,
        "--question", question or pause["question"],
        "--option", option or pause["options"][0]["label"],
        "--artifact", pause["cited_ids"][0],
        "--request-id", request_id, "--read-sequence", read["write_sequence"],
    )


@pytest.mark.parametrize(("channel", "words"), [
    ("chat_choice", ("Let's continue",)),
    ("chat_relayed", ("Proceed with the study.", "Keep my wording.\n")),
])
def test_the_first_reply_records_words_and_updates_the_read(first_pause, channel, words):
    folder, read = first_pause
    arguments = (*decide_arguments(folder, read), "--channel", channel)
    for text in words:
        arguments += ("--words", text)
    code, result, err = run_json(*arguments)
    assert code == 0 and err == ""
    record = result["decision"]
    assert not result["replayed"]
    assert record["schema_version"] == "decision/2"
    assert record["question_id"] == "journey:discover_data"
    assert record["option_id"] == "continue"
    assert record["words"] == {"texts": list(words), "channel": channel, "by": None, "authenticated": False}
    assert len(write_journal.entries(folder)) == 4

    code, next_read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert next_read["steps"]["total"] == 14
    assert next_read["steps"]["current"] == {"step": "prediction_time", "n": 2}
    step = next_read["steps"]["list"][0]
    assert step["step"] == "discover_data"
    assert step["state"] == "done"
    assert step["decision"]["decision_id"] == record["decision_id"]
    assert step["decision"]["level"] == "relayed"

    code, replay, err = run_json(*arguments)
    assert code == 0 and err == ""
    assert replay["replayed"] and replay["decision"] == record
    assert len(write_journal.entries(folder)) == 4


@pytest.mark.parametrize(("override", "message"), [
    ({"step": "prediction_time"}, "current journey step"),
    ({"option_id": "explain", "option": "Explain first"}, "recordable option"),
    ({"question": "A different question"}, "text of the current journey question"),
    ({"option": "A different label"}, "label of the current journey option"),
])
def test_the_wrong_pause_or_option_is_refused_before_the_lock(first_pause, monkeypatch, override, message):
    folder, read = first_pause
    count = write_journal.write_sequence(folder)
    before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}

    def fail_lock(*_args, **_kwargs):
        pytest.fail("An invalid journey reply must be refused before taking the lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    code, output, _ = run_json(*decide_arguments(folder, read, **override))
    assert code != 0 and output["error"]["code"] == "INVALID_ARGUMENTS"
    assert message in output["error"]["message"]
    assert write_journal.write_sequence(folder) == count
    assert {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()} == before


def test_reusing_a_request_with_a_different_option_is_a_request_conflict(first_pause):
    folder, read = first_pause
    words = ("--channel", "chat_choice", "--words", "Let's continue")
    code, _, err = run_json(*decide_arguments(folder, read), *words)
    assert code == 0 and err == ""
    changed = decide_arguments(folder, read, option_id="explain", option="Explain first")
    code, result, _ = run_json(*changed, *words)
    assert code != 0 and result["error"]["code"] == "REQUEST_CONFLICT"
    assert write_journal.write_sequence(folder) == 4


def test_a_matching_reply_recorded_before_the_pause_read_is_replayed(first_pause, monkeypatch):
    folder, read = first_pause
    arguments = (*decide_arguments(folder, read), "--channel", "chat_choice", "--words", "Let's continue")
    real_lookup = study_write._has_recorded_request
    first_record = {}

    def intervening_request(study, request_id):
        already_recorded = real_lookup(study, request_id)
        if not already_recorded:
            with monkeypatch.context() as nested:
                nested.setattr(study_write, "_has_recorded_request", real_lookup)
                code, result, err = run_json(*arguments)
                assert code == 0 and err == ""
                first_record.update(result["decision"])
        return already_recorded

    monkeypatch.setattr(study_write, "_has_recorded_request", intervening_request)
    code, result, err = run_json(*arguments)
    assert code == 0 and err == ""
    assert result["replayed"] and result["decision"] == first_record
    assert write_journal.write_sequence(folder) == 4


def test_a_reply_cannot_record_after_the_step_changes_before_the_lock(first_pause, monkeypatch):
    folder, read = first_pause
    real_lock = lock.writer_lock

    @contextmanager
    def intervening_lock(study):
        with monkeypatch.context() as nested:
            nested.setattr(lock, "writer_lock", real_lock)
            first = decide_arguments(folder, read, request_id="synthetic-first-reply")
            code, _, err = run_json(*first, "--channel", "chat_choice", "--words", "Let's continue")
            assert code == 0 and err == ""
        with real_lock(study):
            yield

    monkeypatch.setattr(lock, "writer_lock", intervening_lock)
    future_read = {**read, "write_sequence": read["write_sequence"] + 2}
    second = decide_arguments(folder, future_read)
    code, result, _ = run_json(*second, "--channel", "chat_relayed", "--words", "Proceed.")
    assert code != 0 and result["error"]["code"] == "INVALID_ARGUMENTS"
    assert write_journal.write_sequence(folder) == 4


def test_explicit_criterion_review_requires_a_previous_adoption(first_pause):
    folder, current = first_pause
    code, reviewed, err = run_json("journey", "--study", folder, "--part", "pause", "--step", "success_criterion", "--value", "0.2")
    assert code == 0 and not err, reviewed
    proposal = reviewed["pause"]
    code, refused, _ = run_json(
        "decide", "--study", folder, "--author", "proxy", "--source", "Synthetic fixture",
        "--review-step", "success_criterion", "--question-id", "journey:success_criterion", "--option-id", proposal["value"]["id"],
        "--question", proposal["question"], "--option", proposal["options"][0]["label"], "--artifact", proposal["cited_ids"][0],
        "--read-sequence", current["write_sequence"], "--request-id", "synthetic-premature-criterion-review",
    )
    assert code != 0 and refused["error"]["code"] == "INVALID_ARGUMENTS"
    assert write_journal.write_sequence(folder) == current["write_sequence"]
