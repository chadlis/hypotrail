"""Check the prediction moment pause after a native data-card Decision."""

from contextlib import contextmanager
import json

import pytest

from _study_helpers import ROOT, run_cli, run_json, without_path_words
from test_tabular_init import initialize, inputs, members_ref

from hypotrail.core import decisions, lock, write_journal


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/02-prediction_time-pause.json"


def _continue_from_data_card(folder, inputs):
    spec = initialize(inputs, folder)["study"]
    code, first, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert first["steps"]["current"] == {"step": "discover_data", "n": 1}
    assert first["steps"]["total"] == 14
    pause = first["pause"]
    code, response, err = run_json(
        "decide", "--study", folder, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:discover_data", "--option-id", "continue", "--question", pause["question"],
        "--option", pause["options"][0]["label"], "--artifact", spec["revision"],
        "--request-id", "synthetic-data-card-continue", "--read-sequence", first["write_sequence"],
    )
    assert code == 0 and err == ""
    assert response["decision"]["author"] == "proxy"
    return spec


def test_current_prediction_time_matches_the_approved_english_pause(tmp_path, inputs, monkeypatch):
    folder = tmp_path / "study"
    spec = _continue_from_data_card(folder, inputs)
    (folder / members_ref(spec)["path"]).unlink()
    entries = write_journal.entries(folder)

    def fail_lock(*_args, **_kwargs):
        raise AssertionError("Reading the prediction moment must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    monkeypatch.setattr(lock, "is_held", fail_lock)
    code, output, err = run_cli("journey", "--study", folder, "--part", "pause", "--json")
    assert code == 0 and err == ""
    assert len(output.encode("utf-8")) <= 6000
    read = json.loads(output)
    expected = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    old_pause = expected["pause"]
    assert read["steps"]["current"] == {"step": "prediction_time", "n": 2}
    assert read["steps"]["list"][0]["state"] == "done"
    code, path, err = run_json("journey", "--study", folder, "--part", "path")
    assert code == 0 and err == ""
    code, full, err = run_json("journey", "--study", folder, "--part", "all")
    assert code == 0 and err == ""
    assert len(path["steps"]["list"]) == 14
    assert path["steps"] == full["steps"]
    assert without_path_words(read["steps"]) == without_path_words({**path["steps"], "list": path["steps"]["list"][:2]})
    assert read["steps"]["recap"] == expected["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**old_pause["position"], "n": 2}
    assert pause["kind"] == old_pause["kind"]
    assert pause["question"] == old_pause["question"]
    assert pause["options"] == [
        {
            "id": option, "label": old_pause["option_labels"][option],
            "recommended": option == old_pause["recommended_option"],
            **({"description": old_pause["proposal_text"]} if option == "adopt" else {}),
        }
        for option in old_pause["options"]
    ]
    assert pause["value"]["id"] == "declared"
    assert "".join(segment["text"] for segment in pause["value"]["words"]) == old_pause["proposal_text"]
    transcript = json.loads(REFERENCE.with_name("02-prediction_time.chat.json").read_bytes())
    proposal, = (part["text"] for turn in transcript for part in turn.get("parts", [])
                 if part.get("text", "").startswith("Proposal on the "))
    assert pause["proposal"] == [{"text": expected["junior_digest"]}] == [{"text": proposal}]
    assert pause["digest"] == []
    picker, = (turn for turn in transcript if turn.get("kind") == "decision")
    paragraphs = [part["text"] for part in picker["explain"] if part["k"] == "eng"]
    assert "".join(segment["text"] for segment in pause["explain"]) == "\n\n".join(paragraphs)
    assert pause["cited_ids"] == [spec["revision"]]
    assert write_journal.entries(folder) == entries


@pytest.mark.parametrize("tutorial_decision", (None, "Compare estimates for a synthetic teaching Case"))
def test_prediction_explanation_uses_only_the_declared_teaching_decision(tmp_path, inputs, tutorial_decision):
    _, workload, _ = inputs
    declaration = json.loads(workload.read_bytes())
    declaration.pop("tutorial_decision", None)
    if tutorial_decision is not None:
        declaration["tutorial_decision"] = {
            "value": tutorial_decision, "status": "scenario_assumption", "source": "Synthetic test fixture",
        }
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    study = tmp_path / "study"
    initialized = _continue_from_data_card(study, inputs)
    assert initialized["question"] == declaration["brief"]["decision"]

    workload.unlink()
    code, response, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == "", response
    explain = "".join(segment["text"] for segment in response["pause"]["explain"])
    expected = tutorial_decision or "not stated by the case"
    assert f"In this case the decision is: {expected}." in explain
    assert declaration["brief"]["decision"] not in explain


def _prediction_time_arguments(folder, read, **overrides):
    pause = read["pause"]
    fields = {
        "question-id": "journey:prediction_time", "option-id": "declared", "question": pause["question"],
        "option": pause["options"][0]["label"], "artifact": pause["cited_ids"][0],
        "request-id": "synthetic-prediction-time-decide", "read-sequence": read["write_sequence"],
    }
    fields.update(overrides)
    return (
        "decide", "--study", folder, "--author", "proxy", "--source", "Synthetic test fixture",
        *(arg for name, value in fields.items() for arg in (f"--{name}", value)),
    )


def test_default_prediction_time_uses_the_existing_proxy_writer(tmp_path, inputs):
    folder = tmp_path / "study"
    spec = _continue_from_data_card(folder, inputs)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    entries = write_journal.entries(folder)
    pause = read["pause"]
    assert pause["id"] == "prediction_time" and pause["value"]["id"] == "declared"

    args = _prediction_time_arguments(folder, read)
    code, output, err = run_json(*args)
    assert code == 0 and err == ""
    recorded = output["decision"]
    assert not output["replayed"]
    assert {
        key: recorded[key]
        for key in ("author", "question_id", "option_id", "question", "option", "cited_ids", "revision", "words")
    } == {
        "author": "proxy", "question_id": "journey:prediction_time", "option_id": "declared",
        "question": pause["question"], "option": "I adopt this decision",
        "cited_ids": [spec["revision"]], "revision": spec["revision"], "words": None,
    }
    written = write_journal.entries(folder)
    assert written[:-2] == entries
    assert [entry["phase"] for entry in written[-2:]] == ["begin", "end"]
    assert all(entry["command"] == "decide" for entry in written[-2:])

    code, current, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert current["steps"]["list"][1]["state"] == "done"
    assert current["steps"]["list"][1]["decision"]["decision_id"] == recorded["decision_id"]
    assert current["pause"]["id"] == "feature_availability" and current["pause"]["kind"] == "decision"

    code, review, err = run_json("journey", "--study", folder, "--part", "pause", "--step", "feature_availability")
    assert code == 0 and err == ""
    assert review["pause"]["kind"] == "decision" and review["pause"]["value"]["id"] == "keep:[]"
    assert review["pause"]["question"] == current["pause"]["question"]
    assert review["pause"]["cited_ids"] == [spec["revision"]]
    assert write_journal.entries(folder) == written

    code, replay, err = run_json(*args)
    assert code == 0 and err == ""
    assert replay == {**output, "replayed": True}
    code, conflict, _ = run_json(*_prediction_time_arguments(folder, read, option="Synthetic different label"))
    assert code != 0 and conflict["error"]["code"] == "REQUEST_CONFLICT"
    code, off_current, _ = run_json(*_prediction_time_arguments(folder, read, **{
        "request-id": "synthetic-prediction-time-off-current", "read-sequence": current["write_sequence"],
    }))
    assert code != 0 and "current journey step" in off_current["error"]["message"]
    assert write_journal.entries(folder) == written


def test_prediction_time_rejects_wrong_value_text_citations_and_stale_sequence(tmp_path, inputs):
    folder = tmp_path / "study"
    spec = _continue_from_data_card(folder, inputs)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    entries = write_journal.entries(folder)
    workload_id = next(item["artifact_id"] for item in spec["artifacts"] if item["ref"]["role"] == "tabular_workload")
    for fields, message in (
        ({"option-id": "adopt"}, "recordable option"),
        ({"question": "Synthetic different question"}, "text of the current journey question"),
        ({"option": "Synthetic different label"}, "label of the current journey option"),
        ({"artifact": workload_id}, "must cite the current journey proposal"),
    ):
        code, reply, _ = run_json(*_prediction_time_arguments(folder, read, **fields))
        assert code != 0 and reply["error"]["code"] == "INVALID_ARGUMENTS"
        assert message in reply["error"]["message"]
        assert write_journal.entries(folder) == entries

    code, reply, _ = run_json(*_prediction_time_arguments(folder, read, **{"read-sequence": read["write_sequence"] - 2}))
    assert code != 0 and reply["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(folder) == entries


def test_prediction_time_chat_refuses_an_unknown_value(tmp_path, inputs, monkeypatch):
    folder = tmp_path / "study"
    _continue_from_data_card(folder, inputs)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    pause = read["pause"]
    assert pause["id"] == "prediction_time"
    entries = write_journal.entries(folder)
    args = (
        "journey", "answer", "--study", folder, "--pause", pause["id"], "--option", "adopt", "--channel", "chat_choice",
        "--request-id", "synthetic-prediction-time-adopt", "--read-sequence", read["write_sequence"],
    )
    def prepare_only(_study, *, prepare_answer, **_):
        prepare_answer(None)
        pytest.fail("An unknown value must be refused before a Decision is prepared")

    monkeypatch.setattr(decisions, "decide", prepare_only)
    code, reply, _ = run_json(*args, "--value", "synthetic-unknown-value")
    assert code != 0 and reply["error"]["code"] == "OPTION_NOT_OFFERED"
    assert write_journal.entries(folder) == entries


@pytest.mark.parametrize(("typed_words", "basis"), (
    (None, "endorsed"),
    ("I confirm the technical characteristics.\n", "restated"),
))
def test_prediction_time_chat_adopts_and_replays_the_approved_proposal(tmp_path, inputs, monkeypatch, typed_words, basis):
    folder = tmp_path / "study"
    spec = _continue_from_data_card(folder, inputs)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    pause = read["pause"]
    approved = json.loads(REFERENCE.with_name("02-prediction_time.chat.json").read_bytes())[-1]["record"]
    entries = write_journal.entries(folder)
    record = None

    def capture_only(_study, *, prepare_answer, **_):
        nonlocal record
        prepared = prepare_answer(record)
        if record is not None:
            assert all(record[key] == value for key, value in prepared.items())
            return record, True
        assert prepared["question_id"] == "journey:prediction_time"
        assert prepared["option_id"] == "declared"
        assert prepared["question"] == pause["question"]
        assert prepared["cited_ids"] == [spec["revision"]]
        record = {
            **prepared, "decision_id": "synthetic-prediction-time-chat", "revision": spec["revision"],
            "write_sequence": read["write_sequence"] + 1,
        }
        return record, False

    monkeypatch.setattr(decisions, "decide", capture_only)
    args = (
        "journey", "answer", "--study", folder, "--pause", "prediction_time", "--option", "adopt",
        "--request-id", "synthetic-prediction-time-chat", "--read-sequence", read["write_sequence"],
    )
    if typed_words is None:
        args += ("--channel", "chat_choice")
        words, mode = approved["capturedWords"], "picked"
    else:
        args += ("--channel", "chat_relayed", "--value", "declared", "--words", typed_words)
        words, mode = typed_words, "typed"
    code, accepted, err = run_json(*args)
    assert code == 0 and err == ""
    assert accepted["decision"]["words"]["texts"] == [words]
    assert accepted["recorded"] == (
        f'Recorded · Prediction moment · {approved["value"]} · your words: "{words}" · {basis} · guided · '
        f'{mode} in the chat, relayed, not authenticated'
    )
    code, repeated, err = run_json(*args)
    assert code == 0 and err == "" and repeated["replayed"]
    assert repeated["recorded"] == accepted["recorded"]
    history = decisions.history

    def with_stale_data_decision(study, *, question_id=None):
        records = history(study, question_id=question_id)
        if question_id == "journey:discover_data":
            return [{**record, "applies": False} for record in records]
        return records

    with monkeypatch.context() as stale:
        stale.setattr(decisions, "history", with_stale_data_decision)
        code, historical, err = run_json(*args)
        assert code == 0 and err == "" and historical["replayed"]
        assert historical["recorded"] == accepted["recorded"]
        assert historical["pause"]["id"] == "discover_data"
    code, reply, _ = run_json(*args, "--value", "synthetic-other-value")
    assert code != 0 and reply["error"]["code"] == "REQUEST_CONFLICT"
    assert write_journal.entries(folder) == entries


def test_prediction_time_is_rechecked_after_acquiring_the_writer_lock(tmp_path, inputs, monkeypatch):
    folder = tmp_path / "study"
    _continue_from_data_card(folder, inputs)
    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    real_lock = lock.writer_lock
    before = write_journal.entries(folder)

    @contextmanager
    def intervene(study):
        with monkeypatch.context() as nested:
            nested.setattr(lock, "writer_lock", real_lock)
            code, accepted, err = run_json(*_prediction_time_arguments(folder, read))
            assert code == 0 and err == "" and not accepted["replayed"]
        with real_lock(study):
            yield

    monkeypatch.setattr(lock, "writer_lock", intervene)
    code, refused, _ = run_json(*_prediction_time_arguments(folder, read, **{
        "request-id": "synthetic-interleaved-prediction-time",
        "read-sequence": read["write_sequence"] + 2,
    }))
    assert code != 0 and "current journey step" in refused["error"]["message"]
    assert write_journal.entries(folder)[:-2] == before
    assert write_journal.write_sequence(folder) == read["write_sequence"] + 2


def test_unbound_prediction_moment_remains_blocked(tmp_path, inputs):
    examples, declaration, members = inputs
    payload = json.loads(declaration.read_bytes())
    payload["prediction_moment"] = "Before an unrelated synthetic observation"
    declaration.write_text(json.dumps(payload), encoding="utf-8")
    folder = tmp_path / "study"
    _continue_from_data_card(folder, (examples, declaration, members))

    code, read, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert read["pause"]["id"] == "prediction_time"
    assert read["pause"]["kind"] == "blocked"
    assert not read["pause"]["options"]
    assert read["pause"]["value"] is None
