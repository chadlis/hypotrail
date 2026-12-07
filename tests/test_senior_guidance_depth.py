"""The senior guidance depth (chadlis/hypotrail#632): the pause read of a Study whose guidance depth in force is `senior` omits the
data card fold and the "Explain first" option and says so with its own `guidance_depth`; every other text of the pause is the junior's,
byte for byte, and the same answers record the same Decisions and the same figures. A journey test without a model: every write goes
through the CLI.
"""

import json
from pathlib import Path

import pytest
import _parity_late_walk
from _parity_late_walk import kept_text, late_walk_study, walk
from _study_helpers import run_cli, run_json
from test_decision_authority_and_guidance_depth import change, create
from test_tabular_init import init_arguments

from hypotrail.core import decisions

# The Decision keys that may differ between two Studies walked with the same answers: its id, its time and the guidance depth itself.
OWN_KEYS = ("decision_id", "recorded_at", "guidance_depth")


def pause_read(study) -> dict:
    code, read, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0, (read, err)
    return read


def as_senior(pause: dict) -> dict:
    """The junior pause as the senior guidance depth serves it: the same texts without the data card fold and "Explain first"."""
    senior = {key: value for key, value in pause.items() if key != "data_card_fold"}
    senior["options"] = [option for option in pause["options"] if option["id"] != "explain"]
    return {**senior, "guidance_depth": "senior"}


def plain_joined(value):
    """`value` with each sequence of adjacent plain text segments joined into one: the chat read of the split joins them only when the pause
    would pass its byte bound otherwise, and the senior pause, without "Explain first", stays within it. The text is the same."""
    if isinstance(value, dict):
        return {key: plain_joined(item) for key, item in value.items()}
    if not isinstance(value, list):
        return value
    joined = []
    for item in (plain_joined(item) for item in value):
        if joined and isinstance(item, dict) and item.keys() == joined[-1].keys() == {"text"}:
            joined[-1] = {"text": joined[-1]["text"] + item["text"]}
        else:
            joined.append(item)
    return joined


def option_ids(pause: dict) -> list:
    return [option["id"] for option in pause["options"]]


def test_a_change_to_senior_removes_the_data_card_fold_and_explain_first_from_the_next_read_and_a_change_back_restores_them(tmp_path):
    study, _ = create(tmp_path, "--guidance-depth", "junior")
    junior = pause_read(study)["pause"]
    assert "data_card_fold" in junior and "explain" in option_ids(junior)

    code, payload, err = change(study, "guidance_depth", "senior", "Fewer explanations, please.", request_id="to-senior")
    assert code == 0, (payload, err)
    senior = pause_read(study)["pause"]
    assert senior == as_senior(junior)

    code, payload, err = change(study, "guidance_depth", "junior", "Explain everything again.", request_id="to-junior")
    assert code == 0, (payload, err)
    restored = pause_read(study)
    # The fold is read at the pause's own sequence, which the two acts moved on.
    assert restored["pause"] == {**junior, "data_card_fold": {**junior["data_card_fold"], "write_sequence": restored["write_sequence"]}}


def test_a_study_created_senior_offers_no_explain_first_at_a_decision_pause_and_keeps_its_other_options(tmp_path):
    study, _ = create(tmp_path, "--guidance-depth", "senior")
    read = pause_read(study)
    assert "data_card_fold" not in read["pause"] and option_ids(read["pause"]) == ["continue"]
    code, raw, err = run_cli(
        "journey", "answer", "--study", study, "--pause", read["pause"]["id"], "--option", "continue", "--channel", "chat_choice",
        "--read-sequence", read["write_sequence"], "--request-id", "senior-continue", "--json",
    )
    assert code == 0, (raw, err)
    decision = pause_read(study)["pause"]
    assert decision["kind"] == "decision" and option_ids(decision) == ["adopt", "change"]
    assert decision["guidance_depth"] == "senior"


def test_a_junior_study_and_a_study_with_no_guidance_depth_read_the_same_pause(tmp_path):
    junior, _ = create(tmp_path / "junior", "--guidance-depth", "junior")
    undeclared, _ = create(tmp_path / "undeclared")
    reads = [json.loads(kept_text(json.dumps(pause_read(study)), study)) for study in (junior, undeclared)]
    assert reads[0]["pause"] == reads[1]["pause"]
    assert "guidance_depth" not in reads[0]["pause"]


def _walked(tmp_path: Path, depth: str) -> tuple:
    """(the Study, its pause read at each state, its figures), all normalised as kept, after the shared parity walk on a
    Study created with `depth`: the walk answers every pause the same way at both depths."""

    def initialize(inputs, study):
        code, payload, err = run_json(*init_arguments(inputs, study), "--memberships-file", inputs[2], "--guidance-depth", depth)
        assert code == 0, (payload, err)
        return payload

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_parity_late_walk, "initialize", initialize)
        study = late_walk_study(tmp_path, patch)
        reads = [(state, json.loads(kept_text(json.dumps(read), study))) for state, read, _ in walk(study)]
        figures = _figures(study)
    return study, reads, figures


def _figures(study) -> dict:
    """The Study's figures, normalised as kept: each Comparison's paired deltas and bins, and the step card the end shows."""
    code, raw, err = run_cli("figures", "--study", study, "--json")
    assert code == 0 and err == "", raw
    end = pause_read(study)
    card = end["pause"]["card_fold"]
    code, card_raw, err = run_cli(
        "journey", "--study", study, "--part", "step-card", "--at-sequence", card["write_sequence"], "--json",
    )
    assert code == 0 and err == "", card_raw
    figures = json.loads(kept_text(raw, study))
    # The Comparisons are listed by their ids, random UUIDs that the normalisation hides: compare them in a stable order.
    figures["comparisons"].sort(key=lambda entry: json.dumps(entry, sort_keys=True))
    return {"figures": figures, "step_card": json.loads(kept_text(card_raw, study))}


def _decisions(study) -> list:
    records = [{key: value for key, value in record.items() if key not in OWN_KEYS} for record in decisions.records(study)]
    return json.loads(kept_text(json.dumps(records), study))


@pytest.fixture(scope="module")
def walks(tmp_path_factory):
    return {depth: _walked(tmp_path_factory.mktemp(depth), depth) for depth in ("junior", "senior")}


def test_senior_serves_every_pause_text_of_junior_byte_for_byte_without_the_removed_layers(walks):
    _, junior, _ = walks["junior"]
    _, senior, _ = walks["senior"]
    assert [state for state, _ in senior] == [state for state, _ in junior]
    removed = {"data_card_fold": 0, "explain": 0}
    for (state, junior_read), (_, senior_read) in zip(junior, senior):
        assert {key: value for key, value in senior_read.items() if key != "pause"} == {
            key: value for key, value in junior_read.items() if key != "pause"
        }, state
        pause = junior_read["pause"]
        if pause is None:
            assert senior_read["pause"] is None, state
            continue
        removed["data_card_fold"] += "data_card_fold" in pause
        removed["explain"] += "explain" in option_ids(pause)
        assert plain_joined(senior_read["pause"]) == plain_joined(as_senior(pause)), state
    assert removed["data_card_fold"] == 1 and removed["explain"] >= 8, removed


def test_junior_and_senior_record_the_same_decisions_and_the_same_figures_on_the_same_answers(walks):
    junior_study, _, junior_figures = walks["junior"]
    senior_study, _, senior_figures = walks["senior"]
    junior_decisions, senior_decisions = _decisions(junior_study), _decisions(senior_study)
    assert len(junior_decisions) >= 10
    assert senior_decisions == junior_decisions
    assert {record["guidance_depth"] for record in decisions.records(junior_study)} == {"junior"}
    assert {record["guidance_depth"] for record in decisions.records(senior_study)} == {"senior"}
    assert senior_figures == junior_figures
    assert any(entry["unavailable"] is None for entry in junior_figures["figures"]["comparisons"])
