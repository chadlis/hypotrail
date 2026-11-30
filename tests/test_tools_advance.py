"""Exercise the chat advance tool's refusal with the real CLI and a synthetic Study."""

import json

from test_run_tool_end_to_end import study_bytes, the_tool
from test_tabular_init import initialize, inputs


def test_the_chat_advance_reaches_the_real_cli_refusal_without_writing(tmp_path, inputs):
    study = tmp_path / "auto-mpg"
    initialize(inputs, study)
    before = study_bytes(study)

    answer = the_tool(
        tmp_path, {"study": str(study), "read_sequence": 2}, tool="hypotrail_advance", invoke_alone=True,
    )

    [call] = answer["calls"]
    assert call[:4] == ["journey", "advance", f"--study={study}", "--read-sequence=2"]
    assert call[4].startswith("--request-id=") and call[5:] == ["--json"]
    outcome = json.loads(answer["text"])
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert study_bytes(study) == before


def test_the_confirmation_is_not_offered_when_a_pause_waits_and_nothing_is_started(tmp_path, inputs):
    study = tmp_path / "auto-mpg"
    initialize(inputs, study)
    before = study_bytes(study)

    answer = the_tool(tmp_path, {"study": str(study), "read_sequence": 2}, tool="hypotrail_advance")

    assert answer["calls"] == [["journey", f"--study={study}", "--part=pause", "--step=current", "--json"]]
    assert answer.get("confirmation") is None
    assert json.loads(answer["text"])["error"]["code"] == "NOTHING_TO_ADVANCE"
    assert study_bytes(study) == before
