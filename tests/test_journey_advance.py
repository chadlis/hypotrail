"""Exercise the advance command and its child-owned journal on synthetic Studies."""

import pytest

from _study_helpers import run_json
from test_journey_answer import snapshot
from test_tabular_init import initialize, inputs

from hypotrail import cli
from hypotrail.core import lock, study_write, write_journal
from hypotrail.core.errors import HypotrailError


RUN = {"command": "run", "arguments": ["ml", "--config", "linear", "--partition", "dev"]}
ASSESS = {
    "command": "assess",
    "arguments": ["--scorer", "mae", "--references", "synthetic-references-id"],
}
COMPARE = {
    "command": "compare",
    "arguments": ["--control", "synthetic-control", "--candidate", "synthetic-candidate"],
}
REFUSAL = {"code": "SCORER_NOT_FOUND", "message": "Unknown synthetic Scorer.", "stage": "config", "details": {}}


@pytest.fixture
def study(tmp_path, inputs):
    folder = tmp_path / "study"
    initialize(inputs, folder)
    return folder


def advance(study, sequence=2):
    return run_json("journey", "advance", "--study", study, "--read-sequence", sequence,
                    "--request-id", "synthetic-advance")


def plan_view(study, commands, *, next_after=6, kind="action"):
    sequence = write_journal.write_sequence(study)
    reached_next = sequence >= next_after
    return {
        "write_sequence": sequence,
        "pause": {
            "id": "synthetic-next" if reached_next else "synthetic-work",
            "kind": "decision" if reached_next else kind,
            "then": {
                "text": [{"text": "Next: run the planned work, run without asking you."}],
                "commands": [] if reached_next else commands,
            },
            "panel_line": "the path, Models" if reached_next else None,
        },
    }


def journal_child(study, *, refuse_assess=False):
    """Stand in for computation while the launcher, parser and Study journal remain real."""
    calls = []

    def invoke(argv):
        calls.append(list(argv))
        command = argv[0]
        options = dict(argument.split("=", 1) for argument in argv if "=" in argument)
        submitted = int(options["--read-sequence"])
        request = options.get("--request-id")
        assert options["--study"] == str(study) and "--json" in argv
        if command == "run":
            assert argv[1] == "ml"
            assert submitted == 2 and options["--config"] == "linear"
            assert options["--partition"] == "dev" and request.startswith("synthetic-advance")
            payload = {
                "ok": True, "replayed": False,
                "attempt": {"attempt_id": "synthetic-attempt-id", "request_id": request,
                            "technical_status": "completed", "configuration": {"id": "linear", "declared": {}}},
                "observation_set_id": "synthetic-observations-id",
            }
            journal_command = study_write.RUN_ML
            written = (("attempt", "synthetic-attempt-id"), ("observation_set", "synthetic-observations-id"))
        else:
            assert command == "assess" and submitted == 4 and request is None
            assert options["--observations"] == "synthetic-observations-id"
            if refuse_assess:
                return 2, {"ok": False, "error": REFUSAL}
            payload = {"ok": True, "assessment": {"assessment_id": "synthetic-assessment-id"}}
            journal_command = study_write.ASSESS
            written = (("assessment", "synthetic-assessment-id"),)

        try:
            with lock.writer_lock(study), write_journal.writing(study, journal_command, request) as write:
                write_journal.require_current(study, submitted)
                write.begin()
                for kind, identifier in written:
                    write.wrote(kind, identifier)
        except HypotrailError as error:
            return error.exit_code, {"ok": False, "error": error.to_dict()}
        return 0, payload

    return calls, invoke


@pytest.mark.parametrize("suffix", [[], [COMPARE]], ids=["two-command-plan", "stop-at-next-pause"])
def test_advances_two_writers_with_the_printed_observation_id_and_child_sequence(study, monkeypatch, suffix):
    plan = [RUN, ASSESS, *suffix]
    calls, child = journal_child(study)
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan), raising=False)
    monkeypatch.setattr(cli, "_advance_child", child, raising=False)

    code, reply, err = advance(study)

    assert code == 0 and err == ""
    assert reply["ok"] is True
    assert [entry["command"] for entry in reply["ran"]] == ["run", "assess"]
    assert reply["not_run"] == suffix
    assert reply["pause"]["id"] == "synthetic-next"
    assert reply["panel_line"] == "the path, Models"
    assert reply["write_sequence"] == 6
    request = next(arg.split("=", 1)[1] for arg in calls[0] if arg.startswith("--request-id="))
    for value in ("linear", request, "synthetic-observations-id"):
        assert value in reply["details_line"]
    assert len(calls) == 2
    assert [(entry["command"], entry["phase"]) for entry in write_journal.entries(study)[2:]] == [
        ("run ml", "begin"), ("run ml", "end"), ("assess", "begin"), ("assess", "end"),
    ]


def test_refusal_in_the_second_writer_keeps_the_completed_prefix_and_unstarted_suffix(study, monkeypatch):
    plan = [RUN, ASSESS, COMPARE]
    calls, child = journal_child(study, refuse_assess=True)
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan), raising=False)
    monkeypatch.setattr(cli, "_advance_child", child, raising=False)

    code, reply, _ = advance(study)

    assert code == 2 and reply["ok"] is False
    assert reply["error"] == REFUSAL
    assert reply["refused"] == {"command": "assess", "started": True}
    assert [entry["command"] for entry in reply["ran"]] == ["run"]
    assert reply["not_run"] == [COMPARE]
    assert len(calls) == 2
    assert [(entry["command"], entry["phase"]) for entry in write_journal.entries(study)[2:]] == [
        ("run ml", "begin"), ("run ml", "end"),
    ]


def test_an_intervening_writer_does_not_supply_the_next_sequence(study, monkeypatch):
    plan = [RUN, ASSESS]
    _, child = journal_child(study)

    def interrupted(argv):
        result = child(argv)
        if argv[0] == "run":
            with lock.writer_lock(study), write_journal.writing(study, study_write.COMPARE) as write:
                write.begin()
                write.wrote("comparison", "synthetic-intervening-comparison")
        return result

    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan, next_after=100), raising=False)
    monkeypatch.setattr(cli, "_advance_child", interrupted, raising=False)

    code, reply, _ = advance(study)

    assert code == 6 and reply["error"]["code"] == "STUDY_CHANGED"
    assert [(entry["command"], entry["phase"]) for entry in write_journal.entries(study)[2:]] == [
        ("run ml", "begin"), ("run ml", "end"), ("compare", "begin"), ("compare", "end"),
    ]


def test_the_next_waiting_pause_can_share_the_same_step_id(study, monkeypatch):
    plan = [RUN, ASSESS]
    calls, child = journal_child(study)

    def view(folder):
        result = plan_view(folder, plan, next_after=100)
        if result["write_sequence"] == 4:
            result["pause"]["kind"] = "choice"
        return result

    monkeypatch.setattr(cli, "_advance_view", view)
    monkeypatch.setattr(cli, "_advance_child", child)

    code, reply, err = advance(study)
    assert code == 0 and err == ""
    assert reply["pause"]["kind"] == "choice"
    assert len(calls) == 1 and reply["not_run"] == [ASSESS]
    assert write_journal.write_sequence(study) == 4


def test_the_next_id_must_match_the_childs_journal(study, monkeypatch):
    plan = [RUN, ASSESS]
    calls, child = journal_child(study)

    def wrong_observation(argv):
        code, reply = child(argv)
        return code, {**reply, "observation_set_id": "unverified-id"}

    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan))
    monkeypatch.setattr(cli, "_advance_child", wrong_observation)

    code, reply, _ = advance(study)
    assert code == 4 and reply["error"]["code"] == "INFRASTRUCTURE_FAILURE"
    assert len(calls) == 1 and reply["not_run"] == [ASSESS]
    assert write_journal.write_sequence(study) == 4


@pytest.mark.parametrize("kind", ["decision", "choice"])
def test_waiting_for_a_decision_does_not_start_any_writer(study, monkeypatch, kind):
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, [RUN], kind=kind), raising=False)
    assert_refused_without_a_write(study, monkeypatch, "NOTHING_TO_ADVANCE")


@pytest.mark.parametrize(("arguments", "refusal"), [
    (["agent", "--mode", "llm_live"], "LIVE_MODE_REFUSED"),
    (["ml", "--partition", "public_check"], "PUBLIC_CHECK_REFUSED"),
])
def test_run_tool_refusals_apply_before_starting_a_planned_writer(study, monkeypatch, arguments, refusal):
    plan = [{"command": "run", "arguments": arguments}]
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan), raising=False)
    assert_refused_without_a_write(study, monkeypatch, refusal)


def assert_refused_without_a_write(study, monkeypatch, refusal):
    def unstarted(_argv):
        pytest.fail("The refused command must not start a child")

    monkeypatch.setattr(cli, "_advance_child", unstarted, raising=False)
    before = snapshot(study)
    code, reply, _ = advance(study)
    assert code != 0 and reply["error"]["code"] == refusal
    assert snapshot(study) == before
