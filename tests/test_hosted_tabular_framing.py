"""Verify the hosted framing worker without credentials or historical data."""

import hashlib
import json
from pathlib import Path
import runpy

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


def test_absent_input_does_not_launch_the_candidate(worker, source, tmp_path, monkeypatch, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0

    def forbid(*args, **kwargs):
        pytest.fail("Missing input must refuse before a process launch")

    monkeypatch.setattr("subprocess.run", forbid)
    args = (source, tmp_path / "missing", tmp_path / "assignment", tmp_path / "export", "0" * 64)
    assert worker(["replay", *args, oracle]) == 1
    assert capsys.readouterr() == ("", "T19_FRAMING_REFUSED\n")


def test_missing_candidate_package_refuses_before_staging(worker, tmp_path, monkeypatch, capsys):
    oracle = tmp_path / "oracle"
    assert worker(["stage", REFERENCE, oracle]) == 0

    def forbid(*args, **kwargs):
        pytest.fail("Missing candidate sources must not reach the verified Study context")

    monkeypatch.setitem(worker.__globals__, "verified_study", forbid)
    inputs = [tmp_path / name for name in ("workload", "assignment", "export")]
    assert worker(["replay", tmp_path, *inputs, "0" * 64, oracle]) == 1
    assert capsys.readouterr() == ("", "T19_FRAMING_REFUSED\n")


def test_probe_mismatch_prints_only_a_fixed_verdict(worker, source, tmp_path, monkeypatch, capsys):
    from contextlib import contextmanager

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
        assert kwargs == {"nested_cli": True}
        yield command, object(), tmp_path / "study", {}, None

    monkeypatch.setitem(worker.__globals__, "verified_study", staged)
    args = (source, tmp_path / "workload", tmp_path / "assignment", tmp_path / "export", "0" * 64)
    assert worker(["probe", *args, oracle]) == 1
    assert commands == ["journey"]
    assert capsys.readouterr() == ("", "T19_FRAMING_MISMATCH\n")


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
