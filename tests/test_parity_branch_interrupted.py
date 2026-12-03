"""The guided chat after a fit killed mid-way (layer 1, guide §10): what the chat's read gives the guide about "To handle".

The synthetic Study reaches the planned fits of the Models through the CLI; the first one, `run ml` of the reference, is started as
`journey advance` starts it and killed once its running manifest is published (`_journey_states.KILL`). The CLI's read then lists
it under "To handle" with the old engine's sentence. The guide reads with `hypotrail_read_study` only, through the real tools.
"""

import json
import subprocess
import sys
import uuid

import pytest
from _journey_states import KILL, KILL_AT, KILLED_EXIT
from _parity_branch_walk import fresh_study, prefix
from _study_helpers import run_json
from test_run_tool_end_to_end import the_tool

from hypotrail.core import artifacts, study as layout, write_journal

STOPPED = "stopped before it finished, and its outcome is unknown"


@pytest.fixture(scope="module")
def killed(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        study = fresh_study(tmp_path_factory.mktemp("interrupted"), patch)
        prefix(study, "11-models-run")
        code, read, _ = run_json("journey", "--study", study, "--part", "pause")
        assert code == 0
        planned = read["steps"]["current"]["work"]["commands"][0]
        args = [
            "run", *planned["arguments"], f"--study={study}", "--request-id=killed-models-1",
            f"--read-sequence={read['write_sequence']}", "--json",
        ]
        result = subprocess.run([sys.executable, "-B", "-c", KILL, str(KILL_AT), *args], capture_output=True, text=True)
        assert result.returncode == KILLED_EXIT, result.stderr
        (study / "writer.lock").unlink()
        cli = run_json("journey", "--study", study, "--part", "pause")[1]
        before = write_journal.entries(study)
        chat = the_tool(study.parent, {"study": str(study)}, tool="hypotrail_read_study")["text"]
        status = the_tool(study.parent, {"study": str(study), "part": "status", "fields": ["next_step"]}, tool="hypotrail_read_study")["text"]
        yield study, cli, chat, status, before == write_journal.entries(study)


def test_the_cli_lists_the_killed_fit_to_handle_with_the_old_sentence(killed):
    _, cli, _, _, _ = killed
    item, = cli["todo"]
    run, = item["runs"]
    assert (item["kind"], run["activity"], run["state"]) == ("execution", "fit.baseline", "suspected")
    assert STOPPED in run["text"]


def test_the_chats_read_gives_the_guide_only_the_count_to_handle(killed):
    """Keep the original required test ID. Guide §10 receives the same interrupted-run facts as the panel."""
    _, cli, chat, _, unchanged = killed
    summary, payload = chat.split("\n", 1)
    assert summary == f"Write sequence {cli['write_sequence']}. 1 to handle."
    read = json.loads(payload)
    assert set(read) == {"write_sequence", "steps", "pause", "todo"}
    assert read["write_sequence"] == cli["write_sequence"]
    assert read["pause"] is None and read["steps"]["current"]["work"]["commands"]
    run, = cli["todo"][0]["runs"]
    assert read.get("todo") == [{"kind": "execution", "runs": [{
        key: run[key] for key in ("execution_id", "activity", "state", "recoverable", "text")
    }]}]
    assert STOPPED in read["todo"][0]["runs"][0]["text"]
    assert len(chat.encode("utf-8")) <= 8_000
    assert unchanged


def test_the_status_read_names_the_attempt_to_handle_by_its_id_only(killed):
    """Open #504 pin: status still identifies the same Attempt by ID and lacks the interruption sentence."""
    _, cli, _, status, _ = killed
    assert status.startswith("Study status fields.\n")
    read = json.loads(status.split("\n", 1)[1])
    assert set(read) == {"next_step"}
    attempt, = read["next_step"]["to_handle"]
    assert attempt == cli["todo"][0]["runs"][0]["execution_id"] and STOPPED not in status


def test_an_oversized_real_variants_pause_still_names_stopped_runs(tmp_path, monkeypatch):
    study = fresh_study(tmp_path, monkeypatch)
    prefix(study, "12-model_variant-pause")
    _, read, _ = run_json("journey", "--study", study, "--part", "pause")
    result = subprocess.run(
        [sys.executable, "-B", "-c", KILL, str(KILL_AT), "run", "ml", "--config=mean_baseline", "--partition=dev",
         f"--study={study}", "--request-id=killed-variants-read", f"--read-sequence={read['write_sequence']}", "--json"],
        capture_output=True, text=True,
    )
    assert result.returncode == KILLED_EXIT, result.stderr
    (study / "writer.lock").unlink()
    [running] = [row for identifier in layout.attempt_ids(study)
                 if (row := layout.read_manifest(study, identifier))["technical_status"] == "running"]
    for index in range(24):
        identifier = str(uuid.uuid4())
        artifacts.publish_record(study, layout.attempt_manifest_path(identifier), {
            **running, "attempt_id": identifier, "request_id": f"synthetic-stopped-{index}",
        }, role="attempt")

    _, cli, _ = run_json("journey", "--study", study, "--part", "pause", "--step=current")
    assert cli["pause"]["id"] == "model_variant"
    [execution] = cli["todo"]
    assert len(execution["runs"]) == 25
    before = write_journal.entries(study)
    chat = the_tool(study.parent, {"study": str(study)}, tool="hypotrail_read_study")["text"]
    read = json.loads(chat.split("\n", 1)[1])
    assert len(chat.encode("utf-8")) <= 8_000
    assert read["pause"]["id"] == "model_variant"
    [bounded] = read.get("todo", [])
    assert bounded["kind"] == "execution" and bounded["details_truncated"] is True
    assert bounded["total_runs"] == 25
    assert bounded["runs"] and {row["execution_id"] for row in bounded["runs"]} <= {
        row["execution_id"] for row in execution["runs"]
    }
    assert write_journal.entries(study) == before
