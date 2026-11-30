"""Rehearse the registered chat Advance tool against the real Step 9 CLI."""

import json

from test_explore import STEP_NINE
from test_journey_read import REFERENCE
from test_parity_walk import _adopt_drafted_preparation
from test_run_tool_end_to_end import the_tool

from hypotrail.core import explorations, revisions, write_journal


def test_registered_advance_runs_the_twelve_step_nine_explorations(tmp_path, monkeypatch):
    study, queued = _adopt_drafted_preparation(tmp_path, monkeypatch, target_values=(12, 28, 25, 36, 44))
    before = write_journal.entries(study)
    sequence = queued["write_sequence"]

    answer = the_tool(tmp_path, {"study": str(study), "read_sequence": sequence}, tool="hypotrail_advance")

    assert len(answer["calls"]) == 2, answer["text"]
    preflight, advance = answer["calls"]
    assert preflight == ["journey", f"--study={study}", "--part=pause", "--step=current", "--json"]
    assert advance[:4] == ["journey", "advance", f"--study={study}", f"--read-sequence={sequence}"]
    assert advance[4].startswith("--request-id=") and advance[5:] == ["--json"]

    *lines, encoded = answer["text"].splitlines()
    reply = json.loads(encoded)
    chat = json.loads(REFERENCE.with_name("09-train_eda.chat.json").read_bytes())
    expected = [part["text"] for part in chat[0]["parts"] if part["k"] == "eng" and part["text"].startswith("Next: ")]
    assert len(lines) == len(STEP_NINE) == 12
    assert lines == expected
    assert reply["ok"] is True and reply["not_run"] == []
    assert reply["ran"] == [{"command": "explore", "line": line} for line in expected]
    assert reply["details_line"] is None  # This plan has Explorations only.

    action = json.loads(REFERENCE.with_name("10-train_eda-read.json").read_bytes())["summary"]["next_action"]["pause"]
    assert reply["pause"]["id"] == "train_eda" and reply["pause"]["kind"] == "action"
    assert reply["pause"]["position"]["n"] == 9 and reply["pause"]["question"] == action["question"]

    journal = write_journal.entries(study)
    assert journal[:sequence] == before
    assert reply["write_sequence"] == len(journal) == sequence + 24
    completed = list(explorations.completed_writes(journal[sequence:], require_exact_marks=True))
    assert len(completed) == len({write.identifier for write in completed}) == 12
    assert [write.reads_target for write in completed] == [True] * 7 + [False] * 5
    specs = {spec["revision"]: spec for spec in revisions.revision_specs(study)}
    headers = [explorations.read_header(study, write, specs, expected_target=write.reads_target) for write in completed]
    assert all(header is not None for header in headers)
    assert [(header.metadata["analysis"], header.metadata["column"]) for header in headers] == list(STEP_NINE)
