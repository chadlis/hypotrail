"""Synthetic fixtures for T15b's protected EBM verdict."""

from pathlib import Path
import runpy
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "parity"
replay_ebm = runpy.run_path(str(SCRIPTS / "verify_tabular_ebm.py"))["replay_ebm"]


def fixture(mae=3.4):
    run = {
        "ok": True, "replayed": False, "observation_set_id": "synthetic-observations",
        "attempt": {
            "item_counts": {"produced": 6, "failed": 0, "missing": 0},
            "effective_config": {
                "partition": "dev", "bounds": {"fit_partition": "dev", "validation": "out_of_fold"},
                "configuration": {"id": "ebm", "declared": {"kind": "ebm"}},
                "effective_parameters": {"tuning": {
                    "parameter": "interactions", "values": [0, 3], "inner_folds": 3, "seed": 20261020,
                    "metric": "mae", "per_fold": [{"fold": 1, "value": 0}, {"fold": 2, "value": 3}],
                }},
            },
        },
    }
    metrics = [
        {"id": name, "value": value, "unit": "mpg", "status": "scored", "denominator": 6}
        for name, value in (("mae", mae), ("rmse", 5), ("mean_residual", 0))
    ]
    scored = {"ok": True, "assessment": {
        "observation_set_id": run["observation_set_id"], "counts": {"scored": 6}, "metrics": metrics,
    }}
    status = {"ok": True, "write_sequence": 6, "exposures": {"recorded_in_this_study": 0}}
    return run, scored, status


class TestProtectedEbm(unittest.TestCase):
    def run_recorded(self, records, **kwargs):
        calls = []

        def command(*args):
            calls.append(args)
            return records[len(calls) - 1]

        args = {"rows": 6, "folds": 2, "unit": "mpg", **kwargs}
        return replay_ebm(command, "synthetic-study", **args), calls

    def test_inclusive_historical_band_and_exact_commands(self):
        for mae in (3.25, 3.4, 3.55):
            with self.subTest(mae=mae):
                result, calls = self.run_recorded(fixture(mae))
                self.assertEqual(result, "T15B_EBM_PASS")
                self.assertEqual(calls, [
                    ("run", "ml", "--study", "synthetic-study", "--config", "ebm", "--partition", "dev",
                     "--request-id", "parity-ebm", "--read-sequence", "2"),
                    ("assess", "--study", "synthetic-study", "--observations", "synthetic-observations",
                     "--scorer", "regression_mae_v1", "--references", "tabular_dev", "--read-sequence", "4"),
                    ("status", "--study", "synthetic-study"),
                ])

    def test_refuses_drift_nonfinite_and_nonnumeric_values(self):
        for mae in (3.249999999, 3.550000001, float("nan"), float("inf"), True, "3.4"):
            with self.subTest(mae=mae), self.assertRaisesRegex(ValueError, "Protected EBM replay refused"):
                self.run_recorded(fixture(mae))

    def test_refuses_mismatched_attempt_scope_or_assessment(self):
        run, scored, status = fixture()
        run["attempt"]["effective_config"]["bounds"]["validation"] = "in_sample"
        with self.assertRaises(ValueError):
            self.run_recorded((run, scored, status))
        run, scored, status = fixture()
        scored["assessment"]["observation_set_id"] = "some-other-attempt"
        with self.assertRaises(ValueError):
            self.run_recorded((run, scored, status))
        run, scored, status = fixture()
        scored["assessment"]["metrics"][0]["unit"] = "unexpected"
        with self.assertRaises(ValueError):
            self.run_recorded((run, scored, status))

    def test_refuses_replay_incomplete_folds_and_exposure(self):
        run, scored, status = fixture()
        run["replayed"] = True
        with self.assertRaises(ValueError):
            self.run_recorded((run, scored, status))
        run, scored, status = fixture()
        run["attempt"]["effective_config"]["effective_parameters"]["tuning"]["per_fold"][1]["fold"] = 1
        with self.assertRaises(ValueError):
            self.run_recorded((run, scored, status))
        run, scored, status = fixture()
        status["exposures"]["recorded_in_this_study"] = 1
        with self.assertRaises(ValueError):
            self.run_recorded((run, scored, status))
