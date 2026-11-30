"""Exercise the journey answer writer on synthetic Studies."""

from pathlib import Path

import pytest

from _study_helpers import run_json
from test_decide_journey import first_pause
from test_tabular_init import inputs

from hypotrail.core import canonical, lock, write_journal


def answer_arguments(folder, read, **overrides):
    options = {
        "study": folder,
        "pause": read["pause"]["id"],
        "option": "continue",
        "channel": "chat_choice",
        "read_sequence": read["write_sequence"],
        "request_id": "synthetic-journey-answer",
        **overrides,
    }
    return (
        "journey", "answer",
        *(arg for name, value in options.items() if value is not None for arg in (f"--{name.replace('_', '-')}", value)),
    )


def snapshot(folder: Path):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@pytest.mark.parametrize(("channel", "words", "mode"), [
    ("chat_choice", (), "picked"),
    ("chat_relayed", (" Proceed.\n", "Keep this exactly."), "typed"),
])
def test_answer_records_the_persons_words_and_returns_the_next_pause(first_pause, channel, words, mode):
    folder, read = first_pause
    offered = read["pause"]
    label = offered["options"][0]["label"]
    expected_words = list(words) or [label]
    args = (*answer_arguments(folder, read, channel=channel), *(arg for word in words for arg in ("--words", word)))

    code, reply, err = run_json(*args)
    assert code == 0 and err == ""
    assert reply["ok"] is True and reply["replayed"] is False
    decision = reply["decision"]
    assert decision["schema_version"] == "decision/2"
    assert decision["author"] == "human"
    assert decision["question_id"] == f"journey:{offered['id']}"
    assert decision["option_id"] == "continue"
    assert decision["question"] == offered["question"]
    assert decision["option"] == label
    assert decision["cited_ids"] == offered["cited_ids"]
    assert decision["words"] == {
        "texts": expected_words, "channel": channel, "by": None, "authenticated": False,
    }
    assert reply["recorded"].startswith("Recorded · Data · ")
    assert all(word in reply["recorded"] for word in expected_words)
    assert reply["recorded"].endswith(f"guided · {mode} in the chat, relayed, not authenticated")
    assert reply["panel_line"] is None
    code, after, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert after["steps"]["current"] == {"step": "prediction_time", "n": 2}
    assert reply["pause"] == after["pause"]
    assert reply["then"] == after["pause"]["then"] == reply["pause"]["then"]
    assert reply["then"]["text"] != offered["then"]["text"]
    assert [entry["command"] for entry in write_journal.entries(folder)[-2:]] == ["decide", "decide"]

    before_replay = snapshot(folder)
    code, replay, err = run_json(*args)
    assert code == 0 and err == ""
    assert replay == {**reply, "replayed": True}
    assert snapshot(folder) == before_replay


@pytest.mark.parametrize(("overrides", "extra", "refusal"), [
    ({"pause": None}, (), "ARGUMENTS_NOT_VALID"),
    ({"read_sequence": "mistyped", "pause": "old", "option": "change"}, (), "ARGUMENTS_NOT_VALID"),
    ({"channel": "unknown"}, (), "ARGUMENTS_NOT_VALID"),
    ({"channel": "chat_relayed", "pause": "old"}, ("--words", "x" * 8000, "--words", "y" * 8001), "ARGUMENTS_NOT_VALID"),
    ({"pause": "old", "option": "change"}, (), "PAUSE_NOT_WAITING"),
    ({"option": "change", "value": "unsupported"}, (), "OPTION_RECORDS_NOTHING"),
    ({"option": "explain"}, (), "OPTION_RECORDS_NOTHING"),
    ({"option": "adopt"}, (), "OPTION_NOT_OFFERED"),
    ({"value": "unsupported"}, (), "OPTION_NOT_OFFERED"),
])
def test_refusals_win_in_order_without_taking_the_lock(first_pause, monkeypatch, overrides, extra, refusal):
    folder, read = first_pause
    before = snapshot(folder)

    def fail_lock(*_args, **_kwargs):
        pytest.fail("The journey answer refusal must come before the lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    code, reply, _ = run_json(*answer_arguments(folder, read, **overrides), *extra)
    assert code != 0 and reply["error"]["code"] == refusal
    assert snapshot(folder) == before


@pytest.mark.parametrize("pause", [None, "model_variant"])
def test_missing_study_precedes_invalid_arguments(first_pause, pause):
    folder, read = first_pause
    missing = folder.parent / "missing"
    code, reply, _ = run_json(*answer_arguments(missing, read, pause=pause, read_sequence="mistyped"))
    assert code != 0 and reply["error"]["code"] == "STUDY_NOT_FOUND"
    assert not missing.exists()


@pytest.mark.parametrize("flag", ["--pause", "--option", "--value", "--words", "--channel", "--read-sequence", "--request-id"])
def test_a_known_flag_without_its_value_reaches_the_ordered_refusal(first_pause, flag):
    folder, read = first_pause
    name = flag[2:].replace("-", "_")
    before = snapshot(folder)
    code, reply, _ = run_json(*answer_arguments(folder, read, **{name: None}), flag)
    assert code != 0 and reply["error"]["code"] == "ARGUMENTS_NOT_VALID"
    assert snapshot(folder) == before


def test_missing_study_precedes_a_flag_without_its_value(first_pause):
    folder, read = first_pause
    missing = folder.parent / "missing"
    code, reply, _ = run_json(*answer_arguments(missing, read, pause=None), "--pause")
    assert code != 0 and reply["error"]["code"] == "STUDY_NOT_FOUND"
    assert not missing.exists()


def test_an_unsupported_track_precedes_invalid_arguments(first_pause):
    folder, read = first_pause
    path = folder / "study.json"
    spec = canonical.loads(path.read_bytes())
    spec.update(domain="regression", workload="bike_day", artifacts=[])
    path.write_bytes(canonical.dumps(spec))
    before = snapshot(folder)
    code, reply, _ = run_json(*answer_arguments(folder, read, pause=None, read_sequence="mistyped"))
    assert code != 0 and reply["error"]["code"] == "NO_JOURNEY"
    assert snapshot(folder) == before


def test_stale_sequence_and_completed_pause_leave_the_study_unchanged(first_pause):
    folder, read = first_pause
    with write_journal.writing(folder, "report", "synthetic-prior-request") as writing:
        writing.begin()
    before = snapshot(folder)
    code, reply, _ = run_json(*answer_arguments(folder, read))
    assert code != 0 and reply["error"]["code"] == "STUDY_CHANGED"
    assert snapshot(folder) == before

    code, _, err = run_json(*answer_arguments(folder, read, read_sequence=read["write_sequence"] + 2))
    assert code == 0 and err == ""
    before = snapshot(folder)
    code, reply, _ = run_json(*answer_arguments(folder, read, request_id="synthetic-new-answer"))
    assert code != 0 and reply["error"]["code"] == "PAUSE_NOT_WAITING"
    assert snapshot(folder) == before


@pytest.mark.parametrize(("overrides", "words"), [
    ({"option": "explain"}, ()),
    ({"pause": "prediction_time"}, ()),
    ({"value": "synthetic-alternative"}, ()),
    ({"channel": "chat_relayed"}, ("--words", "A changed reply.")),
])
def test_a_changed_request_id_reuse_refuses_without_writing(first_pause, overrides, words):
    folder, read = first_pause
    code, _, err = run_json(*answer_arguments(folder, read))
    assert code == 0 and err == ""
    before = snapshot(folder)
    code, reply, _ = run_json(*answer_arguments(folder, read, **overrides), *words)
    assert code != 0 and reply["error"]["code"] == "REQUEST_CONFLICT"
    assert snapshot(folder) == before


@pytest.mark.parametrize(("pause_id", "kind", "option", "refusal"), [
    ("discover_data", "action", "change", "PAUSE_NOT_WAITING"),
    ("model_variant", "blocked", "explain", "PAUSE_NOT_WAITING"),
    ("model_variant", "decision", "change", "OPTION_RECORDS_NOTHING"),
    ("model_variant", "decision", "explain", "OPTION_RECORDS_NOTHING"),
    ("model_variant", "decision", "adopt", "OPTION_NOT_OFFERED"),
])
def test_variant_chat_refusals_precede_a_stale_sequence_and_busy_lock(first_pause, monkeypatch, pause_id, kind, option, refusal):
    from hypotrail.ml.tabular import journey

    folder, read = first_pause
    pause = {**read["pause"], "id": pause_id, "kind": kind}
    monkeypatch.setattr(journey, "read", lambda *args, **kwargs: {"pause": pause})
    args = answer_arguments(folder, read, pause="model_variant", option=option, value="unoffered", read_sequence=0)
    before = snapshot(folder)
    with lock.writer_lock(folder):
        code, result, _ = run_json(*args)
        assert code != 0 and result["error"]["code"] == refusal
    code, result, _ = run_json(*args)
    assert code != 0 and result["error"]["code"] == refusal
    assert snapshot(folder) == before


def test_variant_chat_checks_the_pause_again_under_lock(first_pause, monkeypatch):
    from hypotrail.ml.tabular import journey

    folder, read = first_pause
    offered = {
        **read["pause"], "id": "model_variant", "kind": "decision",
        "options": [{"id": "adopt", "label": "Adopt the synthetic proposal"}], "value": {"id": "synthetic-selection"},
    }
    locks = []

    def current(*args, **kwargs):
        locks.append(lock.is_held(folder))
        return {"pause": read["pause"] if locks[-1] else offered}

    monkeypatch.setattr(journey, "read", current)
    before = snapshot(folder)
    code, result, _ = run_json(*answer_arguments(folder, read, pause="model_variant", option="adopt"))
    assert code != 0 and result["error"]["code"] == "PAUSE_NOT_WAITING"
    assert locks == [False, True]
    assert snapshot(folder) == before


@pytest.mark.parametrize("same_request", [True, False])
def test_variant_chat_rechecks_request_ownership_after_concurrent_receipt(first_pause, monkeypatch, same_request):
    from _study_helpers import seed_variant_proxy
    from hypotrail.ml.tabular import journey, models_records

    folder, read = first_pause
    request_id = "synthetic-variant-chat-race"

    def concurrent_receipt(*args, **kwargs):
        entries = models_records.owned_journal(folder)
        concurrent_id = request_id if same_request else "synthetic-other-request"
        seed_variant_proxy(folder, concurrent_id, read["write_sequence"], {
            "question_id": "journey:model_variant", "option_id": "synthetic-selection",
            "question": "Which synthetic variant?", "option": "Adopt the synthetic proposal",
            "author": "proxy", "source": "Synthetic fixture", "words": None, "cited_ids": read["pause"]["cited_ids"],
        })
        models_records.owned_decision_claim(folder, concurrent_id, entries, models_records.owned_decisions(folder))
        pytest.fail("The concurrent Decision must exceed the captured journal")

    monkeypatch.setattr(journey, "read", concurrent_receipt)
    code, result, _ = run_json(*answer_arguments(folder, read, pause="model_variant", option="adopt", request_id=request_id))
    assert code != 0
    assert result["error"]["code"] == ("REQUEST_CONFLICT" if same_request else "ARTIFACT_INTEGRITY")
    assert len(write_journal.entries(folder)) == read["write_sequence"] + 2


def test_model_choice_chat_requires_explicit_selection_and_rechecks_words(first_pause, monkeypatch):
    from hypotrail.ml.tabular import journey

    folder, read = first_pause
    calls = []
    question = "Synthetic model selection.\n\nDo you adopt this decision?"
    offered = {**read["pause"], "id": "model_choice", "kind": "decision", "question": question,
               "options": [{"id": "adopt", "label": "Adopt"}], "value": {"id": "fit.linear"}}

    def current(*args, **kwargs):
        calls.append((lock.is_held(folder), kwargs.get("value"), kwargs.get("model_preflight")))
        return {"pause": offered}

    monkeypatch.setattr(journey, "read", current)
    args = answer_arguments(folder, read, pause="model_choice", option="adopt", read_sequence=0)
    with lock.writer_lock(folder):
        code, result, _ = run_json(*args)
    assert code != 0 and result["error"]["code"] == "OPTION_NOT_OFFERED"
    assert calls == [(True, None, True)]
    calls.clear()
    code, result, _ = run_json(*args, "--value", "fit.linear")
    assert code != 0 and result["error"]["code"] == "STUDY_CHANGED"
    assert calls == [(False, "fit.linear", True)]


def test_model_choice_chat_relays_whole_words_and_matches_only_the_selected_fit(first_pause, monkeypatch):
    from hypotrail.core import decisions
    from hypotrail.ml.tabular import journey

    folder, read = first_pause
    pause = {
        **read["pause"], "id": "model_choice", "kind": "decision",
        "question": "Choose the mean baseline.\n\nDo you adopt this decision?",
        "options": [{"id": "adopt", "label": "I adopt this decision"}], "value": {"id": "fit.baseline"},
    }
    record = None
    before = snapshot(folder)

    def capture(study, *, prepare, step, selected, request_id, **kwargs):
        nonlocal record
        assert step == "model_choice"
        if record is not None:
            return decisions.match_recorded_decision(prepare, request_id, record), True
        assert selected == "fit.baseline"
        record = {**prepare(None, pause), "decision_id": "synthetic-captured-model-choice"}
        return record, False

    monkeypatch.setattr(journey, "_write_model_decision", capture)
    monkeypatch.setattr(journey, "read", lambda *args, **kwargs: {**read, "pause": {**pause, "kind": "blocked"}})
    words = ("Keep this synthetic baseline.\n", "Preserve the second line whole.")
    args = (*answer_arguments(folder, read, pause="model_choice", option="adopt", channel="chat_relayed",
                              value="fit.baseline"), *(arg for text in words for arg in ("--words", text)))
    code, receipt, err = run_json(*args)
    assert code == 0 and not err
    assert receipt["decision"]["words"] == {"channel": "chat_relayed", "texts": list(words), "by": None, "authenticated": False}
    assert "Choose the mean baseline." in receipt["recorded"] and "\n".join(words) in receipt["recorded"]
    code, replay, err = run_json(*args)
    assert code == 0 and not err and replay["replayed"] and replay["decision"] == receipt["decision"]
    for changed in [("--value", "fit.linear"), ("--words", "Changed")]:
        code, denied, _ = run_json(*args, *changed)
        assert code != 0 and denied["error"]["code"] == "REQUEST_CONFLICT"
    assert snapshot(folder) == before


@pytest.mark.parametrize(("closed_question", "requires_selection"), [
    ("Do you adopt this decision?", True),
    ("Do you confirm the variant to compare again?", False),
])
def test_tuned_variant_replay_preserves_initial_or_reconfirmed_choice(first_pause, monkeypatch, closed_question, requires_selection):
    from hypotrail.core import decisions
    from hypotrail.ml.tabular import journey

    study, read = first_pause
    selected = 'variants:["ridge_nested_cv"]'
    label = "I adopt this decision"
    question = f"penalty chosen by nested cross-validation\n\n{closed_question}"
    pause = {**read["pause"], "id": "model_variant", "kind": "decision", "question": question,
             "options": [{"id": "adopt", "label": label}], "value": {"id": selected}}
    captured = None

    def capture(_study, *, prepare, request_id, **kwargs):
        nonlocal captured
        if captured is not None:
            return decisions.match_recorded_decision(prepare, request_id, captured), True
        captured = {**prepare(None, pause), "decision_id": "synthetic-captured-tuned"}
        return captured, False

    monkeypatch.setattr(journey, "_write_model_decision", capture)
    args = dict(step="model_variant", request_id="synthetic-tuned-replay", read_sequence=read["write_sequence"],
                option="adopt", channel="chat_relayed", words=["Synthetic reply kept whole."])
    original, replayed = journey.record_model_choice(study, **args, value=selected if requires_selection else None)
    assert not replayed
    assert journey.record_model_choice(study, **args, value=selected) == (original, True)
    if requires_selection:
        from hypotrail.core.errors import HypotrailError
        with pytest.raises(HypotrailError) as denied:
            journey.record_model_choice(study, **args, value=None)
        assert denied.value.code == "REQUEST_CONFLICT"
    else:
        assert journey.record_model_choice(study, **args, value=None) == (original, True)
