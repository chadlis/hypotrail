"""The hosted verifier checks development identity before a candidate sees the export."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_tabular_run import development_study

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "parity"
ASSIGNMENT = b"row_id,partition,fold\nL1,dev,1\nL2,public_check,\nL3,dev,2\n"
DEVELOPMENT = b"row_id,fold,target,feature\nL1,1,12,3\nL3,2,16,4\n"


def verify(monkeypatch, rows, *, pin=None):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from verify_tabular_development import verify_development

    return verify_development(
        ASSIGNMENT, rows,
        assignment_sha256=hashlib.sha256(ASSIGNMENT).hexdigest(),
        export_sha256=pin or hashlib.sha256(rows).hexdigest(),
        columns=("target", "feature"),
    )


def test_trusted_runner_verifies_only_aggregate_development_facts(monkeypatch):
    assert verify(monkeypatch, DEVELOPMENT) == {"development_rows": 2, "folds": 2}


@pytest.mark.parametrize("rows", [
    DEVELOPMENT + b"L2,2,SYNTHETIC_FINAL_SENTINEL,0\n",
    DEVELOPMENT.replace(b"L3,2", b"L2,2"),
    DEVELOPMENT.replace(b"L3,2", b"L3,1"),
    DEVELOPMENT + b"L3,2,16,4\n",
    DEVELOPMENT.rsplit(b"L3,2", 1)[0],
])
def test_export_rejects_non_development_ids_and_any_membership_change(monkeypatch, rows):
    with pytest.raises(ValueError, match="^Development export verification failed$"):
        verify(monkeypatch, rows)


def test_export_pin_blocks_rekeyed_or_changed_values(monkeypatch):
    pin = hashlib.sha256(DEVELOPMENT).hexdigest()
    with pytest.raises(ValueError, match="^Development export verification failed$"):
        verify(monkeypatch, DEVELOPMENT.replace(b"L3,2,16", b"L3,2,100"), pin=pin)


def test_trusted_replay_proves_two_real_assessments_and_prints_only_metrics(development_study, monkeypatch):
    from _study_helpers import run_json

    monkeypatch.syspath_prepend(str(SCRIPTS))
    from verify_tabular_development import replay_development

    study, _ = development_study

    def command(*args):
        status, data, _ = run_json(*args)
        if status != 0:
            raise RuntimeError("Candidate command refused")
        return data

    report = replay_development(command, study, rows=6, unit="mpg")
    assert set(report) == {"development_rows", "mean_baseline", "linear"}
    assert report["development_rows"] == 6
    assert report["mean_baseline"] == pytest.approx({"mae": 6, "rmse": (116 / 3) ** 0.5, "mean_residual": 0})
    assert report["linear"] == pytest.approx({"mae": 0, "rmse": 0, "mean_residual": 0}, abs=1e-12)


def test_hosted_worker_rejects_a_wrong_reference_value(development_study, monkeypatch):
    from _study_helpers import run_json

    monkeypatch.syspath_prepend(str(SCRIPTS))
    from verify_tabular_development import match_reference, replay_development

    study, _ = development_study

    def command(*args):
        status, data, _ = run_json(*args)
        if status != 0:
            raise RuntimeError("Candidate command refused")
        return data

    report = replay_development(command, study, rows=6, unit="mpg")
    assert match_reference(report, {"mean_baseline": "6.00", "linear": "0.00"}) == {"development_rows": 6, "mean_baseline": "6.00", "linear": "0.00"}
    with pytest.raises(ValueError, match="^Development export verification failed$"):
        match_reference(report, {"mean_baseline": "6.00", "linear": "0.01"})


def hosted_worker(tmp_path, export, *, source=None, linear="0.00"):
    return subprocess.run(
        [sys.executable, "-I", SCRIPTS / "run_hosted_tabular.py",
         source or SCRIPTS.parents[1] / "src", tmp_path / "examples/auto_mpg/workload.json",
         tmp_path / "assignment.csv", export, hashlib.sha256(export.read_bytes()).hexdigest(),
         "6.00", linear],
        capture_output=True, text=True, timeout=60, check=False,
    )


def test_offline_worker_emits_only_the_reference_aggregates(tmp_path, development_study):
    _, export = development_study
    result = hosted_worker(tmp_path, export)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"development_rows": 6, "mean_baseline": "6.00", "linear": "0.00"}
    assert result.stderr == ""


def test_offline_worker_refuses_wrong_result_without_details(tmp_path, development_study):
    _, export = development_study
    result = hosted_worker(tmp_path, export, linear="0.01")
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "TABULAR_DEVELOPMENT_REFUSED\n")


def test_offline_worker_checks_membership_before_candidate_import(tmp_path, development_study):
    _, export = development_study
    export.write_bytes(export.read_bytes().replace(b"dev-6,", b"synthetic-final,"))
    candidate = tmp_path / "candidate"
    package = candidate / "hypotrail"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    marker = tmp_path / "candidate-started"
    (package / "cli.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    result = hosted_worker(tmp_path, export, source=candidate)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "TABULAR_DEVELOPMENT_REFUSED\n")
    assert not marker.exists()
