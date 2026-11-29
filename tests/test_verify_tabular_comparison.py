"""Exercise T16's bounded protected verdict with synthetic records only."""

import copy
import hashlib
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "parity"
PROOF = runpy.run_path(str(SCRIPTS / "verify_tabular_comparison.py"))
replay_comparisons = PROOF["replay_comparisons"]


NAMES = {
    "mean_baseline": "fit.baseline", "linear": "fit.linear",
    "ridge_nested_cv": "fit.variant", "ebm": "fit.variant:2",
}
METRICS = ("mae", "rmse")


def fixture():
    bootstrap = {"method": "paired percentile bootstrap over validation rows", "seed": 20261017, "replicates": 2000, "level": 0.95}
    models, intervals, deltas = {}, {}, {}
    for index, slot in enumerate(NAMES.values()):
        point = float(7 - index)
        models[slot] = {"mae": point, "rmse": point + 1, "mean_residual": 0.0}
        intervals[slot] = {name: {"low": models[slot][name] - 0.4, "high": models[slot][name] + 0.5} for name in METRICS}
        if index:
            deltas[slot] = {name: {"point": -float(index), "low": -index - 0.4, "high": -index + 0.4} for name in METRICS}
    selection = {"available": True, "metric": "mae", "folds": 2, "configurations": [],
                 "one_se": {"pick": "fit.linear", "best": "fit.variant:2", "bound": 4.01, "se_of_best": 0.11}}
    for index, slot in enumerate(tuple(NAMES.values())[1:]):
        difference = {"against": "fit.linear", "mean": -index, "sd": 0.2, "se": 0.1,
                      "low": -index - 0.1, "high": -index + 0.1, "within_fold_noise": False} if index else None
        selection["configurations"].append({"slot": slot, "per_fold": [4.3 - index, 4.4 - index], "difference": difference})
    oracle = {"models": models, "intervals": intervals, "deltas": deltas, "bootstrap": bootstrap, "model_selection": selection}
    responses = []
    for name in NAMES:
        responses.extend((
            {"ok": True, "replayed": False, "observation_set_id": f"observations-{name}", "attempt": {
                "item_counts": {"produced": 6, "failed": 0, "missing": 0}, "effective_config": {
                    "partition": "dev", "bounds": {"fit_partition": "dev", "validation": "out_of_fold"}, "configuration": {"id": name},
                },
            }},
            {"ok": True, "assessment": {
                "assessment_id": f"assessment-{name}", "observation_set_id": f"observations-{name}", "counts": {"scored": 6},
            }},
        ))
    baseline = "fit.baseline"
    for name, slot in list(NAMES.items())[1:]:
        reductions = {}
        for metric in METRICS:
            delta = deltas[slot][metric]
            ref = models[baseline][metric]
            reductions[metric] = {"point": -delta["point"] / ref, "low": -delta["high"] / ref, "high": -delta["low"] / ref}
        responses.append({"ok": True, "comparison": {
            "comparison_id": f"comparison-{name}",
            "roles": {"control_assessment_id": "assessment-mean_baseline", "candidate_assessment_id": f"assessment-{name}"},
            "coverage": {"paired": 6, "expected": 6, "control_scored": 6, "candidate_scored": 6},
            "tabular": {**bootstrap, "models": {
                "control": {"configuration": "mean_baseline", **models[baseline], "intervals": intervals[baseline]},
                "candidate": {"configuration": name, **models[slot], "intervals": intervals[slot]},
            }, "differences": deltas[slot], "relative_reductions": reductions},
        }})
    responses.append({"ok": True, "write_sequence": 24, "exposures": {"recorded_in_this_study": 0}})
    actual_selection = {"one_se": {"pick": "linear", "best": "ebm", "bound": 4.01, "se_of_best": 0.11},
                        "configurations": {}, "differences": {}}
    for (name, _), entry in zip(list(NAMES.items())[1:], selection["configurations"], strict=True):
        actual_selection["configurations"][name] = [{"fold": index, "n_rows": 3, "mae": value}
                                                     for index, value in enumerate(entry["per_fold"], 1)]
        if entry["difference"]:
            actual_selection["differences"][name] = {**entry["difference"], "against": "linear"}
    # The fake native candidate and legacy oracle must not share mutable structures.
    return copy.deepcopy(oracle), responses, actual_selection


class TestComparisons(unittest.TestCase):
    def run_script(self, oracle, responses, selection):
        calls = []

        def command(*args):
            calls.append(args)
            return responses[len(calls) - 1]

        def reader(study, comparisons):
            self.assertEqual(study, "synthetic-study")
            self.assertEqual(comparisons, ("comparison-linear", "comparison-ridge_nested_cv", "comparison-ebm"))
            return selection

        return replay_comparisons(command, reader, "synthetic-study", rows=6, folds=2, unit="mpg", oracle=oracle), calls

    def test_bounded_verdict_and_three_native_roles(self):
        result, calls = self.run_script(*fixture())
        self.assertEqual(result, "T16_COMPARISONS_PASS")
        comparisons = [call for call in calls if call[0] == "compare"]
        self.assertEqual(len(comparisons), 3)
        for call, name, sequence in zip(comparisons, tuple(NAMES)[1:], ("18", "20", "22"), strict=True):
            self.assertEqual(call, ("compare", "--study", "synthetic-study", "--control", "assessment-mean_baseline",
                                    "--candidate", f"assessment-{name}", "--read-sequence", sequence))

    def test_rejects_shifted_bootstrap_bound_and_wrong_baseline(self):
        oracle, responses, selection = fixture()
        responses[9]["comparison"]["tabular"]["differences"]["rmse"]["high"] += 0.02
        with self.assertRaises(ValueError):
            self.run_script(oracle, responses, selection)
        oracle, responses, selection = fixture()
        responses[8]["comparison"]["roles"]["control_assessment_id"] = "assessment-ebm"
        with self.assertRaises(ValueError):
            self.run_script(oracle, responses, selection)

    def test_respects_the_historical_signed_display_precision(self):
        oracle, responses, selection = fixture()
        responses[8]["comparison"]["tabular"]["models"]["candidate"]["mean_residual"] = -0.00001
        with self.assertRaises(ValueError):
            self.run_script(oracle, responses, selection)

    def test_rejects_fold_or_selection_drift(self):
        oracle, responses, selection = fixture()
        selection["differences"]["ridge_nested_cv"]["low"] -= 0.02
        with self.assertRaises(ValueError):
            self.run_script(oracle, responses, selection)
        oracle, responses, selection = fixture()
        selection["one_se"]["pick"] = "ebm"
        with self.assertRaises(ValueError):
            self.run_script(oracle, responses, selection)


class TestHistoricalAggregate(unittest.TestCase):
    def encoded(self, value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()

    def sha(self, value):
        return hashlib.sha256(self.encoded(value)).hexdigest()

    def registry(self, *, conflicting_anchor=False):
        DATASET_SHA256 = PROOF["DATASET_SHA256"]
        TWIN_LINEAR_REDUCTION = PROOF["TWIN_LINEAR_REDUCTION"]
        TWIN_POINTS = PROOF["TWIN_POINTS"]
        oracle, _, _ = fixture()
        for slot, point in TWIN_POINTS.items():
            oracle["models"][slot]["mae"] = point
        if conflicting_anchor:
            oracle["models"]["fit.variant"]["mae"] += 0.1
        baseline = oracle["models"]["fit.baseline"]["mae"]
        oracle["deltas"]["fit.linear"]["mae"] = {"point": -baseline * TWIN_LINEAR_REDUCTION["point"],
                                                     "low": -baseline * TWIN_LINEAR_REDUCTION["high"],
                                                     "high": -baseline * TWIN_LINEAR_REDUCTION["low"]}
        oracle["model_selection"]["folds"] = 5
        for configuration in oracle["model_selection"]["configurations"]:
            configuration["per_fold"].extend([4.2, 4.1, 3.9])
        oracle["model_selection"]["advice"] = "Synthetic metadata outside the oracle"
        oracle["model_selection"]["configurations"][0]["words"] = "Synthetic candidate notes"
        oracle["models"]["fit.linear"]["description"] = "Synthetic text outside the model points"
        results = {slot: f"synthetic-{slot}" for slot in NAMES.values()}
        oracle.update(reference="fit.baseline", candidate="fit.linear", evaluation="out_of_fold", n=318,
                      unit="mpg", predictions=results)
        params = {"models": list(NAMES.values()), "evaluation": "out_of_fold", "candidate": "fit.linear",
                  "reference": "fit.baseline", "metrics": list(METRICS)}
        inputs = {"dataset_sha256": DATASET_SHA256, "results": {"split": "synthetic-split", **results}}
        modules = {"synthetic-module": "synthetic-fingerprint"}
        code = {"modules": modules, "fingerprint": self.sha(modules)}
        identity = {"activity": "evaluate.regression", "params": params, "inputs": inputs, "code_fingerprint": code["fingerprint"]}
        digest = self.sha({"values": oracle, "blobs": {}})
        identifier = self.sha({**identity, "output_sha256": digest})
        state = {"dataset": {"sha256": DATASET_SHA256}, "current": {"evaluate.regression": identifier, **inputs["results"]}}
        entry = {"schema": "hypotrail.result/1", "result_id": identifier, "partition": "development", "n_rows": 318,
                 "blobs": {}, "params": params, "inputs": inputs, "activity": identity["activity"], "input_key": self.sha(identity),
                 "code": code, "output": {"sha256": digest, "values": oracle}}
        return state, entry

    def load(self, state, entry):
        historical_oracle = PROOF["historical_oracle"]
        legacy_result_id = PROOF["legacy_result_id"]
        raw_state = self.encoded(state)
        blob = hashlib.sha1(f"blob {len(raw_state)}\0".encode() + raw_state).hexdigest()
        with patch.dict(historical_oracle.__globals__, STATE_BLOB=blob):
            self.assertEqual(legacy_result_id(raw_state), state["current"]["evaluate.regression"])
            oracle = historical_oracle(raw_state, self.encoded(entry))
            with self.assertRaises(ValueError):
                legacy_result_id(raw_state + b" ")
        return oracle

    def test_authenticates_only_the_prefinal_aggregate_projection(self):
        state, entry = self.registry()
        result = self.load(state, entry)
        self.assertEqual(set(result), {"models", "intervals", "deltas", "bootstrap", "model_selection"})
        self.assertEqual(result["model_selection"]["one_se"]["pick"], "fit.linear")
        self.assertNotIn("advice", result["model_selection"])
        self.assertNotIn("words", result["model_selection"]["configurations"][0])
        self.assertNotIn("description", result["models"]["fit.linear"])

    def test_refuses_tampering_wrong_partition_and_reference_anchor_drift(self):
        state, entry = self.registry()
        entry["output"]["values"]["intervals"]["fit.linear"]["mae"]["low"] -= 0.01
        with self.assertRaises(ValueError):
            self.load(state, entry)
        state, entry = self.registry()
        entry["partition"] = "public_check"
        with self.assertRaises(ValueError):
            self.load(state, entry)
        with self.assertRaises(ValueError):
            self.load(*self.registry(conflicting_anchor=True))

    def test_trusted_fetch_uses_only_the_two_pinned_prefinal_requests(self):
        fetcher = runpy.run_path(str(SCRIPTS / "fetch_comparison_oracle.py"))["retrieve"]
        state, entry = self.registry()
        state_bytes = self.encoded(state)
        state_digest = hashlib.sha1(f"blob {len(state_bytes)}\0".encode() + state_bytes).hexdigest()
        identifier = state["current"]["evaluate.regression"]
        prefix = "notes/vision/parity-v1/replay/snaps/14-model_choice-pause/.hypotrail"
        revision = "9d1d2944bae8daeb5c224e24ffe1146731f9ee0c"
        requests = []

        def fetch(path, commit, token, limit):
            requests.append(path)
            self.assertEqual(commit, revision)
            self.assertEqual(token, "synthetic-token")
            self.assertGreater(limit, len(state_bytes))
            return {
                f"{prefix}/state.json": state_bytes,
                f"{prefix}/registry/{identifier}.json": self.encoded(entry),
            }[path]

        loader = fetcher.__globals__["legacy_result_id"]
        with patch.dict(loader.__globals__, STATE_BLOB=state_digest):
            result = fetcher("synthetic-token", fetch=fetch)
        self.assertEqual(requests, [f"{prefix}/state.json", f"{prefix}/registry/{identifier}.json"])
        self.assertEqual(set(result), {"models", "intervals", "deltas", "bootstrap", "model_selection"})
        requests.clear()
        with self.assertRaises(ValueError):
            fetcher("synthetic-token", fetch=fetch)
        self.assertEqual(requests, [f"{prefix}/state.json"])
        requests.clear()
        with self.assertRaises(ValueError):
            fetcher("", fetch=fetch)
        self.assertEqual(requests, [])
