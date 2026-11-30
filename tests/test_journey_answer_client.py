"""Exercise the extension's journey answer tool through the real CLI."""

import json

import pytest
from _study_helpers import run_json
from test_decide_journey import first_pause
from test_journey_answer import snapshot
from test_run_tool_end_to_end import the_tool
from test_tabular_init import inputs
from test_tabular_prediction_time import _continue_from_data_card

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
    assert after["steps"]["current"] == {"step": "prediction_time", "n": 2}
    assert [step["step"] for step in after["steps"]["list"]] == ["discover_data", "prediction_time"]
    completed, current = after["steps"]["list"]
    assert completed["state"] == "done" and completed["decision"]["level"] == "relayed"
    assert current["state"] == "current"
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


@pytest.mark.parametrize(("mode", "channel", "words"), [
    ("picked", "chat_choice", None),
    ("typed", "chat_relayed", ["  Yes, keep this exact moment.\n", "--A second message 🚲."]),
])
def test_the_prediction_moment_answer_preserves_confirmation_and_spoken_words(tmp_path, inputs, mode, channel, words):
    study = tmp_path / "study"
    spec = _continue_from_data_card(study, inputs)
    code, read, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == ""
    pause = read["pause"]
    assert pause["id"] == "prediction_time"
    label = next(option["label"] for option in pause["options"] if option["id"] == "adopt")
    restatement = "".join(segment["text"] for segment in pause["value"]["words"])
    expected_words = words or [label]
    given = {
        "study": str(study), "pause_id": pause["id"], "option_id": "adopt",
        "value_id": pause["value"]["id"], "read_sequence": read["write_sequence"],
    }
    if words is not None:
        given["words"] = words

    reply = the_tool(tmp_path, given, tool="hypotrail_answer")

    assert reply["confirmation"] == {
        "title": "Record this Decision in the Hypotrail Study?",
        "message": "\n".join([
            "Step 2/14 · Prediction moment", restatement, *expected_words,
            f"Recorded as: your decision, {mode} in the chat and relayed by the guide · not authenticated",
        ]),
    }
    study_arg = f"--study={study}"
    calls = reply["calls"]
    assert calls[:2] == [["journey", study_arg, "--part=pause", "--step=current", "--json"]] * 2
    assert len(calls) == 3
    writer = calls[-1]
    assert len([argument for argument in writer if argument.startswith("--request-id=")]) == 1
    assert [argument for argument in writer if not argument.startswith("--request-id=")] == [
        "journey", "answer", study_arg, "--pause=prediction_time", "--option=adopt", "--value=declared",
        *(f"--words={word}" for word in words or []), f"--channel={channel}", f"--read-sequence={read['write_sequence']}", "--json",
    ]
    payload = json.loads(reply["text"])
    assert set(payload) == {"recorded", "pause", "then", "panel_line", "write_sequence"}
    assert payload["write_sequence"] == read["write_sequence"] + 2
    assert payload["pause"]["id"] == "feature_availability"
    assert payload["recorded"].startswith("Recorded · Prediction moment · " + restatement)
    assert payload["recorded"].endswith(f"guided · {mode} in the chat, relayed, not authenticated")
    assert all(word in payload["recorded"] for word in expected_words)
    code, after, err = run_json("journey", "--study", study, "--part", "pause")
    assert code == 0 and err == ""
    assert payload["pause"] == after["pause"]
    code, status, err = run_json("status", "--study", study)
    assert code == 0 and err == ""
    decision, = [record for record in status["decisions"] if record["question_id"] == "journey:prediction_time"]
    assert decision["level"] == "relayed"
    assert decision["cited_ids"] == [spec["revision"]]
    assert decision["option_id"] == "declared"
    assert decision["words"] == {"texts": expected_words, "channel": channel, "by": None, "authenticated": False}
