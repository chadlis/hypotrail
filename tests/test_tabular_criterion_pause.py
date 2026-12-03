"""Read and decide the native success criterion using a synthetic Study."""

import json

import pytest
from _parity_late_walk import answer, read_pause
from _study_helpers import ROOT, run_cli, run_json
from test_final_test_gate import _development_study, command, sequence
from test_tabular_error_metric_pause import _metric_arguments, _reach_error_metric
from test_tabular_feature_availability import _read
from test_tabular_split_pause import _advance

from hypotrail.core import decisions, deviations, lock, write_journal
from hypotrail.core import journey as guide
from hypotrail.ml.tabular import journey


REFERENCE = ROOT / "tests/fixtures/parity/reference-en"


def _reach_criterion(tmp_path, monkeypatch, measure, **export_options):
    study, spec = _reach_error_metric(tmp_path, monkeypatch, **export_options)
    proposal = _read(study, "pause", "--step", "error_metric", "--value", measure)
    code, reply, err = run_json(*_metric_arguments(study, proposal))
    assert code == 0 and err == "", reply
    assert reply["decision"]["author"] == "proxy"
    return study, spec


def _selected(study, share):
    return _read(study, "pause", "--step", "success_criterion", "--value", share)


def _select_current(study, share):
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--step", "current", "--value", share, "--json")
    assert code == 0 and err == "", raw
    assert len(raw.encode("utf-8")) <= 6000
    return json.loads(raw)


def _criterion_arguments(study, proposal, **overrides):
    pause = proposal["pause"]
    fields = {
        "question-id": "journey:success_criterion", "option-id": pause["value"]["id"],
        "question": pause["question"], "option": pause["options"][0]["label"], "artifact": pause["cited_ids"][0],
        "request-id": "synthetic-first-criterion", "read-sequence": proposal["write_sequence"],
    }
    fields.update(overrides)
    return (
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        *(arg for name, value in fields.items() for arg in (f"--{name}", value)),
    )


def _text(segments):
    return "".join(segment["text"] for segment in segments)


def test_current_criterion_matches_the_first_english_picker(tmp_path, monkeypatch):
    study, spec = _reach_criterion(tmp_path, monkeypatch, "mae")
    chat = json.loads((REFERENCE / "06-success_criterion.chat.json").read_bytes())
    picker, = (entry for entry in chat if entry.get("kind") == "choice")
    selected_picker, = (entry for entry in chat if entry.get("kind") == "decision")
    expected_explanation = "\n\n".join(part["text"] for part in selected_picker["explain"] if part["k"] == "eng")
    legacy = json.loads((REFERENCE / "06-success_criterion-pause.change.json").read_bytes())["before_proposal"]

    def snapshot():
        return {path.relative_to(study): path.read_bytes() for path in study.rglob("*") if path.is_file()}

    status = run_cli("status", "--study", study, "--since", 0, "--json")
    before = snapshot()

    def fail_lock(*_args, **_kwargs):
        pytest.fail("Reading the criterion must not take or probe the Study lock")

    with monkeypatch.context() as patch:
        patch.setattr(lock, "writer_lock", fail_lock)
        patch.setattr(lock, "is_held", fail_lock)
        code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == ""
    read = json.loads(raw)
    pause = read["pause"]
    assert pause["kind"] == picker["kind"] == "choice"
    assert pause["position"] == {**legacy["pause"]["position"], "n": 6}
    assert pause["question"] == picker["question"]
    assert pause["options"] == [
        {"id": option["id"], "label": option["label"], "recommended": option["rec"]} for option in picker["options"]
    ]
    assert [choice["value"] for choice in pause["choice_options"]] == [
        option["value"] for option in legacy["criterion_options"]["candidates"]
    ]
    assert pause["recommended"] == {"value_id": picker["captured"], "why": [{"text": legacy["recommended"]["why"]}]}
    assert _text(pause["digest"]) == legacy["junior_digest"] == chat[0]["parts"][1]["text"]
    assert _text(pause["explain"]) == "\n\n".join(part["text"] for part in picker["explain"] if part["k"] == "eng")
    assert pause["cited_ids"] == [spec["revision"]] and pause["value"] is None and pause["then"] is None
    assert read["steps"]["recap"] == legacy["plan_recap"]
    assert len(raw.encode("utf-8")) <= 6000
    full = _read(study, "path")["steps"]
    assert full == _read(study, "all")["steps"] and len(full["list"]) == full["total"] == 14
    assert read["steps"] == {**full, "list": full["list"][5:6]}

    for share, suffix in (("0.1", ""), ("0.2", ".20-percent")):
        previous = json.loads((REFERENCE / f"06-success_criterion-pause{suffix}.json").read_bytes())
        old = previous["summary"]["next_action"]["pause"]
        named = _selected(study, share)
        selected = named["pause"]
        assert selected["kind"] == old["kind"] == "decision"
        assert selected["position"] == {**old["position"], "n": 6}
        assert selected["question"] == old["question"]
        assert selected["options"] == [
            {
                "id": option, "label": old["option_labels"][option], "recommended": option == old["recommended_option"],
                **({"description": old["proposal_text"]} if option == "adopt" else {}),
            }
            for option in old["options"]
        ]
        assert selected["value"] == {"id": f"mae_reduction:{share}", "words": [{"text": old["proposal_text"]}]}
        with monkeypatch.context() as patch:
            patch.setattr(lock, "writer_lock", fail_lock)
            patch.setattr(lock, "is_held", fail_lock)
            native = _select_current(study, share)
        assert native["write_sequence"] == read["write_sequence"] and native["steps"] == read["steps"]
        native_pause = native["pause"]
        assert native == named
        assert _text(native_pause["explain"]) == expected_explanation
        assert _text(native_pause["proposal"]) == previous["summary"]["next_action"]["junior_digest"]
    assert _read(study)["pause"] == pause
    assert snapshot() == before
    assert run_cli("status", "--study", study, "--since", 0, "--json") == status


def test_current_choice_selector_preserves_preflight_and_standalone_review(tmp_path, monkeypatch):
    study, _ = _reach_error_metric(tmp_path, monkeypatch)
    before = write_journal.entries(study)
    early = run_cli("journey", "--study", study, "--part", "pause", "--step", "success_criterion", "--value", "0.2", "--json")

    def unexpected_read(*_args, **_kwargs):
        pytest.fail("This argument or standalone selection must refuse or resolve before that read")

    waiting_read = journey.read

    def read_without_the_value(*args, **kwargs):
        # A value at `current` is checked against the waiting pause's offer, read without it; no read takes the value.
        if kwargs.get("value") is not None:
            pytest.fail("An unoffered value must be refused before a read takes it")
        return waiting_read(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(journey, "read", read_without_the_value)
        for part, value in (("pause", "undeclared"), ("pause", "0.10"), ("pause", "0.1")):
            code, refusal, _ = run_json("journey", "--study", study, "--part", part, "--step", "current", "--value", value)
            assert code != 0 and refusal["error"]["code"] == "INVALID_ARGUMENTS"
    with monkeypatch.context() as patch:
        patch.setattr(journey, "read", unexpected_read)
        for part, value in (("cards", "0.1"),):
            code, refusal, _ = run_json("journey", "--study", study, "--part", part, "--step", "current", "--value", value)
            assert code != 0 and refusal["error"]["code"] == "INVALID_ARGUMENTS"
    with monkeypatch.context() as patch:
        patch.setattr(journey, "current_split", unexpected_read)
        assert run_cli("journey", "--study", study, "--part", "pause", "--step", "success_criterion", "--value", "0.2", "--json") == early
    code, refusal, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "current", "--value", "0.1")
    assert code != 0 and refusal["error"]["code"] == "INVALID_ARGUMENTS"
    assert write_journal.entries(study) == before


def test_a_named_value_preview_cannot_inherit_delegation(tmp_path, monkeypatch):
    study, _ = _reach_error_metric(tmp_path, monkeypatch)
    opts = ('journey', '--study', study, '--part', 'pause', '--value', 'mae', '--delegation')
    current = run_json(*opts, '--step', 'current')
    named = run_json(*opts, '--step', 'error_metric')
    assert current[0] == named[0] == 0
    assert current[1]['pause']['delegable'] is named[1]['pause']['delegable'] is False
    assert current == named

@pytest.mark.parametrize('selector', ['current', 'feature_availability'])
def test_a_selected_reply_refuses_an_offer_from_an_earlier_sequence(tmp_path, monkeypatch, selector):
    study, _ = _development_study(tmp_path, monkeypatch, opens=False)
    assert answer(study, read_pause(study), option='continue', request_id='review-read-data')[0] == 0
    chosen = command(
        'journey', 'answer', '--study', study, '--pause', 'prediction_time', '--option', 'adopt', '--delegated',
        '--channel', 'chat_relayed', '--words', 'Use your default.', '--read-sequence', str(sequence(study)),
        '--request-id', 'review-prediction',
    )['decision']
    n = sequence(study)
    original = journey.read
    with monkeypatch.context() as patch:
        def read_then_hold(*args, **kwargs):
            snapshot = original(*args, **kwargs)
            if kwargs.get('step', 'current') == 'current' and kwargs.get('value') is None and sequence(study) == n:
                assert snapshot['write_sequence'] == n and snapshot['pause']['id'] == 'feature_availability'
                deviations.record(study, text='Hold this choice until the cutoff is confirmed.', author='human',
                                  source=guide.CONDITION_SOURCE, cited_ids=[chosen['decision_id']],
                                  request_id='review-race-hold', read_sequence=n)
            return snapshot
        patch.setattr(journey, 'read', read_then_hold)
        code, result, _ = run_json('journey', '--study', study, '--part', 'pause', '--step', selector,
                                   '--value', 'keep:["acceleration"]')
    current = read_pause(study)
    assert current['write_sequence'] == n + 2 and current['pause']['kind'] == 'blocked'
    assert code != 0 and result['error']['code'] == 'STUDY_CHANGED'
    assert result['error']['details']['write_sequence'] == n + 2

def test_error_measure_chat_replay_refreshes_native_criterion_without_writing(tmp_path, monkeypatch):
    study, _ = _reach_criterion(tmp_path, monkeypatch, "mae")
    current = _read(study)
    prior = next(record for record in decisions.records(study) if record["question_id"] == "journey:error_metric")
    before = write_journal.entries(study)

    def capture_replay(_study, *, prepare_answer, **_):
        return {**prior, **prepare_answer(prior)}, True

    monkeypatch.setattr(decisions, "decide", capture_replay)
    code, reply, err = run_json(
        "journey", "answer", "--study", study, "--pause", "error_metric", "--option", "adopt", "--value", "mae",
        "--channel", "chat_choice", "--request-id", "synthetic-error-measure-replay", "--read-sequence", current["write_sequence"],
    )
    assert code == 0 and err == "" and reply["replayed"], reply
    assert reply["recorded"].startswith("Recorded · Error measure · ")
    assert reply["pause"] == current["pause"] and reply["pause"]["kind"] == "choice"
    assert reply["then"] is None and reply["panel_line"] is None
    assert write_journal.entries(study) == before


@pytest.mark.parametrize("measure", ("mae", "rmse"))
def test_native_criterion_binds_the_adopted_measure_and_pauses_at_quality(tmp_path, monkeypatch, measure):
    study, spec = _reach_criterion(tmp_path, monkeypatch, measure)
    before = write_journal.entries(study)
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    pause = json.loads(raw)["pause"]
    assert pause["kind"] == "choice"
    assert [choice["value"] for choice in pause["choice_options"]] == [
        {"metric": f"{measure}_reduction", "min_share": share, **({"business_max_error": 4.5} if measure == "mae" else {})}
        for share in (0.05, 0.1, 0.2)
    ]
    selected = _select_current(study, "0.1")
    proposal = selected["pause"]
    assert proposal["value"]["id"] == f"{measure}_reduction:0.1"
    assert proposal["position"]["completed"] == 5
    if measure == "rmse":
        assert "root mean squared error" in proposal["question"]
        assert "mean absolute error" not in _text(pause["digest"]) + _text(pause["explain"])
        assert "business bar" not in proposal["question"] + _text(pause["digest"])
        assert _text(proposal["value"]["words"]) in _text(proposal["proposal"])
        assert proposal["explain"] == pause["explain"]
        assert "mean absolute error" not in _text(proposal["explain"]) + _text(proposal["proposal"])
    other_measure = "rmse" if measure == "mae" else "mae"
    for fields, reason in (
        ({"option-id": "0.1"}, "recordable option"),
        ({"option-id": f"{other_measure}_reduction:0.1"}, "recordable option"),
        ({"question": "Synthetic wrong question"}, "text of the current journey question"),
        ({"option": "Synthetic wrong option"}, "label of the current journey option"),
        ({"artifact": decisions.records(study)[0]["decision_id"]}, "current journey proposal"),
        ({"read-sequence": selected["write_sequence"] - 1}, "STUDY_CHANGED"),
    ):
        code, refusal, _ = run_json(*_criterion_arguments(study, selected, **fields))
        assert code != 0 and (reason == refusal["error"]["code"] or reason in refusal["error"]["message"]), refusal
        assert write_journal.entries(study) == before
    code, refusal, _ = _advance(study, selected["write_sequence"], "synthetic-before-criterion-advance")
    assert code != 0 and refusal["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == before

    args = _criterion_arguments(study, selected)
    code, reply, err = run_json(*args)
    assert code == 0 and err == "" and not reply["replayed"], reply
    record = reply["decision"]
    assert record["author"] == "proxy" and record["option_id"] == f"{measure}_reduction:0.1"
    assert record["question"] == proposal["question"] and record["option"] == proposal["options"][0]["label"]
    assert record["cited_ids"] == [spec["revision"]]
    after = write_journal.entries(study)
    assert after[:len(before)] == before and len(after) == len(before) + 2
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == "" and len(raw.encode("utf-8")) <= 6000
    following = json.loads(raw)
    assert following["steps"]["list"][5]["state"] == "done"
    assert following["steps"]["list"][5]["decision"]["decision_id"] == record["decision_id"]
    current = following["steps"]["current"]
    assert (current["step"], current["n"]) == ("structural_eda", 7)
    assert following["pause"] is None
    assert current["work"]["commands"] == [
        {"command": "explore", "arguments": ["--analysis=quality"]},
        {"command": "explore", "arguments": ["--analysis=distribution", "--column=horsepower"]},
    ]
    code, refusal, _ = run_json("journey", "--study", study, "--part", "pause", "--step", "current", "--value", "0.1")
    assert code != 0 and refusal["error"]["code"] == "INVALID_ARGUMENTS"
    assert write_journal.entries(study) == after

    code, replay, err = run_json(*args)
    assert code == 0 and err == "" and replay["replayed"] and replay["decision"] == record
    code, refusal, _ = run_json(*_criterion_arguments(
        study, _selected(study, "0.2"), **{"request-id": "synthetic-off-current-criterion"},
    ))
    assert code != 0 and "current journey step" in refusal["error"]["message"]
    assert write_journal.entries(study) == after
