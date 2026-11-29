"""Walk the implemented journey steps against the public English T01 captures."""

import json

from _study_helpers import run_cli, run_json
from test_decide_journey import first_pause
from test_journey_answer import answer_arguments
from test_journey_read import REFERENCE
from test_tabular_init import initialize, inputs
from test_tabular_split_pause import _advance, _authorize_split, _split_inputs

from hypotrail.core import write_journal


def _check_framing_pause(study, name, n, *selectors):
    code, raw, err = run_cli("journey", "--study", study, "--part", "pause", *selectors, "--json")
    assert code == 0 and err == ""
    assert len(raw.encode("utf-8")) <= 6000
    read = json.loads(raw)
    next_action = json.loads(REFERENCE.with_name(name).read_bytes())["summary"]["next_action"]
    expected = next_action["pause"]
    assert read["steps"]["recap"] == next_action["plan_recap"]
    pause = read["pause"]
    assert pause["position"] == {**expected["position"], "n": n}
    assert (pause["kind"], pause["question"]) == (expected["kind"], expected["question"])
    assert [(option["id"], option["label"], option["recommended"]) for option in pause["options"]] == [
        (option, expected["option_labels"][option], option == expected["recommended_option"])
        for option in expected["options"]
    ]
    return read


def test_native_framing_walk_matches_first_six_kept_positions(tmp_path, monkeypatch):
    study = tmp_path / "study"
    initialize(_split_inputs(tmp_path / "inputs"), study)
    _authorize_split(tmp_path, monkeypatch)
    framing = (
        "01-discover_data.json", "02-prediction_time-pause.json", "03-feature_availability-pause.json",
        "04-split-pause.json", "05-error_metric-pause.json", "06-success_criterion-pause.json",
    )
    for n, name in enumerate(framing, 1):
        selectors = ("--step", "current", "--value", "0.1") if n == 6 else ()
        read = _check_framing_pause(study, name, n, *selectors)
        pause = read["pause"]
        recommendation, = [option for option in pause["options"] if option["recommended"]]
        chosen = pause["value"]["id"] if pause["value"] is not None else recommendation["id"]
        code, accepted, err = run_json(
            "decide", "--study", study, "--author", "proxy", "--source", "Synthetic test fixture",
            "--question-id", f'journey:{pause["id"]}', "--option-id", chosen,
            "--question", pause["question"], "--option", recommendation["label"],
            "--artifact", pause["cited_ids"][0], "--request-id", f"synthetic-framing-walk-{n}",
            "--read-sequence", read["write_sequence"],
        )
        assert code == 0 and err == "", accepted
        assert accepted["decision"]["author"] == "proxy" and not accepted["replayed"]
        if n == 4:
            code, done, err = _advance(study, write_journal.write_sequence(study))
            assert code == 0 and err == "", done
            assert [entry["command"] for entry in done["ran"]] == ["explore"]

    code, following, err = run_json("journey", "--study", study, "--part", "path")
    assert code == 0 and err == ""
    assert following["steps"]["current"] == {"step": "structural_eda", "n": 7}
    assert [step["state"] for step in following["steps"]["list"][:6]] == ["done"] * 6


def test_step_one_matches_the_kept_english_pause_and_records_its_continue_label(first_pause):
    folder, read = first_pause
    old_pause = json.loads(REFERENCE.read_bytes())["summary"]["next_action"]["pause"]
    current = read["pause"]
    assert current["id"] == old_pause["position"]["step_id"]
    assert current["kind"] == old_pause["kind"] == "action"
    assert current["question"] == old_pause["question"]
    assert [(item["id"], item["label"]) for item in current["options"]] == [
        (option, old_pause["option_labels"][option]) for option in old_pause["options"]
    ]
    option_id = old_pause["recommended_option"]
    code, answered, err = run_json(*answer_arguments(folder, read, option=option_id))
    assert code == 0 and err == ""
    assert answered["decision"]["option_id"] == option_id
    assert answered["decision"]["words"]["texts"] == [old_pause["option_labels"][option_id]]

    code, after, err = run_json("journey", "--study", folder, "--part", "pause")
    assert code == 0 and err == ""
    assert after["steps"]["total"] == 14
    assert after["steps"]["current"] == {"step": "prediction_time", "n": 2}
    step = after["steps"]["list"][0]
    assert step["step"] == current["id"] and step["state"] == "done"
    assert step["decision"]["decision_id"] == answered["decision"]["decision_id"]
    assert step["decision"]["level"] == "relayed"
    assert answered["pause"] == after["pause"]
