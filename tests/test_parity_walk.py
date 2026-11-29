"""Walk the first implemented step against the public English T01 capture."""

import json

from _study_helpers import run_json
from test_decide_journey import first_pause
from test_journey_answer import answer_arguments
from test_journey_read import REFERENCE
from test_tabular_init import inputs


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
