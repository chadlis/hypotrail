"""Use the guide's real recovery tool with a killed Development writer."""

import json
import subprocess
import sys

from _journey_states import KILL, KILL_AT, KILLED_EXIT
from test_final_test_gate import _development_study, command, sequence
from test_run_tool_end_to_end import the_tool

from hypotrail.core import study as layout, write_journal
from hypotrail.ml.tabular import final_test


def test_record_a_killed_fit_then_resume_and_retry_in_a_later_turn(tmp_path, monkeypatch):
    for name in (
        "HP_KEY", "HYPOTRAIL_ANTHROPIC_API_KEY", "HYPOTRAIL_TABULAR_FINAL_FILE",
        "HYPOTRAIL_TABULAR_FINAL_SHA256", "HYPOTRAIL_RUN_TOOL", "HYPOTRAIL_RUN_TOOL_RECEIPT",
    ):
        monkeypatch.delenv(name, raising=False)
    study, _ = _development_study(tmp_path, monkeypatch)
    sequence_before = sequence(study)
    died = subprocess.run(
        [sys.executable, "-B", "-c", KILL, str(KILL_AT), "run", "ml", "--config=mean_baseline", "--partition=dev",
         f"--study={study}", "--request-id=killed-development-fit", f"--read-sequence={sequence_before}", "--json"],
        capture_output=True, text=True, timeout=30,
    )
    assert died.returncode == KILLED_EXIT, died.stderr
    before = command("journey", "--study", study, "--part", "pause")
    stopped, = next(item for item in before["todo"] if item["kind"] == "execution")["runs"]
    assert stopped["state"] == "suspected" and stopped["recoverable"]

    words = ["Please record the stopped fit as interrupted. ", "  Keep it as “interrupted”.\nThanks."]
    direct = subprocess.run(
        [sys.executable, "-B", "-m", "hypotrail", "recover", f"--study={study}",
         f"--attempt={stopped['execution_id']}", "--words-stdin", "--json"],
        input=json.dumps(words), capture_output=True, text=True, timeout=30,
    )
    assert direct.returncode == 2
    assert json.loads(direct.stdout)["error"]["code"] == "INVALID_ARGUMENTS"
    assert sequence(study) == before["write_sequence"]
    assert layout.read_manifest(study, stopped["execution_id"])["technical_status"] == "running"
    recovered = the_tool(tmp_path, {
        "study": str(study), "command": "recover", "read_sequence": before["write_sequence"],
        "arguments": [f"--attempt={stopped['execution_id']}", f"--words={json.dumps(words, ensure_ascii=False)}"],
    })
    assert all(word in recovered["confirmation"] for word in words)
    receipt = json.loads(recovered["text"].split("\n")[-1])
    assert receipt["attempt"]["technical_status"] == "interrupted"
    assert "panel_line" in receipt and receipt["details_line"] is None
    commands = [argv[0] for argv in recovered["calls"]]
    assert commands == ["journey", "journey", "recover"]
    manifest = layout.read_manifest(study, stopped["execution_id"])
    technical_reason, provenance, messages = manifest["reason"].split("\n", 2)
    assert technical_reason.startswith("the writer ended before the terminal manifest")
    assert provenance == "Words relayed through Copilot (unverified)"
    assert json.loads(messages) == words
    assert receipt["attempt"] == manifest

    resumed = the_tool(tmp_path, {
        "study": str(study), "part": "resume", "since": before["write_sequence"],
    }, tool="hypotrail_read_study")
    assert resumed["text"].startswith("Study recap and Since your last visit.")
    returned = json.loads(resumed["text"].split("\n")[1])
    assert returned["recap"] == before["steps"]["recap"]
    assert [(change["kind"], change["engine_text"]) for change in returned["since"]] == [
        ("run_interrupted", "The mean baseline stopped before it finished: its outcome is unknown."),
    ]

    later = the_tool(tmp_path, {
        "study": str(study), "command": "run", "read_sequence": returned["write_sequence"],
        "arguments": ["ml", "--config=mean_baseline", "--partition=dev",
                      "--request-id=later-development-fit", f"--retry-of={stopped['execution_id']}"],
    })
    assert json.loads(later["text"].split("\n")[-1])["ok"] is True
    after = command("journey", "--study", study, "--part", "pause")
    assert not any(item["kind"] == "execution" for item in after["todo"])
    assert final_test.recorded_opening(write_journal.entries(study)) is None
