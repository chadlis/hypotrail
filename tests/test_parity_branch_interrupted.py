"""The guided chat after a fit killed mid-way (layer 1, guide §10): what the chat's read gives the guide about "To handle".

The synthetic Study reaches the planned fits of the Models through the CLI; the first one, `run ml` of the reference, is started as
`journey advance` starts it and killed once its running manifest is published (`_journey_states.KILL`). The CLI's read then lists
it under "To handle" with the old engine's sentence. The guide reads with `hypotrail_read_study` only, through the real tools.
"""

import json
import subprocess
import sys

import pytest
from _journey_states import KILL, KILL_AT, KILLED_EXIT
from _parity_branch_walk import fresh_study, prefix
from _study_helpers import run_json
from test_run_tool_end_to_end import the_tool

from hypotrail.core import write_journal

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
    """Guide §10 asks the guide to stop on what "To handle" lists, and to say that it stopped and that its outcome is unknown."""
    _, cli, chat, _, unchanged = killed
    summary, payload = chat.split("\n", 1)
    assert summary == f"Write sequence {cli['write_sequence']}. 1 to handle."
    read = json.loads(payload)
    assert set(read) == {"write_sequence", "steps", "pause"}
    # The pause still names the planned work, which waits on nothing the guide can see but the count.
    assert read["pause"] is None and read["steps"]["current"]["work"]["commands"]
    # Gate A checklist I2 / #504 item 4, pinned: the item's activity and its sentence are not in the chat's read. A guard: it
    # turns red the day the read gives them, and the guide's rule 10 can then be walked here with the item's own words.
    assert STOPPED not in chat and "fit.baseline" not in chat
    assert unchanged


def test_the_status_read_names_the_attempt_to_handle_by_its_id_only(killed):
    """Gate A checklist I2 / #504 item 4, pinned: the status read gives the Attempt's id and not its sentence. A guard: it turns
    red the day the status read gives the sentence guide §10 needs."""
    _, cli, _, status, _ = killed
    assert status.startswith("Study status fields.\n")
    next_step = json.loads(status.split("\n", 1)[1])["next_step"]
    attempt, = next_step["to_handle"]
    assert attempt == cli["todo"][0]["runs"][0]["execution_id"] and STOPPED not in status
