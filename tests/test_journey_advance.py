"""Exercise the advance command and its child-owned journal on synthetic Studies."""

import datetime
import json
import shutil
from pathlib import Path

import pytest

from _study_helpers import run_json
from test_explore import STEP_NINE, exploration_study, explore_cli, target_analysis_study
from test_journey_answer import snapshot
from test_tabular_init import initialize, inputs
from test_tabular_journey_choices import _record_synthetic_choice

from hypotrail import cli
from hypotrail.core import canonical, data, lock, state, study_write, write_journal
from hypotrail.core import study as layout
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


@pytest.mark.parametrize("interleave", ["before_refresh", "during_refresh", "failed_refresh"])
def test_models_advance_does_not_return_a_pause_beyond_its_verified_writes(study, monkeypatch, interleave):
    _, child = journal_child(study)

    def other_writer():
        with lock.writer_lock(study), write_journal.writing(study, study_write.COMPARE) as write:
            write.begin()
            write.wrote("comparison", "synthetic-intervening-comparison")

    def refreshed(folder):
        view = plan_view(folder, [RUN, ASSESS])
        if view["write_sequence"] < 6:
            work = view.pop("pause")["then"]
            view["steps"] = {"current": {"step": "models", "work": work}}
        elif interleave != "before_refresh":
            other_writer()
            if interleave == "failed_refresh":
                raise OSError("Synthetic publication overlapped the refresh")
        return view

    def interrupted(argv, *, models):
        assert models
        result = child(argv)
        if argv[0] == "assess" and interleave == "before_refresh":
            other_writer()
        return result

    monkeypatch.setattr(cli, "_advance_view", refreshed)
    monkeypatch.setattr(cli, "_advance_child", interrupted)

    code, reply, _ = advance(study)

    assert code == 6 and reply["error"]["code"] == "STUDY_CHANGED"
    assert reply["error"]["details"]["read_sequence"] == 6
    assert reply["write_sequence"] == write_journal.write_sequence(study) == 8
    assert [entry["command"] for entry in reply["ran"]] == ["run", "assess"]
    assert reply["not_run"] == [] and reply["pause"] is None


def test_models_advance_reports_failed_writer_sequence_without_a_later_pause(study, monkeypatch):
    _, child = journal_child(study)

    def refreshed(folder):
        view = plan_view(folder, [RUN, ASSESS])
        if view["write_sequence"] < 6:
            work = view.pop("pause")["then"]
            view["steps"] = {"current": {"step": "models", "work": work}}
        return view

    def failed_child(argv, *, models):
        assert models
        if argv[0] == "run":
            return child(argv)
        try:
            with lock.writer_lock(study), write_journal.writing(study, study_write.ASSESS) as write:
                write.begin()
                raise RuntimeError("Synthetic writer failure")
        except RuntimeError:
            return 4, {"ok": False, "error": {**REFUSAL, "code": "INFRASTRUCTURE_FAILURE"}}

    monkeypatch.setattr(cli, "_advance_view", refreshed)
    monkeypatch.setattr(cli, "_advance_child", failed_child)

    code, reply, _ = advance(study)

    assert code == 4 and reply["error"]["code"] == "INFRASTRUCTURE_FAILURE"
    assert reply["write_sequence"] == write_journal.write_sequence(study) == 6
    assert [entry["command"] for entry in reply["ran"]] == ["run"]
    assert reply["not_run"] == [] and reply["pause"] is None


def test_models_advance_does_not_report_a_receipt_with_an_extra_record(study, monkeypatch):
    def refreshed(folder):
        view = plan_view(folder, [RUN], next_after=4)
        if view["write_sequence"] == 2:
            work = view.pop("pause")["then"]
            view["steps"] = {"current": {"step": "models", "work": work}}
        return view

    def child(argv, *, models):
        assert models and argv[0:2] == ["run", "ml"]
        request = next(argument.split("=", 1)[1] for argument in argv if argument.startswith("--request-id="))
        receipt = {"attempt_id": "synthetic-model-attempt", "request_id": request}
        with lock.writer_lock(study), write_journal.writing(study, study_write.RUN_ML, request) as write:
            write.begin()
            write.wrote("attempt", receipt["attempt_id"])
            write.wrote("observation_set", "synthetic-model-observation")
            write.wrote("comparison", "synthetic-extra-record")
        return 0, {"ok": True, "attempt": receipt, "observation_set_id": "synthetic-model-observation"}

    monkeypatch.setattr(cli, "_advance_view", refreshed)
    monkeypatch.setattr(cli, "_advance_child", child)

    code, reply, _ = advance(study)

    assert code == 4 and reply["error"]["code"] == "INFRASTRUCTURE_FAILURE"
    assert reply["write_sequence"] == write_journal.write_sequence(study) == 4
    assert reply["ran"] == [] and reply["details_line"] is None and reply["pause"] is None


@pytest.mark.parametrize("arguments", [
    ["run", "ml", "--config=linear", "--partition=public_check", "--request-id=synthetic-partition"],
    ["run", "ml", "--config=linear", "--partition=held_out", "--request-id=synthetic-partition"],
    ["run", "ml", "--config=linear", "--partition=dev", "--request-id=synthetic-retry", "--retry-of=synthetic-attempt"],
    ["assess", "--observations=synthetic-observations", "--scorer=regression_mae_v1", "--references=tabular_dev", "--examples-dir=unused"],
    ["compare", "--control=synthetic-control", "--candidate=synthetic-candidate"],
    ["--evaluator", "assess", "--observations=synthetic-observations", "--scorer=regression_mae_v1", "--references=tabular_dev"],
])
def test_private_models_child_refuses_other_work_before_opening_the_study(arguments, tmp_path, monkeypatch, capsys):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Private Models child accessed the Study for a refused command")

    monkeypatch.setattr(layout, "read_spec", forbidden)
    code = cli.main([*arguments, f"--study={tmp_path / 'unused'}", "--read-sequence=0", "--json"], _models_child=True)
    result = capsys.readouterr()
    assert code == 2 and json.loads(result.out)["error"]["code"] == "COMMAND_NOT_ALLOWED"


@pytest.mark.parametrize("tampered", [False, True])
def test_native_model_choice_advance_authenticates_each_comparison_receipt(study, monkeypatch, tampered):
    sequence = write_journal.write_sequence(study)
    commands = [
        {"command": "compare", "arguments": ["--control=synthetic-baseline", f"--candidate={candidate}"]}
        for candidate in ("synthetic-linear", "synthetic-variant")
    ]

    def current(_study):
        cursor = write_journal.write_sequence(study)
        done = (cursor - sequence) // 2
        if done == len(commands):
            return {
                "write_sequence": cursor, "pause": {"id": "model_choice", "kind": "choice"},
                "steps": {"current": {"step": "model_choice"}},
            }
        return {
            "write_sequence": cursor, "pause": None,
            "steps": {"current": {
                "step": "model_choice", "work": {"commands": commands[done:], "text": "Next: the model comparison."},
            }},
        }

    def child(argv, *, models=False):
        assert models
        cursor = write_journal.write_sequence(study)
        done = (cursor - sequence) // 2
        assert argv == ["compare", f"--study={study}", *commands[done]["arguments"], f"--read-sequence={cursor}", "--json"]
        comparison_id = f"synthetic-comparison-{done}"
        with lock.writer_lock(study), write_journal.writing(study, study_write.COMPARE) as receipt:
            receipt.begin()
            receipt.wrote(study_write.COMPARISON, comparison_id)
            if tampered:
                receipt.wrote(study_write.ASSESSMENT, "synthetic-unexpected-record")
        return 0, {"ok": True, "comparison": {"comparison_id": comparison_id}}

    monkeypatch.setattr(cli, "_advance_view", current)
    monkeypatch.setattr(cli, "_advance_child", child)
    code, result, _ = advance(study)
    assert result["write_sequence"] == write_journal.write_sequence(study)
    if tampered:
        assert code == 4 and result["error"]["code"] == "INFRASTRUCTURE_FAILURE"
        assert result["ran"] == [] and result["not_run"] == commands[1:] and result["pause"] is None
    else:
        assert code == 0 and result["pause"]["id"] == "model_choice"
        assert [item["command"] for item in result["ran"]] == ["compare", "compare"]
        assert result["not_run"] == []


@pytest.mark.parametrize("refuse_comparison", [False, True])
def test_native_variants_advance_continues_until_the_model_choice_pause(study, monkeypatch, refuse_comparison):
    sequence = write_journal.write_sequence(study)
    plans = [
        {"command": "assess", "arguments": [
            "--observations=synthetic-variant-observation", "--scorer=regression_mae_v1", "--references=tabular_dev",
        ]},
        {"command": "compare", "arguments": ["--control=synthetic-baseline", "--candidate=synthetic-linear"]},
        {"command": "compare", "arguments": ["--control=synthetic-baseline", "--candidate=synthetic-variant-assessment"]},
    ]
    completed_variant = {"step": "model_variant", "state": "done", "panel_line": [{"text": "Synthetic Variants panel line."}]}

    def current(_study):
        cursor = write_journal.write_sequence(study)
        done = (cursor - sequence) // 2
        step = "model_choice" if done else "model_variant"
        position = {"step": step}
        pause = None
        if done == len(plans):
            pause = {"id": "model_choice", "kind": "choice"}
        else:
            position["work"] = {"commands": plans[done:1] if not done else plans[done:], "text": "Next: synthetic work."}
        return {"write_sequence": cursor, "pause": pause, "steps": {"current": position, "list": [completed_variant] if done else []}}

    def child(argv, *, models=False):
        assert models
        cursor = write_journal.write_sequence(study)
        plan = plans[(cursor - sequence) // 2]
        command = plan["command"]
        assert argv == [command, f"--study={study}", *plan["arguments"], f"--read-sequence={cursor}", "--json"]
        if refuse_comparison and command == "compare":
            return 2, {"ok": False, "error": REFUSAL}
        kind = {"assess": study_write.ASSESSMENT, "compare": study_write.COMPARISON}[command]
        identifier = f"synthetic-{kind}-{cursor}"
        with lock.writer_lock(study), write_journal.writing(study, command) as receipt:
            receipt.begin()
            receipt.wrote(kind, identifier)
        return 0, {"ok": True, kind: {f"{kind}_id": identifier}}

    monkeypatch.setattr(cli, "_advance_view", current)
    monkeypatch.setattr(cli, "_advance_child", child)
    code, result, _ = advance(study)
    assert result["panel_line"] == completed_variant["panel_line"]
    assert result["panel_line_after"] == 1
    if refuse_comparison:
        assert code == 2 and result["error"] == REFUSAL and result["pause"] is None
        assert result["refused"] == {"command": "compare", "started": True}
        assert [item["command"] for item in result["ran"]] == ["assess"]
        assert result["not_run"] == plans[2:] and result["write_sequence"] == sequence + 2
    else:
        assert code == 0 and result["pause"]["id"] == "model_choice"
        assert [item["command"] for item in result["ran"]] == ["assess", "compare", "compare"]
        assert result["not_run"] == [] and result["write_sequence"] == sequence + 6


@pytest.mark.parametrize(("resumed", "refused_at"), [(0, None), (1, None), (2, None), (3, None), (0, 1), (0, 2)])
def test_native_variants_advance_scores_each_authenticated_fit_in_the_same_call(study, monkeypatch, resumed, refused_at):
    configurations = ("ridge_nested_cv", "ebm")
    requests = ("synthetic-ridge-fit", "synthetic-ebm-fit")
    observations = ("synthetic-ridge-observations", "synthetic-ebm-observations")
    fits = [
        {"command": "run", "arguments": ["ml", f"--config={config}", "--partition=dev", f"--request-id={request}"]}
        for config, request in zip(configurations, requests, strict=True)
    ]
    assessments = [
        {"command": "assess", "arguments": [
            f"--observations={observation}", "--scorer=regression_mae_v1", "--references=tabular_dev",
        ]}
        for observation in observations
    ]
    lines = ("Fit ridge", "Fit EBM", "Assess ridge", "Assess EBM")

    def refreshed(folder):
        sequence = write_journal.write_sequence(folder)
        completed = (sequence - 2) // 2
        if completed == 4:
            return {"write_sequence": sequence, "pause": {"id": "model_choice", "kind": "blocked"}}
        next_group = 2 if completed < 2 else 4
        work = {
            "commands": [*fits, *assessments][completed:next_group],
            "text": "\n".join(lines[completed:]),
            "deferred_commands": ["assess"] * (4 - next_group),
        }
        return {"write_sequence": sequence, "pause": None, "steps": {"current": {"step": "model_variant", "work": work}}}

    def write_receipt(index):
        if index < 2:
            request, observation = requests[index], observations[index]
            identifier = f"synthetic-variant-attempt-{index}"
            command = study_write.RUN_ML
            marks = [("attempt", identifier), ("observation_set", observation)]
            reply = {"attempt": {"attempt_id": identifier}, "observation_set_id": observation}
        else:
            request = None
            identifier = f"synthetic-variant-assessment-{index}"
            command = study_write.ASSESS
            marks = [("assessment", identifier)]
            reply = {"assessment": {"assessment_id": identifier}}
        with lock.writer_lock(study), write_journal.writing(study, command, request) as write:
            write.begin()
            for kind, identifier in marks:
                write.wrote(kind, identifier)
        return 0, {"ok": True, **reply}

    def child(arguments, *, models):
        assert models
        sequence = write_journal.write_sequence(study)
        index = (sequence - 2) // 2
        assert f"--read-sequence={sequence}" in arguments
        if index < 2:
            assert arguments[:2] == ["run", "ml"] and f"--request-id={requests[index]}" in arguments
        else:
            assert arguments[0] == "assess" and f"--observations={observations[index - 2]}" in arguments
        return (2, {"ok": False, "error": REFUSAL}) if index == refused_at else write_receipt(index)

    for index in range(resumed):
        write_receipt(index)
    monkeypatch.setattr(cli, "_advance_view", refreshed)
    monkeypatch.setattr(cli, "_advance_child", child)

    code, reply, _ = advance(study, 2 + 2 * resumed)

    completed = refused_at if refused_at is not None else 4
    assert [item["line"] for item in reply["ran"]] == list(lines[resumed:completed])
    assert reply["write_sequence"] == write_journal.write_sequence(study) == 2 + 2 * completed
    if refused_at is None:
        assert code == 0 and reply["pause"]["id"] == "model_choice" and reply["not_run"] == []
    elif refused_at == 2:
        assert code == 2 and reply["error"] == REFUSAL and reply["not_run"] == assessments[1:]
    else:
        assert code == 2 and reply["error"] == REFUSAL
        assert reply["not_run"] == [{"command": "assess", "line": line} for line in lines[2:]]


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


@pytest.mark.parametrize("segments", [False, True], ids=["plain-text", "segments"])
def test_step_work_without_a_pause_uses_the_cores_progress_lines(study, monkeypatch, segments):
    lines = ["Next: fit the line, run without asking you.", "Next: score the line, run without asking you."]
    calls, child = journal_child(study)
    text = "\n".join(lines)

    def view(folder):
        result = plan_view(folder, [RUN, ASSESS])
        if result["write_sequence"] < 6:
            result["pause"] = None
            result["steps"] = {"current": {
                "step": "synthetic-automatic", "work": {
                    "commands": [RUN, ASSESS], "text": [{"text": text}] if segments else text,
                },
            }}
        return result

    monkeypatch.setattr(cli, "_advance_view", view)
    monkeypatch.setattr(cli, "_advance_child", child)
    code, reply, _ = advance(study)

    assert code == 0 and len(calls) == 2
    assert [row["line"] for row in reply["ran"]] == lines
    assert reply["pause"]["id"] == "synthetic-next"


def test_a_failed_refresh_preserves_the_first_writer_refusal(study, monkeypatch):
    plan = [RUN, ASSESS, COMPARE]
    calls, child = journal_child(study, refuse_assess=True)

    def view(folder):
        if len(calls) == 2:
            raise HypotrailError("SYNTHETIC_REFRESH_FAILED", "The synthetic view is unavailable.", stage="journey")
        return plan_view(folder, plan)

    monkeypatch.setattr(cli, "_advance_view", view)
    monkeypatch.setattr(cli, "_advance_child", child)
    code, reply, _ = advance(study)

    assert code == 2 and reply["error"] == REFUSAL
    assert [row["command"] for row in reply["ran"]] == ["run"]
    assert reply["not_run"] == [COMPARE]
    assert reply["write_sequence"] == 4


def test_guarded_children_own_scope_checks_without_a_full_status_read(study, monkeypatch):
    def forbidden(_study):
        pytest.fail("Advance must not scan all Attempt artifacts before a guarded child runs")

    monkeypatch.setattr(state, "status", forbidden)
    calls, child = journal_child(study)
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, [RUN, ASSESS]))
    monkeypatch.setattr(cli, "_advance_child", child)
    code, reply, _ = advance(study)

    assert code == 0 and reply["write_sequence"] == 6 and len(calls) == 2


def test_terminal_pause_without_an_id_stops_the_sequence(study, monkeypatch):
    calls, child = journal_child(study)

    def view(folder):
        result = plan_view(folder, [RUN, ASSESS])
        if result["write_sequence"] == 4:
            result["pause"] = {"id": None, "kind": "complete"}
        return result

    monkeypatch.setattr(cli, "_advance_view", view)
    monkeypatch.setattr(cli, "_advance_child", child)
    code, reply, _ = advance(study)

    assert code == 0 and len(calls) == 1
    assert reply["not_run"] == [ASSESS]


def synthetic_workload(examples):
    workload = examples / "synthetic"
    workload.mkdir(parents=True)
    dates = [datetime.date(2000, 1, day).isoformat() for day in range(1, 21)]
    columns = ["date", "first", "second", "total"]
    rows = [f"{day},{index},2,{index + 2}\n" for index, day in enumerate(dates)]
    source = workload / "daily.csv"
    source.write_text(",".join(columns) + "\n" + "".join(rows), encoding="utf-8")
    (workload / "notice.md").write_text("Synthetic data generated by this test.\n", encoding="utf-8")
    files = {
        "workload.json": {
            "schema_version": "workload/1",
            "track": "temporal_regression",
            "data_file": source.name,
            "question": "Can yesterday's value predict today's synthetic count?",
            "objective": "Measure the one-day baseline on dev.",
            "limitations": ["The daily counts are synthetic."],
            "id_prefix": "synthetic",
            "date_column": "date",
            "target_column": "total",
            "target_unit": "counts",
            "period_k": 1,
            "forbidden_features": ["total"],
            "allowed_target_features": [{"name": "lag_1", "kind": "lag", "period": 1}],
            "partitions": {"train": [dates[1], dates[9]], "dev": [dates[10], dates[-1]]},
            "configurations": {
                "seasonal_1": {"kind": "seasonal_baseline", "period_k": 1, "post_processing": {"clip_min": 0}},
            },
        },
        "data-sources.lock.json": {"sources": [{
            "dataset_id": "synthetic",
            "local_path": source.name,
            "sha256": data.sha256_file(source),
            "size_bytes": source.stat().st_size,
            "notice": "notice.md",
            "license": "CC0-1.0",
            "native_key": "date",
            "date_min": dates[0],
            "date_max": dates[-1],
            "rows": len(dates),
        }]},
        "data-checks.json": {
            "dataset_id": "synthetic",
            "kind": "daily_series",
            "columns": columns,
            "total_column": "total",
            "part_columns": ["first", "second"],
        },
    }
    for name, value in files.items():
        (workload / name).write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def actual_writers_study(tmp_path, monkeypatch):
    # The run tool resolves Workloads beside its source checkout. Give the children
    # an isolated checkout containing the real package and only synthetic data.
    src = tmp_path / "src"
    shutil.copytree(
        Path(cli.__file__).parent, src / "hypotrail",
        ignore=shutil.ignore_patterns("__pycache__", "examples"),
    )
    monkeypatch.setenv("PYTHONPATH", str(src))
    examples = tmp_path / "examples"
    synthetic_workload(examples)
    study = tmp_path / "study"
    code, initialized, err = run_json("init", "--workload", "synthetic", "--examples-dir", examples, "--study", study)
    assert code == 0, (initialized, err)
    return study, initialized["references_id"]


def actual_writers_plan(references, scorer):
    return [
        {"command": "run", "arguments": ["ml", "--config", "seasonal_1", "--partition", "dev"]},
        {"command": "assess", "arguments": ["--scorer", scorer, "--references", references]},
        COMPARE,
    ]


def test_journey_advance_records_an_attempt_then_an_assessment(actual_writers_study, monkeypatch):
    study, references = actual_writers_study
    commands = actual_writers_plan(references, "regression_mae_v1")
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, commands))

    code, reply, err = advance(study)

    assert code == 0, (reply, err)
    assert [record["command"] for record in reply["ran"]] == ["run", "assess"]
    assert reply["not_run"] == [COMPARE]
    assert reply["pause"]["id"] == "synthetic-next"
    assert reply["write_sequence"] == 6
    read = state.status(study)
    attempt, = read["attempts"]
    assessment, = read["assessments"]
    assert attempt["partition"] == "dev"
    assert attempt["observation_set_id"] == assessment["observation_set_id"]
    assert attempt["observation_set_id"] in reply["details_line"]
    journal = write_journal.entries(study)[2:]
    assert [(entry["command"], entry["phase"]) for entry in journal] == [
        ("run ml", "begin"), ("run ml", "end"), ("assess", "begin"), ("assess", "end"),
    ]
    assert journal[1]["written"] == [
        {"kind": "attempt", "id": attempt["attempt_id"]},
        {"kind": "observation_set", "id": attempt["observation_set_id"]},
    ]
    assert journal[3]["written"] == [{"kind": "assessment", "id": assessment["assessment_id"]}]


def test_journey_advance_preserves_real_first_write_on_assess_refusal(actual_writers_study, monkeypatch):
    study, references = actual_writers_study
    commands = actual_writers_plan(references, "synthetic-unknown-scorer")
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, commands))

    code, reply, err = advance(study)

    assert code == 2, (reply, err)
    assert reply["error"]["code"] == "SCORER_NOT_REGISTERED"
    assert reply["refused"] == {"command": "assess", "started": True}
    assert [record["command"] for record in reply["ran"]] == ["run"]
    assert reply["not_run"] == [COMPARE]
    assert reply["pause"]["id"] == "synthetic-work"
    assert reply["write_sequence"] == 4
    read = state.status(study)
    assert len(read["attempts"]) == 1
    assert read["assessments"] == []
    journal = write_journal.entries(study)[2:]
    assert [(entry["command"], entry["phase"]) for entry in journal] == [("run ml", "begin"), ("run ml", "end")]


def test_a_report_is_not_a_planned_study_writer(study, monkeypatch):
    plan = [{"command": "report", "arguments": ["--out", "unwritten-report.html"]}]
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan))
    assert_refused_without_a_write(study, monkeypatch, "COMMAND_NOT_ALLOWED")


@pytest.mark.parametrize("exploration_study", [True], indirect=True)
def test_advance_runs_the_planned_split_without_reading_the_target(exploration_study, monkeypatch):
    study, _ = exploration_study
    plan = [{"command": "explore", "arguments": ["--analysis", "split"]}]
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan, next_after=4))

    code, reply, err = advance(study)

    assert code == 0 and err == "", reply
    assert [record["command"] for record in reply["ran"]] == ["explore"]
    assert reply["pause"]["id"] == "synthetic-next" and reply["write_sequence"] == 4
    before = write_journal.entries(study)
    begin, end = before[2:]
    assert begin["command"] == end["command"] == "explore"
    assert (begin["phase"], end["phase"], end["outcome"]) == ("begin", "end", "completed")
    assert begin["request_id"] == end["request_id"] == "synthetic-advance-1"
    exploration, marker = end["written"]
    assert exploration["kind"] == "exploration"
    assert marker == {"kind": "exploration_without_target", "id": exploration["id"]}

    # A retry while the engine still offers this plan reuses the child's exact request.
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan))
    code, reply, err = advance(study, sequence=4)
    assert code == 0 and err == "" and reply["write_sequence"] == 4, reply
    assert write_journal.entries(study) == before

    code, reply, _ = run_json(
        "journey", "advance", "--study", study, "--read-sequence", 2, "--request-id", "synthetic-new-advance",
    )
    assert code != 0 and reply["error"]["code"] == "STUDY_CHANGED"
    assert write_journal.entries(study) == before


@pytest.mark.parametrize(("arguments", "refusal"), [
    ([], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "quality"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "data_card"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "distribution"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "correlation"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "target_summary"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "special_values"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "mean_by"], "COMMAND_NOT_ALLOWED"),
    (["--analysis", "split", "--partition", "public_check"], "PUBLIC_CHECK_REFUSED"),
    (["--analysis", "split", "--column", "model_year"], "OPTION_NOT_ALLOWED"),
    (["--analysis", "split", "--read-sequence", "2"], "OPTION_NOT_ALLOWED"),
    (["--analysis", "split", "--analysis", "split"], "OPTION_REPEATED"),
])
def test_planned_explore_refuses_an_unapproved_analysis_or_option(study, monkeypatch, arguments, refusal):
    plan = [{"command": "explore", "arguments": arguments}]
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan))
    assert_refused_without_a_write(study, monkeypatch, refusal)


def test_advance_split_requires_a_non_target_journal_marker(exploration_study, monkeypatch):
    study, _ = exploration_study
    plan = [{"command": "explore", "arguments": ["--analysis=split"]}]
    monkeypatch.setattr(cli, "_advance_view", lambda folder: plan_view(folder, plan, next_after=4))
    actual_since = write_journal.since

    def wrong_marker(folder, sequence):
        current, entries = actual_since(folder, sequence)
        begin, end = entries
        written = [{**item, "kind": "target_look"} if item["kind"] == "exploration_without_target" else item
                   for item in end["written"]]
        return current, [begin, {**end, "written": written}]

    monkeypatch.setattr(write_journal, "since", wrong_marker)
    code, reply, _ = advance(study)
    assert code == 4 and reply["error"]["code"] == "INFRASTRUCTURE_FAILURE"
    assert reply["refused"] == {"command": "explore", "started": True}
    assert reply["ran"] == []
    assert write_journal.write_sequence(study) == 4


QUALITY = {"command": "explore", "arguments": ["--analysis=quality"]}
DISTRIBUTION = {"command": "explore", "arguments": ["--analysis=distribution", "--column=horsepower"]}
STRUCTURAL_PROGRESS = ("Synthetic quality progress.", "Synthetic distribution progress.")


def structural_view(study, commands, *, step="structural_eda", with_pause=False):
    sequence = write_journal.write_sequence(study)
    if sequence >= 6:
        return plan_view(study, [], next_after=6)
    work = {"commands": commands, "text": "\n".join(STRUCTURAL_PROGRESS)}
    return {
        "write_sequence": sequence,
        "pause": {"kind": "action", "then": work} if with_pause else None,
        "steps": {"current": {"step": step, "work": work}},
    }


def assert_structural_entries(study):
    quality_begin, quality_end, distribution_begin, distribution_end = write_journal.entries(study)[2:]
    for index, (begin, end) in enumerate(((quality_begin, quality_end), (distribution_begin, distribution_end)), 1):
        assert begin["command"] == end["command"] == "explore"
        assert (begin["phase"], end["phase"], end["outcome"]) == ("begin", "end", "completed")
        assert begin["request_id"] == end["request_id"] == f"synthetic-advance-{index}"
        exploration, marker = end["written"]
        assert exploration["kind"] == "exploration"
        assert marker == {"kind": "exploration_without_target", "id": exploration["id"]}


def test_advance_runs_only_the_two_ordered_structural_analyses(exploration_study, monkeypatch):
    study, _ = exploration_study
    monkeypatch.setattr(cli, "_advance_view", lambda folder: structural_view(folder, [QUALITY, DISTRIBUTION]))
    real_child = cli._advance_child
    receipts = []

    def observe_child(arguments):
        code, payload = real_child(arguments)
        assert code == 0, payload
        receipts.append(payload["exploration"])
        return code, payload

    monkeypatch.setattr(cli, "_advance_child", observe_child)
    code, reply, err = advance(study)
    assert code == 0 and err == "", reply
    assert reply["ran"] == [{"command": "explore", "line": line} for line in STRUCTURAL_PROGRESS]
    assert reply["not_run"] == [] and reply["details_line"] is None
    assert reply["pause"]["id"] == "synthetic-next" and reply["write_sequence"] == 6
    assert [(record["analysis"], record["column"], record["reads_target"]) for record in receipts] == [
        ("quality", None, False), ("distribution", "horsepower", False),
    ]
    assert_structural_entries(study)


@pytest.mark.parametrize("mark_replayed_write_as_target", [False, True])
def test_structural_advance_retries_with_the_same_request_ids(exploration_study, monkeypatch, mark_replayed_write_as_target):
    study, export = exploration_study
    monkeypatch.setattr(cli, "_advance_view", lambda folder: structural_view(folder, [QUALITY, DISTRIBUTION]))
    original = export.read_bytes()
    real_child = cli._advance_child

    def remove_export_after_quality(arguments):
        code, payload = real_child(arguments)
        if code == 0 and payload["exploration"]["analysis"] == "quality" and not payload["replayed"]:
            export.unlink()
        return code, payload

    monkeypatch.setattr(cli, "_advance_child", remove_export_after_quality)
    code, refusal, _ = advance(study)
    assert code != 0 and refusal["error"]["code"] == "DATA_MISSING", refusal
    assert refusal["ran"] == [{"command": "explore", "line": STRUCTURAL_PROGRESS[0]}]
    assert refusal["write_sequence"] == 4 and write_journal.write_sequence(study) == 4
    prefix = write_journal.entries(study)

    export.write_bytes(original)
    if mark_replayed_write_as_target:
        actual_entries = write_journal.entries

        def wrong_marker(folder):
            entries = actual_entries(folder)
            written = [
                {**item, "kind": "target_look"} if item["kind"] == "exploration_without_target" else item
                for item in entries[-1]["written"]
            ]
            return [*entries[:-1], {**entries[-1], "written": written}]

        with monkeypatch.context() as changed:
            changed.setattr(write_journal, "entries", wrong_marker)
            code, refusal, _ = advance(study, sequence=4)
        assert code == 4 and refusal["error"]["code"] == "INFRASTRUCTURE_FAILURE", refusal
        assert refusal["ran"] == [] and write_journal.entries(study) == prefix
        return

    code, reply, err = advance(study, sequence=4)
    assert code == 0 and err == "" and reply["write_sequence"] == 6, reply
    assert write_journal.entries(study)[:4] == prefix
    assert_structural_entries(study)


@pytest.mark.parametrize(("step", "commands", "with_pause", "error"), (
    ("split", [QUALITY, DISTRIBUTION], False, "COMMAND_NOT_ALLOWED"),
    ("structural_eda", [QUALITY, DISTRIBUTION], True, "COMMAND_NOT_ALLOWED"),
    ("structural_eda", [QUALITY], False, "COMMAND_NOT_ALLOWED"),
    ("structural_eda", [DISTRIBUTION], False, "COMMAND_NOT_ALLOWED"),
    ("structural_eda", [DISTRIBUTION, QUALITY], False, "COMMAND_NOT_ALLOWED"),
    ("structural_eda", [RUN, DISTRIBUTION], False, "COMMAND_NOT_ALLOWED"),
    ("structural_eda", [{"command": "explore", "arguments": ["--analysis=quality", "--partition=public_check"]},
                        DISTRIBUTION], False, "PUBLIC_CHECK_REFUSED"),
    ("structural_eda", [{"command": "explore", "arguments": ["--analysis=quality", "--request-id=proposed-id"]},
                        DISTRIBUTION], False, "OPTION_NOT_ALLOWED"),
))
def test_structural_advance_refuses_outside_the_exact_work_plan(study, monkeypatch, step, commands, with_pause, error):
    monkeypatch.setattr(cli, "_advance_view", lambda folder: structural_view(folder, commands, step=step, with_pause=with_pause))
    assert_refused_without_a_write(study, monkeypatch, error)


def test_structural_advance_refuses_a_different_distribution_column(exploration_study, monkeypatch):
    study, _ = exploration_study
    wrong = {"command": "explore", "arguments": ["--analysis=distribution", "--column=model_year"]}
    monkeypatch.setattr(cli, "_advance_view", lambda folder: structural_view(folder, [QUALITY, wrong]))
    code, reply, _ = advance(study)
    assert code != 0 and reply["error"]["code"] == "COMMAND_NOT_ALLOWED", reply
    assert reply["ran"] == [{"command": "explore", "line": STRUCTURAL_PROGRESS[0]}]
    assert reply["refused"] == {"command": "explore", "started": False}
    assert write_journal.write_sequence(study) == 4


@pytest.mark.parametrize(("field", "value"), (("column", "model_year"), ("reads_target", True)))
def test_structural_advance_rejects_a_mismatched_child_receipt(exploration_study, monkeypatch, field, value):
    study, _ = exploration_study
    monkeypatch.setattr(cli, "_advance_view", lambda folder: structural_view(folder, [QUALITY, DISTRIBUTION]))
    real_child = cli._advance_child

    def wrong_receipt(arguments):
        code, payload = real_child(arguments)
        if code == 0 and payload["exploration"]["analysis"] == "distribution":
            return code, {**payload, "exploration": {**payload["exploration"], field: value}}
        return code, payload

    monkeypatch.setattr(cli, "_advance_child", wrong_receipt)
    code, reply, _ = advance(study)
    assert code == 4 and reply["error"]["code"] == "INFRASTRUCTURE_FAILURE", reply
    assert reply["ran"] == [{"command": "explore", "line": STRUCTURAL_PROGRESS[0]}]
    assert_structural_entries(study)


@pytest.mark.parametrize("replayed", [False, True], ids=["fresh", "replayed"])
def test_structural_advance_requires_a_present_null_quality_column(exploration_study, monkeypatch, replayed):
    study, _ = exploration_study
    sequence = 2
    if replayed:
        code, payload, err = run_json(
            "explore", "--study", study, "--analysis", "quality", "--request-id", "synthetic-advance-1",
            "--read-sequence", sequence,
        )
        assert code == 0 and err == "" and not payload["replayed"], payload
        sequence = 4
    before = write_journal.entries(study)
    monkeypatch.setattr(cli, "_advance_view", lambda folder: structural_view(folder, [QUALITY, DISTRIBUTION]))
    real_child = cli._advance_child
    attempts = []

    def incomplete_receipt(arguments):
        attempts.append(arguments)
        code, payload = real_child(arguments)
        if code == 0 and payload["exploration"]["analysis"] == "quality":
            assert payload["replayed"] == replayed
            assert payload["exploration"].pop("column") is None
        return code, payload

    monkeypatch.setattr(cli, "_advance_child", incomplete_receipt)
    code, reply, _ = advance(study, sequence=sequence)
    assert code == 4 and reply["error"]["code"] == "INFRASTRUCTURE_FAILURE", reply
    assert reply["ran"] == [] and reply["not_run"] == [DISTRIBUTION]
    assert reply["refused"] == {"command": "explore", "started": True}
    assert len(attempts) == 1 and "--analysis=quality" in attempts[0]
    after = write_journal.entries(study)
    assert after[:len(before)] == before and len(after) == 4
    write = after[-1]["written"]
    assert write[1] == {"kind": "exploration_without_target", "id": write[0]["id"]}


TRAIN_COMMANDS = [
    {"command": "explore", "arguments": [f"--analysis={analysis}", *([f"--column={column}"] if column else [])]}
    for analysis, column in STEP_NINE
]
TRAIN_PROGRESS = [f"Synthetic exploration activity {index}." for index in range(len(STEP_NINE))]


def train_view(study, commands=TRAIN_COMMANDS, *, step="train_eda", with_pause=False, finish=True):
    sequence = write_journal.write_sequence(study)
    if finish and sequence == 2 + 2 * len(TRAIN_COMMANDS):
        return plan_view(study, [], next_after=sequence)
    work = {"commands": commands, "text": "\n".join(TRAIN_PROGRESS)}
    return {
        "write_sequence": sequence,
        "pause": {"kind": "action", "then": work} if with_pause else None,
        "steps": {"current": {"step": step, "work": work}},
    }


def test_training_advance_resumes_only_the_verified_suffix_with_a_new_request(target_analysis_study, monkeypatch):
    study, _ = target_analysis_study
    preparation = _record_synthetic_choice(study, "preprocessing", "default")
    initial = write_journal.write_sequence(study)

    def active_plan(folder):
        if write_journal.write_sequence(folder) == initial + 2 * len(STEP_NINE):
            return plan_view(folder, [], next_after=initial + 2 * len(STEP_NINE))
        view = train_view(folder, finish=False)
        view["training_preparation"] = preparation
        return view

    monkeypatch.setattr(cli, "_advance_view", active_plan)
    real_child = cli._advance_child
    attempted = []

    def interrupt(arguments):
        attempted.append(arguments)
        if len(attempted) == 8:
            return 3, {"ok": False, "error": REFUSAL}
        return real_child(arguments)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(cli, "_advance_child", interrupt)
        code, first, _ = advance(study, sequence=initial)
    assert code != 0 and first["not_run"] == TRAIN_COMMANDS[8:]
    assert [entry["line"] for entry in first["ran"]] == TRAIN_PROGRESS[:7]
    assert first["write_sequence"] == initial + 14
    initial_work = write_journal.entries(study)

    retried = []

    def observe(arguments):
        retried.append(arguments)
        return real_child(arguments)

    monkeypatch.setattr(cli, "_advance_child", observe)
    code, resumed, err = run_json(
        "journey", "advance", "--study", study, "--read-sequence", first["write_sequence"],
        "--request-id", "synthetic-different-parent",
    )
    assert code == 0 and err == "", resumed
    assert [entry["line"] for entry in resumed["ran"]] == TRAIN_PROGRESS[7:]
    assert resumed["not_run"] == [] and resumed["details_line"] is None and resumed["pause"]["id"] == "synthetic-next"
    assert len(retried) == 5
    assert next(arg for arg in attempted[-1] if arg.startswith("--request-id=")) == next(
        arg for arg in retried[0] if arg.startswith("--request-id=")
    )
    journal = write_journal.entries(study)
    assert journal[:len(initial_work)] == initial_work
    assert len(journal) == resumed["write_sequence"] == initial + 24
    assert sum(item["kind"] == "target_look" for entry in journal for item in entry.get("written", [])) == 7


@pytest.mark.parametrize(("raced_slot", "later_write"), [(0, False), (1, False), (0, True)])
def test_training_advance_reports_an_unexpected_replay_as_a_stale_read(
    target_analysis_study, monkeypatch, raced_slot, later_write,
):
    study, _ = target_analysis_study
    preparation = _record_synthetic_choice(study, "preprocessing", "default")
    initial = write_journal.write_sequence(study)
    views = []

    def read_plan(folder):
        view = train_view(folder, finish=False)
        views.append(view["write_sequence"])
        return {**view, "training_preparation": preparation}

    real_child = cli._advance_child
    real_names = layout.record_names
    calls = []
    listings = 0

    def append_after_listing(folder, directory):
        nonlocal listings
        names = real_names(folder, directory)
        if directory == write_journal.JOURNAL_DIR:
            listings += 1
            if listings == 2:
                with lock.writer_lock(study), write_journal.writing(study, study_write.COMPARE) as writer:
                    writer.begin()
                    writer.wrote("comparison", "synthetic-second-intervening-comparison")
        return names

    def interleave(arguments):
        slot = len(calls)
        calls.append(arguments)
        if slot == raced_slot:
            code, concurrent = real_child(arguments)
            assert code == 0 and not concurrent["replayed"], concurrent
        code, reply = real_child(arguments)
        if slot == raced_slot:
            assert code == 0 and reply["replayed"], reply
            if later_write:
                monkeypatch.setattr(layout, "record_names", append_after_listing)
        return code, reply

    monkeypatch.setattr(cli, "_advance_view", read_plan)
    monkeypatch.setattr(cli, "_advance_child", interleave)
    code, reply, _ = advance(study, sequence=initial)

    before_race = initial + 2 * raced_slot
    after_race = before_race + 2
    assert code == 6 and reply["error"]["code"] == "STUDY_CHANGED", reply
    assert [item["line"] for item in reply["ran"]] == TRAIN_PROGRESS[:raced_slot]
    assert reply["not_run"] == TRAIN_COMMANDS[raced_slot + 1:]
    assert reply["refused"] == {"command": "explore", "started": True}
    details = reply["error"]["details"]
    assert details["read_sequence"] == before_race
    assert details["write_sequence"] == after_race
    assert reply["write_sequence"] == views[-1] >= after_race
    assert len(calls) == raced_slot + 1
    journal = write_journal.entries(study)
    assert details["writes_since"] == journal[before_race:after_race]
    assert len(journal) == after_race + (2 if later_write else 0)
    assert sum(item["kind"] == "target_look" for entry in journal for item in entry.get("written", [])) == raced_slot + 1


def test_training_advance_reports_initial_staleness_from_its_captured_journal(target_analysis_study, monkeypatch):
    study, _ = target_analysis_study
    read_sequence = write_journal.write_sequence(study)
    preparation = _record_synthetic_choice(study, "preprocessing", "default")
    captured = write_journal.entries(study)
    real_since = write_journal.since

    def append_after_snapshot(folder, sequence, **options):
        snapshot = real_since(folder, sequence, **options)
        with lock.writer_lock(study), write_journal.writing(study, study_write.COMPARE) as writer:
            writer.begin()
            writer.wrote("comparison", "synthetic-later-preflight-comparison")
        return snapshot

    def no_child(_arguments):
        pytest.fail("The stale plan must not start a child")

    monkeypatch.setattr(cli, "_advance_view", lambda folder: {**train_view(folder, finish=False), "training_preparation": preparation})
    monkeypatch.setattr(cli, "_advance_child", no_child)
    monkeypatch.setattr(write_journal, "since", append_after_snapshot)
    code, reply, _ = advance(study, sequence=read_sequence)

    assert code == 6 and reply["error"]["code"] == "STUDY_CHANGED"
    assert reply["error"]["details"] == {
        "read_sequence": read_sequence, "write_sequence": len(captured), "writes_since": captured[read_sequence:],
    }
    journal = write_journal.entries(study)
    assert journal[:len(captured)] == captured
    assert len(journal) == len(captured) + 2


@pytest.mark.parametrize("damage", ["pin", "analysis", "gap", "marker", "extra", "body"])
def test_training_advance_refuses_ineligible_or_damaged_prefix(target_analysis_study, monkeypatch, damage):
    study, _ = target_analysis_study
    preparation = _record_synthetic_choice(study, "preprocessing", "default")
    identity = canonical.digest([preparation["revision"], preparation["decision_id"]])
    index = 2 if damage == "gap" else 1
    request = f"journey-train-eda-{identity}-{index}"
    analysis = "special_values" if damage in ("analysis", "gap") else "target_summary"
    code, reply, err = explore_cli(study, analysis, sequence=4, request_id=request)
    assert code == 0 and err == "", reply
    journal = write_journal.entries(study)
    from hypotrail.core.explorations import record_path

    path = study / record_path(reply["exploration"]["exploration_id"])
    read_bytes = Path.read_bytes
    if damage == "body":
        path.write_bytes(path.read_bytes() + b"\n")

    def guarded_read(candidate):
        assert damage == "body" or candidate != path, "An ineligible Development receipt reached a full body read"
        return read_bytes(candidate)

    def captured(folder, sequence, **options):
        current, entries = since(folder, sequence, **options)
        if damage in ("marker", "extra") and entries[-1]["request_id"] == request:
            exploration, mark = entries[-1]["written"]
            written = [exploration, {**mark, "kind": "exploration_without_target"}] if damage == "marker" else [
                exploration, mark, {"kind": "attempt", "id": "synthetic-unrelated-attempt"},
            ]
            return current, [*entries[:-1], {**entries[-1], "written": written}]
        return current, entries

    def never_run(_arguments):
        pytest.fail("A malformed known training receipt must stop the plan")

    with monkeypatch.context() as guard:
        if damage == "pin":
            guard.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", "0" * 64)
        since = write_journal.since
        guard.setattr(write_journal, "since", captured)
        guard.setattr(Path, "read_bytes", guarded_read)
        guard.setattr(cli, "_advance_view", lambda folder: {**train_view(folder, finish=False), "training_preparation": preparation})
        guard.setattr(cli, "_advance_child", never_run)
        code, refusal, _ = advance(study, sequence=6)
    assert code == 3 and refusal["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert write_journal.entries(study) == journal


def test_advance_runs_the_ordered_development_explorations_and_replays_without_data(target_analysis_study, monkeypatch):
    study, export = target_analysis_study
    monkeypatch.setattr(cli, "_advance_view", train_view)
    real_child = cli._advance_child
    receipts = []

    def observe_child(arguments):
        code, payload = real_child(arguments)
        assert code == 0, payload
        receipts.append((payload["exploration"], payload["replayed"]))
        return code, payload

    monkeypatch.setattr(cli, "_advance_child", observe_child)
    code, reply, err = advance(study)
    assert code == 0 and err == "", reply
    assert reply["ran"] == [{"command": "explore", "line": line} for line in TRAIN_PROGRESS]
    assert reply["not_run"] == [] and reply["details_line"] is None
    assert reply["pause"]["id"] == "synthetic-next" and reply["write_sequence"] == 26
    before = write_journal.entries(study)
    assert len(receipts) == 12 and len(before) == 26
    for index, ((analysis, column), (receipt, replayed)) in enumerate(zip(STEP_NINE, receipts), 1):
        reads_target = index <= 7
        assert not replayed and "values" not in receipt
        assert (receipt["analysis"], receipt["column"], receipt["reads_target"]) == (analysis, column, reads_target)
        begin, end = before[2 * index:2 * index + 2]
        assert begin["command"] == end["command"] == "explore"
        assert (begin["phase"], end["phase"], end["outcome"]) == ("begin", "end", "completed")
        assert begin["request_id"] == end["request_id"] == f"synthetic-advance-{index}"
        identifier = receipt["exploration_id"]
        assert end["written"] == [
            {"kind": "exploration", "id": identifier},
            {"kind": "target_look" if reads_target else "exploration_without_target", "id": identifier},
        ]
    _, view, _ = run_json("journey", "--study", study, "--part", "path")
    assert view["ledger"]["target_looks"] == 7

    export.unlink()
    original = [receipt for receipt, _ in receipts]
    receipts.clear()
    monkeypatch.setattr(cli, "_advance_view", lambda folder: train_view(folder, finish=False))
    code, replay, err = advance(study, sequence=26)
    assert code == 0 and err == "" and replay["write_sequence"] == 26, replay
    assert replay["ran"] == reply["ran"] and replay["not_run"] == []
    assert receipts == [(receipt, True) for receipt in original]
    assert write_journal.entries(study) == before


@pytest.mark.parametrize(("step", "commands", "with_pause", "refusal"), (
    ("split", TRAIN_COMMANDS, False, "COMMAND_NOT_ALLOWED"),
    ("train_eda", TRAIN_COMMANDS, True, "COMMAND_NOT_ALLOWED"),
    ("train_eda", TRAIN_COMMANDS[:-1], False, "COMMAND_NOT_ALLOWED"),
    ("train_eda", [TRAIN_COMMANDS[1], TRAIN_COMMANDS[0], *TRAIN_COMMANDS[2:]], False, "COMMAND_NOT_ALLOWED"),
    ("train_eda", [{"command": "explore", "arguments": ["--analysis=target_summary", "--partition=public_check"]},
                   *TRAIN_COMMANDS[1:]], False, "PUBLIC_CHECK_REFUSED"),
))
def test_advance_refuses_unapproved_development_exploration_plans(study, monkeypatch, step, commands, with_pause, refusal):
    monkeypatch.setattr(cli, "_advance_view", lambda folder: train_view(folder, commands, step=step, with_pause=with_pause))
    assert_refused_without_a_write(study, monkeypatch, refusal)


def test_advance_rejects_a_wrong_late_column_after_verified_progress(target_analysis_study, monkeypatch):
    study, _ = target_analysis_study
    wrong = {"command": "explore", "arguments": ["--analysis=distribution", "--column=horsepower"]}
    plan = [*TRAIN_COMMANDS[:-1], wrong]
    monkeypatch.setattr(cli, "_advance_view", lambda folder: train_view(folder, plan))
    code, refusal, _ = advance(study)

    assert code == 2 and refusal["error"]["code"] == "COMMAND_NOT_ALLOWED", refusal
    assert refusal["ran"] == [{"command": "explore", "line": line} for line in TRAIN_PROGRESS[:-1]]
    assert refusal["not_run"] == [wrong] and refusal["refused"] == {"command": "explore", "started": False}
    assert refusal["write_sequence"] == write_journal.write_sequence(study) == 24


@pytest.mark.parametrize("replayed", [False, True], ids=["fresh", "replayed"])
def test_advance_rejects_a_target_analysis_with_the_wrong_journal_marker(target_analysis_study, monkeypatch, replayed):
    study, _ = target_analysis_study
    monkeypatch.setattr(cli, "_advance_view", train_view)
    sequence = 2
    if replayed:
        code, payload, err = explore_cli(study, "target_summary", sequence=sequence, request_id="synthetic-advance-1")
        assert code == 0 and err == "" and not payload["replayed"], payload
        sequence = 4
    before = write_journal.entries(study)
    actual_since, actual_entries = write_journal.since, write_journal.entries

    def wrong_marker(entries):
        end = entries[-1]
        if end.get("request_id") != "synthetic-advance-1":
            return entries
        exploration, target = end["written"]
        assert target["kind"] == "target_look"
        return [*entries[:-1], {**end, "written": [exploration, {**target, "kind": "exploration_without_target"}]}]

    def wrong_since(folder, since):
        current, entries = actual_since(folder, since)
        return current, wrong_marker(entries)

    with monkeypatch.context() as changed:
        if replayed:
            changed.setattr(write_journal, "entries", lambda folder: wrong_marker(actual_entries(folder)))
        else:
            changed.setattr(write_journal, "since", wrong_since)
        code, refusal, _ = advance(study, sequence=sequence)
    assert code == 4 and refusal["error"]["code"] == "INFRASTRUCTURE_FAILURE", refusal
    assert refusal["ran"] == [] and refusal["not_run"] == TRAIN_COMMANDS[1:]
    assert refusal["refused"] == {"command": "explore", "started": True}
    after = write_journal.entries(study)
    assert len(after) == 4 and after[:len(before)] == before
