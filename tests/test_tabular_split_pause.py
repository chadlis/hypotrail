"""Read the approved Split pause after synthetic proxy framing Decisions."""

import hashlib
import json

import pytest
from _study_helpers import ROOT, run_cli, run_json
from test_tabular_feature_availability import _feature_arguments, _read
from test_tabular_init import members_ref, tabular_inputs
from test_tabular_prediction_time import _continue_from_data_card, _prediction_time_arguments

from hypotrail import cli
from hypotrail.core import decisions, lock, write_journal


REFERENCE = ROOT / "tests/fixtures/parity/reference-en/04-split-pause.json"


def _split_inputs(tmp_path, *, folds=5, order="model_year"):
    examples, workload, memberships = tabular_inputs(tmp_path, ordered_split=order is not None)
    rows = [
        "row_id,partition,fold",
        *(f"synthetic-development-{fold},dev,{fold}" for fold in range(1, folds + 1)),
        "synthetic-sealed-membership,public_check,",
    ]
    payload = ("\n".join(rows) + "\n").encode()
    declaration = json.loads(workload.read_bytes())
    if order is not None:
        if order not in declaration["columns"]:
            declaration["columns"][order] = declaration["columns"]["model_year"]
        declaration["split_order_column"] = order
    declaration["memberships"] = {
        "sha256": hashlib.sha256(payload).hexdigest(), "dev": folds, "public_check": 1, "folds": folds,
    }
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    memberships.write_bytes(payload)
    return examples, workload, memberships


def _reach_split(tmp_path, *, folds=5, order="model_year"):
    study = tmp_path / "study"
    spec = _continue_from_data_card(study, _split_inputs(tmp_path / "inputs", folds=folds, order=order))
    for arguments in (_prediction_time_arguments, _feature_arguments):
        code, answer, err = run_json(*arguments(study, _read(study)))
        assert code == 0 and err == ""
        assert answer["decision"]["author"] == "proxy"
    return study, spec


def test_current_split_matches_the_approved_pause_without_opening_memberships(tmp_path, monkeypatch):
    study, spec = _reach_split(tmp_path)
    (study / members_ref(spec)["path"]).unlink()
    (tmp_path / "inputs/examples/auto_mpg/workload.json").unlink()
    before = write_journal.entries(study)

    def fail_lock(*_args, **_kwargs):
        pytest.fail("Reading the split must not take or probe the Study lock")

    monkeypatch.setattr(lock, "writer_lock", fail_lock)
    monkeypatch.setattr(lock, "is_held", fail_lock)
    code, output, err = run_cli("journey", "--study", study, "--part", "pause", "--json")
    assert code == 0 and err == ""
    read = json.loads(output)
    expected = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]
    old_pause = expected["pause"]
    assert read["steps"]["current"] == {"step": "split", "n": 4}
    assert read["steps"]["recap"] == expected["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**old_pause["position"], "n": 4}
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
    assert "".join(segment["text"] for segment in pause["digest"]) == expected["junior_digest"]
    assert pause["cited_ids"] == [spec["revision"]]
    assert pause["then"] is None
    assert len(output.encode("utf-8")) <= 6000

    reached = read["steps"]
    assert len(reached["list"]) == reached["total"] == 14
    assert [(row["step"], row["state"]) for row in reached["list"][:4]] == [
        ("discover_data", "done"), ("prediction_time", "done"), ("feature_availability", "done"), ("split", "current"),
    ]
    for part in ("path", "all"):
        complete = _read(study, part)["steps"]
        assert len(complete["list"]) == complete["total"] == 14
        assert reached == complete
        assert complete["list"][3]["results"] == []
    assert write_journal.entries(study) == before


@pytest.mark.parametrize(("folds", "order"), ((2, "model_year"), (5, None), (5, "synthetic_other_year")))
def test_split_read_remains_blocked_for_an_unmatched_frozen_declaration(tmp_path, folds, order):
    study, _ = _reach_split(tmp_path, folds=folds, order=order)
    before = write_journal.entries(study)
    pause = _read(study)["pause"]
    assert pause["id"] == "split" and pause["kind"] == "blocked"
    assert not pause["options"] and pause["value"] is None and pause["then"] is None
    assert write_journal.entries(study) == before


def test_split_adoption_and_advance_do_not_write(tmp_path, monkeypatch):
    study, spec = _reach_split(tmp_path)
    read = _read(study)
    pause = read["pause"]
    assert pause["kind"] == "decision"
    before = write_journal.entries(study)
    code, direct, _ = run_json(
        "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
        "--question-id", "journey:split", "--option-id", "declared", "--question", pause["question"],
        "--option", "I adopt this decision", "--artifact", spec["revision"],
        "--request-id", "synthetic-split-decide", "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and "recordable option" in direct["error"]["message"]

    def capture_only(_study, *, prepare_answer, **_):
        prepare_answer(None)
        pytest.fail("The Split pause must refuse adoption before preparing a record")

    def fail_child(*_args, **_kwargs):
        pytest.fail("A Split preview must not start a command")

    monkeypatch.setattr(decisions, "decide", capture_only)
    monkeypatch.setattr(cli, "_advance_child", fail_child)
    code, chat, _ = run_json(
        "journey", "answer", "--study", study, "--pause", "split", "--option", "adopt", "--value", "declared",
        "--channel", "chat_choice", "--request-id", "synthetic-split-answer", "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and chat["error"]["code"] == "OPTION_NOT_OFFERED"
    code, advance, _ = run_json(
        "journey", "advance", "--study", study, "--request-id", "synthetic-split-advance",
        "--read-sequence", read["write_sequence"],
    )
    assert code != 0 and advance["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert write_journal.entries(study) == before
