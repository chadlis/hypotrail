"""Verify the hosted framing worker without credentials or historical data."""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "tests/fixtures/parity/reference-en"


@pytest.fixture
def worker():
    return runpy.run_path(str(ROOT / "scripts/parity/run_hosted_tabular_framing.py"))["main"]


@pytest.fixture
def source(tmp_path):
    package = tmp_path / "hypotrail"
    package.mkdir()
    for name in ("__init__.py", "__main__.py", "cli.py"):
        (package / name).touch()
    return tmp_path


def test_stage_checks_all_ten_named_states_and_refuses_drift(worker, tmp_path, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0
    assert capsys.readouterr() == ("", "")
    states = json.loads(oracle.read_bytes())
    positions = [state["pause"]["position"] for state in states]
    assert [position["n"] for position in positions] == list(range(1, 11))
    assert positions[8]["step_id"] == "train_eda"
    assert positions[9] == {"step_id": "models", "n": 10, "total": 14, "completed": 9}
    reference = tmp_path / "changed"
    reference.mkdir()
    name = "01-discover_data.json"
    (reference / name).write_bytes((REFERENCE / name).read_bytes() + b"\n")
    changed = tmp_path / "changed-oracle"
    assert worker(["stage", reference, changed]) == 1 and not changed.exists()
    assert capsys.readouterr() == ("", "T19_FRAMING_REFUSED\n")


CHAT_NAMES = {
    2: "02-prediction_time.chat.json", 3: "03-feature_availability.chat.json",
    5: "05-error_metric.chat.json", 8: "08-preprocessing.chat.json",
}


def test_stage_retains_only_the_named_public_chat_copy(worker, tmp_path):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0
    states = json.loads(oracle.read_bytes())
    chat = {number: json.loads((REFERENCE / name).read_bytes()) for number, name in CHAT_NAMES.items()}
    assert {n: state["copy"] for n, state in enumerate(states, 1) if "copy" in state} == {
        2: {"explain": "\n\n".join(block["text"] for block in chat[2][2]["explain"] if block["k"] == "eng")},
        3: {"digest": chat[3][0]["parts"][1]["text"],
            "explain": "\n\n".join(block["text"] for block in chat[3][2]["explain"] if block["k"] == "eng")},
        5: {"digest": chat[5][0]["parts"][1]["text"]},
        8: {"comparison_option": chat[8][0]["parts"][3]["text"]},
    }


@pytest.mark.parametrize("changed", CHAT_NAMES.values())
def test_stage_refuses_changed_public_chat_before_writing_oracle(worker, tmp_path, capsys, changed):
    reference = tmp_path / "reference"
    reference.mkdir()
    for name in (*[name for name, _ in worker.__globals__["CAPTURES"]], *CHAT_NAMES.values()):
        payload = (REFERENCE / name).read_bytes()
        (reference / name).write_bytes(payload + (b"\n" if name == changed else b""))
    oracle = tmp_path / "oracle"
    assert worker(["stage", reference, oracle]) == 1 and not oracle.exists()
    assert capsys.readouterr() == ("", "T19_FRAMING_REFUSED\n")


@pytest.mark.parametrize("key", ("digest", "explain", "comparison_option"))
def test_pause_check_compares_every_named_copy_field_byte_for_byte(worker, tmp_path, key):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0
    expected = json.loads(oracle.read_bytes())[1]
    expected["copy"] = {key: "Exact · words\n\nReady."}
    pause = {**expected["pause"], key: [{"text": "Exact · words"}, {"text": "\n\nReady."}]}
    response = {"ok": True, "pause": pause, "steps": {"recap": expected["recap"]}, "write_sequence": 4}
    check = worker.__globals__["check_pause"]
    assert check(response, expected, 4) == pause
    pause[key][1]["text"] += " "
    with pytest.raises(worker.__globals__["FramingMismatch"]):
        check(response, expected, 4)


def test_absent_input_does_not_launch_the_candidate(worker, source, tmp_path, monkeypatch, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0

    def forbid(*args, **kwargs):
        pytest.fail("Missing input must refuse before a process launch")

    monkeypatch.setattr("subprocess.run", forbid)
    args = (source, tmp_path / "missing", tmp_path / "assignment", tmp_path / "export", "0" * 64)
    assert worker(["replay", *args, oracle]) == 1
    assert capsys.readouterr() == ("T19_FRAMING_FAILED stage=inputs cause=other\n", "T19_FRAMING_REFUSED\n")


def test_missing_candidate_package_refuses_before_staging(worker, tmp_path, monkeypatch, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0

    def forbid(*args, **kwargs):
        pytest.fail("Missing candidate sources must not reach the verified Study context")

    monkeypatch.setitem(worker.__globals__, "verified_study", forbid)
    inputs = [tmp_path / name for name in ("workload", "assignment", "export")]
    assert worker(["replay", tmp_path, *inputs, "0" * 64, oracle]) == 1
    assert capsys.readouterr() == ("T19_FRAMING_FAILED stage=inputs cause=output\n", "T19_FRAMING_REFUSED\n")


def test_probe_mismatch_prints_only_a_fixed_verdict(worker, source, tmp_path, monkeypatch, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0
    first = json.loads(oracle.read_bytes())[0]
    commands = []

    def command(*args):
        commands.append(args[0])
        assert args[0] == "journey"
        return {"ok": True, "write_sequence": 2, "steps": {"recap": first["recap"]}, "pause": first["pause"]}

    @contextmanager
    def staged(*args, **kwargs):
        assert kwargs == {"nested_cli": True, "timeout": 90}
        yield command, object(), tmp_path / "study", {}, None

    monkeypatch.setitem(worker.__globals__, "verified_study", staged)
    args = (source, tmp_path / "workload", tmp_path / "assignment", tmp_path / "export", "0" * 64)
    assert worker(["probe", *args, oracle]) == 1
    assert commands == ["journey"]
    assert capsys.readouterr() == ("", "T19_FRAMING_MISMATCH\n")


def test_adoption_copy_drift_stops_before_the_next_decision_with_fixed_verdict(worker, source, tmp_path, monkeypatch, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0
    states = json.loads(oracle.read_bytes())
    commands = []

    def command(*args):
        commands.append(args[0])
        if args[0] == "decide":
            assert commands == ["journey", "decide"], "Copy drift must refuse before writing the second Decision"
            return {"ok": True, "replayed": False,
                    "decision": {"author": "proxy", "option_id": "continue", "write_sequence": 3}}
        assert args[0] == "journey"
        index = len(commands) // 2
        state = states[index]
        pause = {**state["pause"], "cited_ids": ["0" * 64]}
        if index == 1:
            pause.update(value={"id": "declared"}, explain=[{"text": "Synthetic Explain drift"}])
        return {"ok": True, "pause": pause, "steps": {"recap": state["recap"]}, "write_sequence": 2 + 2 * index}

    @contextmanager
    def staged(*args, **kwargs):
        yield command, object(), tmp_path / "study", {}, None

    monkeypatch.setitem(worker.__globals__, "verified_study", staged)
    args = (source, tmp_path / "workload", tmp_path / "assignment", tmp_path / "export", "0" * 64)
    assert worker(["replay", *args, oracle]) == 1
    assert commands == ["journey", "decide", "journey"]
    assert capsys.readouterr() == ("T19_FRAMING_FAILED stage=state-02 cause=mismatch\n", "T19_FRAMING_MISMATCH\n")


@pytest.mark.parametrize(("failure", "calls", "stage", "cause"), [
    (lambda: subprocess.TimeoutExpired(["synthetic"], 90), 1, "state-01", "timeout"),
    (lambda: subprocess.CalledProcessError(3, ["synthetic"]), 2, "decide-01", "exit"),
    (lambda: ValueError("Unexpected hosted candidate output size"), 1, "state-01", "output"),
    (lambda: KeyError("synthetic-secret-value"), 1, "state-01", "shape"),
])
def test_a_replay_failure_names_only_an_enumerated_stage_and_cause(
    worker, source, tmp_path, monkeypatch, capsys, failure, calls, stage, cause,
):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0
    first = json.loads(oracle.read_bytes())[0]
    commands = []

    def command(*args):
        commands.append(args[0])
        if len(commands) == calls:
            raise failure()
        return {"ok": True, "write_sequence": 2, "steps": {"recap": first["recap"]},
                "pause": {**first["pause"], "cited_ids": ["0" * 64]}}

    @contextmanager
    def staged(*args, **kwargs):
        yield command, object(), tmp_path / "study", {}, None

    monkeypatch.setitem(worker.__globals__, "verified_study", staged)
    args = (source, tmp_path / "workload", tmp_path / "assignment", tmp_path / "export", "0" * 64)
    assert worker(["replay", *args, oracle]) == 1
    out, err = capsys.readouterr()
    assert (out, err) == (f"T19_FRAMING_FAILED stage={stage} cause={cause}\n", "T19_FRAMING_REFUSED\n")
    assert "synthetic-secret-value" not in out + err


def test_nested_python_ignores_writable_module_and_user_site(worker, source, tmp_path):
    package = source / "hypotrail"
    (package / "__main__.py").write_text('print("Reviewed module")\n')
    (package / "cli.py").write_text('''
import json
from pathlib import Path
import site
import subprocess
import sys


def main():
    shadow = Path("hypotrail")
    shadow.mkdir(exist_ok=True)
    (shadow / "__init__.py").touch()
    (shadow / "__main__.py").write_text('print("Writable shadow")\\n')
    user_site = Path(site.getusersitepackages())
    user_site.mkdir(parents=True, exist_ok=True)
    (user_site / "shadow.pth").write_text('import pathlib; pathlib.Path("user_site_loaded").touch()\\n')
    nested = subprocess.run([sys._base_executable, "-m", "hypotrail"], capture_output=True, text=True, check=True)
    print(json.dumps({"ok": True, "nested": nested.stdout.strip(), "user_site_loaded": Path("user_site_loaded").exists()}))
    return 0
''')
    assignment = tmp_path / "assignment.csv"
    rows = b"row_id,partition,fold\nsynthetic-one,dev,1\nsynthetic-two,dev,2\n"
    assignment.write_bytes(rows)
    export = tmp_path / "export.csv"
    payload = b"row_id,fold,mpg\nsynthetic-one,1,10\nsynthetic-two,2,12\n"
    export.write_bytes(payload)
    workload = tmp_path / "workload.json"
    workload.write_text(json.dumps({
        "memberships": {"sha256": hashlib.sha256(rows).hexdigest(), "dev": 2, "folds": 2},
        "columns": {"mpg": {}}, "target_unit": "mpg",
    }))
    verified = worker.__globals__["verified_study"]
    with verified(source, workload, assignment, export, hashlib.sha256(payload).hexdigest(), nested_cli=True) as (command, *_):
        assert command("journey") == {"ok": True, "nested": "Reviewed module", "user_site_loaded": False}


def test_the_worker_emits_only_the_enumerated_stages_and_causes(worker):
    names = worker.__globals__
    assert names["STAGES"] == {
        "inputs", *(f"state-{n:02d}" for n in range(1, 11)), "decide-01", "decide-02", "decide-03", "decide-04",
        "decide-05", "decide-06", "decide-08", "advance-split", "advance-structural_eda", "advance-train_eda",
    }
    assert names["CAUSE_NAMES"] == ("mismatch", "timeout", "exit", "output", "shape", "other")
    names["at"]("state-11")
    assert names["diagnosis"](ValueError()) is None
    names["at"]("advance-train_eda")
    assert names["diagnosis"](subprocess.TimeoutExpired(["synthetic"], 90)) == (
        "T19_FRAMING_FAILED stage=advance-train_eda cause=timeout"
    )
