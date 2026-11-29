import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity" / "run_hosted_journey.py"
READ = b'{"ok":true,"pause":{"id":"discover_data"}}\n'


@pytest.fixture
def runner(tmp_path, monkeypatch):
    if not SCRIPT.is_file():
        pytest.fail("The isolated hosted journey runner does not exist")
    spec = importlib.util.spec_from_file_location("run_hosted_journey", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "TRUSTED", ROOT)
    monkeypatch.setattr(module, "CANDIDATE", tmp_path / "candidate")
    monkeypatch.setenv("PARITY_LEARNING_READ_TOKEN", "synthetic-private-token")
    return module


def candidate(runner, journey, *, init_result=0):
    source = runner.CANDIDATE / "src" / "hypotrail"
    source.mkdir(parents=True)
    (source / "__init__.py").touch()
    (source / "cli.py").write_text(f'''
import hashlib
import json
import os
from pathlib import Path
import sys

def main():
    assert "PARITY_LEARNING_READ_TOKEN" not in os.environ
    args = sys.argv[1:]
    study = Path(args[args.index("--study") + 1])
    if args[0] == "init":
        assert args[args.index("--workload") + 1] == "auto_mpg"
        assert "--json" in args
        examples = Path(args[args.index("--examples-dir") + 1])
        assignment = Path(args[args.index("--memberships-file") + 1]).read_bytes()
        pin = json.loads((examples / "auto_mpg" / "workload.json").read_bytes())["memberships"]
        assert pin == {{"sha256": hashlib.sha256(assignment).hexdigest(), "dev": 2, "public_check": 1, "folds": 2}}
        assert assignment.splitlines() == [
            b"row_id,partition,fold", b"synthetic-dev-a,dev,1", b"synthetic-dev-b,dev,2",
            b"synthetic-private-key,public_check,",
        ]
        study.mkdir()
        print("synthetic init stdout")
        print("synthetic init stderr", file=sys.stderr)
        return {init_result}
    assert args == ["journey", "--study", str(study), "--part=pause", "--step=current", "--lang=en", "--json"]
    assert study.is_dir()
    print("synthetic journey stderr", file=sys.stderr)
    {journey}
''', encoding="utf-8")


def test_runs_candidate_cli_offline_with_synthetic_study_and_only_forwards_the_read(runner, capfdbinary):
    candidate(runner, f"sys.stdout.buffer.write({READ!r}); return 0")
    assert runner.main() == 0
    assert capfdbinary.readouterr() == (READ, b"")


@pytest.mark.parametrize("journey", [
    'sys.stdout.write(\'{"synthetic private marker":\'); return 0',
    'sys.stdout.write("synthetic private marker" * 1000); return 0',
    'sys.stdout.write(json.dumps({"ok": True, "synthetic private marker": "a" * 6000})); return 0',
    f'sys.stdout.buffer.write({READ!r}); return 1',
    'sys.stdout.write(json.dumps({"ok": False})); return 0',
])
def test_refuses_partial_oversized_or_failed_evidence_without_leaking_it(runner, capfdbinary, journey):
    candidate(runner, journey)
    assert runner.main() == 1
    assert capfdbinary.readouterr() == (b"", b"JOURNEY_CANDIDATE_REFUSED\n")


def test_failed_init_never_forwards_output(runner, capfdbinary):
    candidate(runner, f"sys.stdout.buffer.write({READ!r}); return 0", init_result=1)
    assert runner.main() == 1
    assert capfdbinary.readouterr() == (b"", b"JOURNEY_CANDIDATE_REFUSED\n")
