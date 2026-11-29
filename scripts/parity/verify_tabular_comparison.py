"""Check the three exact T16 comparisons against pinned development aggregates."""

import hashlib
import json
import math
import re


VERDICT = "T16_COMPARISONS_PASS"
BASELINE = "mean_baseline"
MODEL_SLOTS = {BASELINE: "fit.baseline", "linear": "fit.linear", "ridge_nested_cv": "fit.variant", "ebm": "fit.variant:2"}
SLOT_MODELS = {slot: model for model, slot in MODEL_SLOTS.items()}
METRICS = ("mae", "rmse")
BOOTSTRAP = {"method": "paired percentile bootstrap over validation rows", "seed": 20261017, "replicates": 2000, "level": 0.95}
STATE_BLOB = "0f6a6b48a700e71f379c114efddf9384688b6129"
DATASET_SHA256 = "48b830e11feee5572525f8f1691ddb9d38d3d7b7063edcd8fca672c2a5e17d8d"
# Public English twin, 14-model_choice-pause.digest.criterion_configurations.
TWIN_POINTS = {"fit.baseline": 7.164709319770103, "fit.linear": 3.6936009038448265,
               "fit.variant": 3.6812285177615403, "fit.variant:2": 3.3981500614774}
# Public English twin, 14-model_choice-pause.digest.criterion.
TWIN_LINEAR_REDUCTION = {"point": 0.48447302758636623, "low": 0.4134216375566274, "high": 0.5534609406420422}


SELECTION_READER = """
import json
from pathlib import Path
import resource
import sys

source, limit, study, *identifiers = sys.argv[1:]
limit = int(limit)
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
sys.path.insert(0, source)
from hypotrail.ml.tabular.comparison import selection

print(json.dumps(selection(Path(study), identifiers)))
"""


def _require(condition):
    if not condition:
        raise ValueError("Protected comparison replay refused")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _id(value):
    return isinstance(value, str) and bool(value)


def _decimal(actual, expected, *, percent=False):
    _require(_number(actual) and _number(expected))
    if percent:
        _require(f"{100 * actual:.1f}" == f"{100 * expected:.1f}")
    else:
        _require(f"{actual:.2f}" == f"{expected:.2f}")


def _keys(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _canonical_digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _state(raw_state):
    expected = hashlib.sha1(f"blob {len(raw_state)}\0".encode() + raw_state).hexdigest()
    _require(expected == STATE_BLOB)
    value = json.loads(raw_state, object_pairs_hook=_keys)
    _require(value["dataset"]["sha256"] == DATASET_SHA256)
    return value


def legacy_result_id(raw_state):
    """Find the one promoted, pinned pre-final evaluation to fetch in the trusted loader."""
    identifier = _state(raw_state)["current"]["evaluate.regression"]
    _require(isinstance(identifier, str) and re.fullmatch("[0-9a-f]{64}", identifier))
    return identifier


def _reductions(delta, baseline):
    _require(_number(baseline) and baseline > 0)
    _require(all(_number(delta[key]) for key in ("point", "low", "high")))
    return {"point": -delta["point"] / baseline, "low": -delta["high"] / baseline, "high": -delta["low"] / baseline}


def _numbers(record, keys):
    result = {key: record[key] for key in keys}
    _require(all(_number(value) for value in result.values()))
    return result


def _selection_aggregate(selection):
    entries = []
    for entry in selection["configurations"]:
        slot, per_fold, difference = (entry[key] for key in ("slot", "per_fold", "difference"))
        _require(slot in SLOT_MODELS and slot != "fit.baseline")
        _require(isinstance(per_fold, list) and len(per_fold) == selection["folds"] and all(map(_number, per_fold)))
        if slot == "fit.linear":
            _require(difference is None)
        else:
            _require(difference["against"] == "fit.linear" and type(difference["within_fold_noise"]) is bool)
            difference = {
                **_numbers(difference, ("mean", "sd", "se", "low", "high")),
                "against": difference["against"],
                "within_fold_noise": difference["within_fold_noise"],
            }
        entries.append({"slot": slot, "per_fold": per_fold, "difference": difference})
    _require(len(entries) == 3 and {entry["slot"] for entry in entries} == set(SLOT_MODELS) - {"fit.baseline"})
    one_se = selection["one_se"]
    return {
        **{key: selection[key] for key in ("available", "metric", "folds")},
        "configurations": entries,
        "one_se": {
            **_numbers(one_se, ("bound", "se_of_best")),
            "pick": one_se["pick"],
            "best": one_se["best"],
        },
    }


def historical_oracle(raw_state, raw_entry):
    """Verify an old aggregate result, then select just the fields the offline gate needs."""
    identifier = legacy_result_id(raw_state)
    current = _state(raw_state)["current"]
    entry = json.loads(raw_entry, object_pairs_hook=_keys)
    _require(entry["schema"] == "hypotrail.result/1" and entry["activity"] == "evaluate.regression")
    _require(entry["result_id"] == identifier and entry["partition"] == "development" and entry["n_rows"] == 318)
    _require(entry["blobs"] == {})
    params, inputs, code, output = (entry[key] for key in ("params", "inputs", "code", "output"))
    identity = {"activity": entry["activity"], "params": params, "inputs": inputs, "code_fingerprint": code["fingerprint"]}
    _require(_canonical_digest(code["modules"]) == code["fingerprint"] and _canonical_digest(identity) == entry["input_key"])
    out_hash = _canonical_digest({"values": output["values"], "blobs": {}})
    _require(output["sha256"] == out_hash and _canonical_digest({**identity, "output_sha256": out_hash}) == identifier)
    _require(inputs["dataset_sha256"] == DATASET_SHA256 and params["evaluation"] == "out_of_fold")
    _require(params["reference"] == "fit.baseline" and params["candidate"] == "fit.linear")
    slots = tuple(MODEL_SLOTS.values())
    _require(params["models"] == list(slots) and tuple(params["metrics"]) == METRICS)
    expected_results = {slot: current[slot] for slot in slots}
    _require(inputs["results"] == {"split": current["split"], **expected_results})
    values = output["values"]
    _require(values["reference"] == "fit.baseline" and values["candidate"] == "fit.linear")
    _require(values["evaluation"] == "out_of_fold" and values["n"] == 318 and values["unit"] == "mpg")
    _require(values["predictions"] == expected_results and values["bootstrap"] == BOOTSTRAP)
    _require(set(values["models"]) == set(slots) and set(values["intervals"]) == set(slots))
    _require(set(values["deltas"]) == set(slots[1:]))
    # The archive predates the translated twin. Match their public aggregate anchors before using it.
    for slot, point in TWIN_POINTS.items():
        actual = values["models"][slot]["mae"]
        _require(_number(actual) and math.isclose(actual, point, abs_tol=1e-12, rel_tol=0))
    reductions = _reductions(values["deltas"]["fit.linear"]["mae"], values["models"]["fit.baseline"]["mae"])
    for key, point in TWIN_LINEAR_REDUCTION.items():
        _require(math.isclose(reductions[key], point, abs_tol=1e-12, rel_tol=0))
    selection = values["model_selection"]
    _require(selection["available"] is True and selection["metric"] == "mae" and selection["folds"] == 5)
    _require(selection["one_se"]["pick"] == "fit.linear" and selection["one_se"]["best"] == "fit.variant:2")
    _decimal(selection["one_se"]["bound"], 4.01)
    return {
        "models": {slot: _numbers(values["models"][slot], (*METRICS, "mean_residual")) for slot in slots},
        "intervals": {
            slot: {metric: _numbers(values["intervals"][slot][metric], ("low", "high")) for metric in METRICS}
            for slot in slots
        },
        "deltas": {
            slot: {metric: _numbers(values["deltas"][slot][metric], ("point", "low", "high")) for metric in METRICS}
            for slot in slots[1:]
        },
        "bootstrap": BOOTSTRAP,
        "model_selection": _selection_aggregate(selection),
    }


def assessed_configurations(command, study, *, rows):
    """Produce the four genuine development Assessments on a fresh Study."""
    results, observations = {}, set()
    for index, name in enumerate(MODEL_SLOTS):
        sequence = 2 + 4 * index
        run = command("run", "ml", "--study", study, "--config", name, "--partition", "dev",
                      "--request-id", f"parity-comparison-{name}", "--read-sequence", str(sequence))
        attempt = run["attempt"]
        effective = attempt["effective_config"]
        observation = run["observation_set_id"]
        _require(run["ok"] is True and run["replayed"] is False and _id(observation) and observation not in observations)
        _require(effective["configuration"]["id"] == name and effective["partition"] == "dev")
        _require(effective["bounds"] == {"fit_partition": "dev", "validation": "out_of_fold"})
        _require(attempt["item_counts"] == {"produced": rows, "failed": 0, "missing": 0})
        observations.add(observation)
        result = command("assess", "--study", study, "--observations", observation, "--scorer", "regression_mae_v1",
                         "--references", "tabular_dev", "--read-sequence", str(sequence + 2))
        assessment = result["assessment"]
        identifier = assessment["assessment_id"]
        _require(result["ok"] is True and assessment["observation_set_id"] == observation)
        _require(assessment["counts"]["scored"] == rows and _id(identifier) and identifier not in results.values())
        results[name] = identifier
    return results


def _intervals(report, candidate, oracle):
    _require({key: report[key] for key in BOOTSTRAP} == oracle["bootstrap"] == BOOTSTRAP)
    baseline_slot, candidate_slot = MODEL_SLOTS[BASELINE], MODEL_SLOTS[candidate]
    for role, name, slot in (("control", BASELINE, baseline_slot), ("candidate", candidate, candidate_slot)):
        model = report["models"][role]
        _require(model["configuration"] == name)
        for metric in (*METRICS, "mean_residual"):
            _decimal(model[metric], oracle["models"][slot][metric])
        for metric in METRICS:
            for end in ("low", "high"):
                _decimal(model["intervals"][metric][end], oracle["intervals"][slot][metric][end])
    for metric in METRICS:
        delta = oracle["deltas"][candidate_slot][metric]
        relative = _reductions(delta, oracle["models"][baseline_slot][metric])
        for key in ("point", "low", "high"):
            _decimal(report["differences"][metric][key], delta[key])
            _decimal(report["relative_reductions"][metric][key], relative[key], percent=True)


def _selection(result, *, rows, folds, oracle):
    expected = oracle["model_selection"]
    _require(expected["available"] is True and expected["metric"] == "mae" and expected["folds"] == folds)
    one, expected_one = result["one_se"], expected["one_se"]
    _require(one["pick"] == SLOT_MODELS[expected_one["pick"]] and one["best"] == SLOT_MODELS[expected_one["best"]])
    _decimal(one["bound"], expected_one["bound"])
    _decimal(one["se_of_best"], expected_one["se_of_best"])
    names = tuple(MODEL_SLOTS)[1:]
    _require(set(result["configurations"]) == set(names) and set(result["differences"]) == set(names[1:]))
    entries = {entry["slot"]: entry for entry in expected["configurations"]}
    _require(len(expected["configurations"]) == len(names) and set(entries) == {MODEL_SLOTS[name] for name in names})
    for name in names:
        entry = entries[MODEL_SLOTS[name]]
        per_fold = result["configurations"][name]
        _require(len(per_fold) == folds == len(entry["per_fold"]) and sum(fold["n_rows"] for fold in per_fold) == rows)
        _require(len({fold["fold"] for fold in per_fold}) == folds)
        for fold, value in zip(per_fold, entry["per_fold"], strict=True):
            _decimal(fold["mae"], value)
        if name != "linear":
            difference, wanted = result["differences"][name], entry["difference"]
            _require(difference["against"] == "linear" and wanted["against"] == "fit.linear")
            _require(difference["within_fold_noise"] is wanted["within_fold_noise"])
            for key in ("mean", "sd", "se", "low", "high"):
                _decimal(difference[key], wanted[key])


def replay_comparisons(command, read_selection, study, *, rows, folds, unit, oracle):
    """Run three native Comparisons and verify the historical development figures."""
    _require(type(rows) is int and type(folds) is int and rows >= folds >= 2 and unit == "mpg")
    assessments = assessed_configurations(command, study, rows=rows)
    identifiers = []
    baseline = assessments[BASELINE]
    for index, name in enumerate(tuple(MODEL_SLOTS)[1:]):
        result = command("compare", "--study", study, "--control", baseline, "--candidate", assessments[name],
                         "--read-sequence", str(18 + 2 * index))
        comparison = result["comparison"]
        identifier = comparison["comparison_id"]
        _require(result["ok"] is True and _id(identifier) and identifier not in identifiers)
        _require(comparison["roles"] == {"control_assessment_id": baseline, "candidate_assessment_id": assessments[name]})
        _require(comparison["coverage"] == {"paired": rows, "expected": rows, "control_scored": rows, "candidate_scored": rows})
        _intervals(comparison["tabular"], name, oracle)
        identifiers.append(identifier)
    _selection(read_selection(study, tuple(identifiers)), rows=rows, folds=folds, oracle=oracle)
    status = command("status", "--study", study)
    _require(status["ok"] is True and status["write_sequence"] == 24 and status["exposures"]["recorded_in_this_study"] == 0)
    return VERDICT
