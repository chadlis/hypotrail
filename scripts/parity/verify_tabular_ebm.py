"""Validate the exact candidate's T15b development check inside the offline worker."""

import math


VERDICT = "T15B_EBM_PASS"


def _require(condition):
    if not condition:
        raise ValueError("Protected EBM replay refused")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _require_ebm_attempt(result, *, rows, folds):
    _require(result["ok"] is True and result["replayed"] is False)
    observation_id = result["observation_set_id"]
    _require(isinstance(observation_id, str) and observation_id)
    attempt = result["attempt"]
    _require(attempt["item_counts"] == {"produced": rows, "failed": 0, "missing": 0})
    config = attempt["effective_config"]
    _require(config["partition"] == "dev" and config["bounds"] == {"fit_partition": "dev", "validation": "out_of_fold"})
    _require(config["configuration"]["id"] == "ebm" and config["configuration"]["declared"]["kind"] == "ebm")
    tuning = config["effective_parameters"]["tuning"]
    _require((tuning["parameter"], tuning["values"], tuning["inner_folds"], tuning["seed"], tuning["metric"])
             == ("interactions", [0, 3], 3, 20261020, "mae"))
    per_fold = tuning["per_fold"]
    _require(len(per_fold) == folds and all(type(item["fold"]) is int and item["fold"] > 0 for item in per_fold))
    _require(len({item["fold"] for item in per_fold}) == folds)
    _require(all(type(item["value"]) is int and item["value"] in (0, 3) for item in per_fold))
    return observation_id


def _require_historical_assessment(result, observation_id, *, rows, unit):
    assessment = result["assessment"]
    _require(result["ok"] is True and assessment["observation_set_id"] == observation_id)
    _require(assessment["counts"]["scored"] == rows)
    names = {"mae", "rmse", "mean_residual"}
    metrics = assessment["metrics"]
    _require(len(metrics) == len(names) and {metric["id"] for metric in metrics} == names)
    values = {}
    for metric in metrics:
        _require(metric["unit"] == unit and metric["status"] == "scored" and metric["denominator"] == rows)
        _require(_number(metric["value"]))
        values[metric["id"]] = metric["value"]
    # The binding historical MAE is 3.40 mpg ±0.15. Compare before rounding.
    _require(3.25 <= values["mae"] <= 3.55)


def replay_ebm(command, study, *, rows, folds, unit):
    """Run and assess native EBM on dev, then return a fixed verdict."""
    _require(type(rows) is int and type(folds) is int and rows >= folds >= 2 and unit == "mpg")
    run = command(
        "run", "ml", "--study", study, "--config", "ebm", "--partition", "dev",
        "--request-id", "parity-ebm", "--read-sequence", "2",
    )
    observation_id = _require_ebm_attempt(run, rows=rows, folds=folds)
    assessed = command(
        "assess", "--study", study, "--observations", observation_id, "--scorer", "regression_mae_v1",
        "--references", "tabular_dev", "--read-sequence", "4",
    )
    _require_historical_assessment(assessed, observation_id, rows=rows, unit=unit)
    status = command("status", "--study", study)
    _require(status["ok"] is True and status["write_sequence"] == 6 and status["exposures"]["recorded_in_this_study"] == 0)
    return VERDICT
