from pathlib import Path
import runpy
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "parity"
PROOF = runpy.run_path(str(SCRIPTS / "run_hosted_tabular_downstream.py"))["replay_flags"].__globals__


class DiagnosticsReplayTest(unittest.TestCase):
    def command(self, *args):
        if args[0] == "run":
            name = args[args.index("--config") + 1]
            return {
                "ok": True, "replayed": False, "observation_set_id": f"observations-{name}",
                "attempt": {"item_counts": {"produced": 100, "failed": 0, "missing": 0},
                            "effective_config": {"partition": "dev", "configuration": {"id": name}}},
            }
        observation = args[args.index("--observations") + 1]
        return {"ok": True, "assessment": {
            "assessment_id": f"assessment-{observation}", "observation_set_id": observation,
            "counts": {"scored": 100},
            "metrics": [{"id": name, "status": "scored", "unit": "mpg", "denominator": 100, "value": 1.0}
                        for name in ("mae", "rmse", "mean_residual")],
        }}

    def test_replays_and_sends_only_the_two_assessment_ids_to_the_reader(self):
        READER, replay_flags = PROOF["READER"], PROOF["replay_flags"]

        calls = []
        def reader(*args):
            calls.append(args)
            return {"matched": True}

        assert replay_flags(self.command, reader, "synthetic-study", rows=100, folds=5, unit="mpg") == "T15C_FLAGS_PASS"
        assert calls == [(READER, "synthetic-study", "assessment-observations-linear", "assessment-observations-mean_baseline", "mpg")]

    def test_rejects_nonfixed_reader_output_or_invalid_cardinality(self):
        replay_flags = PROOF["replay_flags"]

        for payload in ({"matched": False}, {"matched": 1}, {"matched": True, "other": "unexpected"}):
            with self.assertRaises(ValueError):
                replay_flags(self.command, lambda *_: payload, "synthetic-study", rows=100, folds=5, unit="mpg")
        with self.assertRaises(ValueError):
            replay_flags(self.command, lambda *_: {"matched": True}, "synthetic-study", rows=100, folds=1, unit="mpg")
