"""Compare the pinned MAEs before returning only reference-precision values."""

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/parity/verify_tabular_development.py"
SPEC = importlib.util.spec_from_file_location("verify_tabular_development", SCRIPT)
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


def test_replay_rejects_a_drift_that_still_rounds_to_reference_precision():
    pinned = {"mean_baseline": "7.164709319770103", "linear": "3.6936009038448265"}
    summary = {"development_rows": 318, "mean_baseline": {"mae": 7.164709319770103}, "linear": {"mae": 3.6937}}
    with pytest.raises(ValueError, match="^Development export verification failed$"):
        verifier.match_reference(summary, pinned)


def test_replay_accepts_small_solver_variation_and_reports_only_displayed_mae():
    pinned = {"mean_baseline": "7.164709319770103", "linear": "3.6936009038448265"}
    summary = {"development_rows": 318, "mean_baseline": {"mae": 7.164709319770104}, "linear": {"mae": 3.6936009038458265}}
    assert verifier.match_reference(summary, pinned) == {
        "development_rows": 318, "mean_baseline": "7.16", "linear": "3.69",
    }
