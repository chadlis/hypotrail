"""The chat answer tool on the real CLI (T21 of Parity v1, spec v2 §4.2 and §4.4 b).

The registered `hypotrail_answer` is started as Copilot starts it, through `clients/vscode/test/run-tool-e2e.ts`, on a synthetic Auto MPG
Study at the first pause the core serves. The options the pause offers are the old closed choices of the English twin's chat capture; a
picked label is recorded as the person's words with `chat_choice`, a typed reply whole with `chat_relayed` (OD-5). A Bike Study is refused
`NO_JOURNEY` before any argument is checked, and nothing is written.
"""

import json

import pytest
from _study_helpers import run_json
from test_decide_journey import first_pause  # noqa: F401  (fixture)
from test_journey_answer import snapshot
from test_run_tool_end_to_end import ROOT, ok, the_tool
from test_tabular_init import inputs  # noqa: F401  (fixture)

TWIN = ROOT / "tests" / "fixtures" / "parity" / "reference-en" / "01-discover_data.chat.json"


def twin_picker():
    return next(message for message in json.loads(TWIN.read_bytes()) if message["t"] == "picker")


def test_the_first_pause_offers_the_old_closed_choices(first_pause):
    _, read = first_pause
    picker = twin_picker()
    pause = read["pause"]
    assert pause["kind"] == picker["kind"] == "action"
    assert pause["question"] == picker["question"]
    assert [(option["id"], option["label"], option["recommended"]) for option in pause["options"]] == [
        (option["id"], option["label"], option["rec"]) for option in picker["options"]
    ]


@pytest.mark.parametrize(("channel", "words", "mode"), [
    ("chat_choice", None, "picked"),
    ("chat_relayed", [" Yes, keep this exactly.\n", "--A second message."], "typed"),
])
def test_the_first_journey_reply_goes_through_the_extension_and_real_writer(first_pause, channel, words, mode):
    study, read = first_pause
    pause = read["pause"]
    picked = next(option for option in twin_picker()["options"] if option["rec"])
    given = {"study": str(study), "pause_id": pause["id"], "option_id": picked["id"], "read_sequence": read["write_sequence"]}
    if words is not None:
        given["words"] = words

    reply = the_tool(study.parent, given, tool="hypotrail_answer")

    expected_words = words or [picked["label"]]
    step = next(row for row in read["steps"]["list"] if row["step"] == pause["id"])
    position = pause["position"]
    assert reply["confirmation"] == "\n".join([
        f"Step {position['n']}/{position['total']} · {step['name']}", pause["question"], *expected_words,
        f"Recorded as: your decision, {mode} in the chat and relayed by the guide · not authenticated",
    ])
    payload = json.loads(reply["text"])
    assert set(payload) == {"recorded", "pause", "then", "panel_line", "write_sequence"}
    assert payload["write_sequence"] == read["write_sequence"] + 2
    assert all(message in payload["recorded"] for message in expected_words)
    assert f"{mode} in the chat, relayed, not authenticated" in payload["recorded"]
    # prepareInvocation and invoke each read the pause once; then one writer.
    assert [args[:2] for args in reply["calls"]] == [["journey", f"--study={study}"]] * 2 + [["journey", "answer"]]
    assert f"--channel={channel}" in reply["calls"][-1]
    assert [arg for arg in reply["calls"][-1] if arg.startswith("--words=")] == [f"--words={word}" for word in (words or [])]
    code, after, _ = run_json("journey", "--study", study, "--part", "pause", "--since", read["write_sequence"])
    assert code == 0 and payload["pause"] == after["pause"]
    done = next(row for row in after["steps"]["list"] if row["step"] == pause["id"])
    assert done["decision"]["level"] == "relayed"
    code, status, _ = run_json("status", "--study", study)
    assert code == 0
    decision, = status["decisions"]
    assert decision["author"] == "human"
    assert decision["words"] == {"texts": expected_words, "channel": channel, "by": None, "authenticated": False}


def test_the_extension_refuses_a_bike_study_no_journey_before_invalid_input(tmp_path):
    study = tmp_path / "bike"
    ok("init", "--workload", "bike_day", "--study", study, "--json")
    before = snapshot(study)

    reply = the_tool(tmp_path, {"study": str(study), "read_sequence": "mistyped"}, tool="hypotrail_answer", invoke_alone=True)

    assert reply["text"].startswith("Refused (NO_JOURNEY): ")
    assert reply["calls"] == [["journey", f"--study={study}", "--part=pause", "--step=current", "--json"]]
    assert snapshot(study) == before


def test_an_answered_pause_is_refused_pause_not_waiting_and_nothing_is_written(first_pause):
    study, read = first_pause
    pause = read["pause"]
    given = {"study": str(study), "pause_id": pause["id"], "option_id": "continue", "read_sequence": read["write_sequence"]}
    the_tool(study.parent, given, tool="hypotrail_answer")
    code, after, _ = run_json("journey", "--study", study, "--part", "pause")
    # Main then serves the finished journey; the wired journey serves step 2. Either way step 1's pause waits no more.
    assert code == 0 and (after["pause"]["kind"] == "complete" or after["pause"]["id"] != pause["id"])
    before = snapshot(study)

    reply = the_tool(study.parent, {**given, "read_sequence": after["write_sequence"]}, tool="hypotrail_answer", invoke_alone=True)

    assert reply["text"].startswith("Refused (PAUSE_NOT_WAITING): ")
    assert [args[:2] for args in reply["calls"]] == [["journey", f"--study={study}"]]
    assert snapshot(study) == before
