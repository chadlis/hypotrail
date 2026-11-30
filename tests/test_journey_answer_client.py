"""Exercise the extension's journey answer tool through the real CLI."""

import json

import pytest
from _study_helpers import run_json
from test_decide_journey import first_pause
from test_journey_answer import snapshot
from test_run_tool_end_to_end import the_tool
from test_tabular_init import inputs

from hypotrail.core import canonical


@pytest.mark.parametrize(("channel", "words"), [
    ("chat_choice", None),
    ("chat_relayed", [" Yes, keep this exactly.\n", "--A second message."]),
])
def test_the_first_journey_reply_goes_through_the_extension_and_real_writer(first_pause, channel, words):
    study, read = first_pause
    pause = read["pause"]
    given = {"study": str(study), "pause_id": pause["id"], "option_id": "continue", "read_sequence": read["write_sequence"]}
    if words is not None:
        given["words"] = words

    reply = the_tool(study.parent, given, tool="hypotrail_answer")

    payload = json.loads(reply["text"])
    assert set(payload) == {"recorded", "pause", "then", "panel_line", "write_sequence"}
    assert payload["write_sequence"] == read["write_sequence"] + 2
    expected_words = words or [pause["options"][0]["label"]]
    assert all(message in payload["recorded"] for message in expected_words)
    assert len(reply["calls"]) == 3
    assert [args[:2] for args in reply["calls"]] == [["journey", f"--study={study}"]] * 2 + [["journey", "answer"]]
    assert f"--channel={channel}" in reply["calls"][-1]
    assert [arg for arg in reply["calls"][-1] if arg.startswith("--words=")] == [f"--words={word}" for word in (words or [])]
    code, after, _ = run_json("journey", "--study", study, "--part", "pause", "--since", read["write_sequence"])
    assert code == 0 and payload["pause"] == after["pause"]
    step, = after["steps"]["list"]
    assert step["decision"]["level"] == "relayed"
    code, status, _ = run_json("status", "--study", study)
    assert code == 0
    decision, = status["decisions"]
    assert decision["words"] == {"texts": expected_words, "channel": channel, "by": None, "authenticated": False}


def test_the_extension_refuses_a_synthetic_bike_study_before_invalid_input(first_pause):
    study, _ = first_pause
    path = study / "study.json"
    spec = canonical.loads(path.read_bytes())
    spec.update(domain="regression", workload="bike_day", artifacts=[])
    path.write_bytes(canonical.dumps(spec))
    before = snapshot(study)

    reply = the_tool(study.parent, {"study": str(study), "read_sequence": "mistyped"}, tool="hypotrail_answer")

    assert "NO_JOURNEY" in reply["text"]
    assert len(reply["calls"]) == 1
    assert reply["calls"][0][0] == "journey" and "answer" not in reply["calls"][0]
    assert snapshot(study) == before
