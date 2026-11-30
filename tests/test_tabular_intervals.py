import math

import pytest


def rows(*values):
    return {f"synthetic-{index}": value for index, value in enumerate(values, start=1)}


def test_paired_bootstrap_reproduces_the_pinned_algorithm_on_synthetic_rows():
    from hypotrail.ml.tabular.intervals import paired_bootstrap

    targets = rows(2, 4, 6, 8, 10)
    predictions = {
        "baseline": rows(2, 2, 2, 10, 4),
        "linear": rows(1, 4, 5, 10, 8),
        "ridge": rows(4, 3, 6, 6, 11),
    }
    report = paired_bootstrap(targets, predictions, 41, 20261017, level=0.90, reference="baseline", pairs=[("ridge", "linear")])

    # Pin 4ef4925, framework/mlkit/study/regression.py, on exactly the synthetic rows above.
    assert report["method"] == "paired percentile bootstrap over validation rows"
    assert (report["replicates"], report["seed"], report["level"], report["reference"]) == (41, 20261017, 0.90, "baseline")
    assert report["models"]["linear"] == pytest.approx({
        "n": 5, "mae": 1.2, "rmse": math.sqrt(2), "mean_residual": 0.4,
        "median_abs_residual": 1, "max_abs_residual": 2,
    })
    expected = {
        "baseline": {"mae": (1.2, 4.0), "rmse": (1.5491933384829668, 4.381780460041329)},
        "linear": {"mae": (0.8, 1.6), "rmse": (1.0, 1.7888543819998317)},
        "ridge": {"mae": (0.6, 1.6), "rmse": (0.8944271909999159, 1.7888543819998317)},
    }
    for name, metrics in expected.items():
        for metric, (low, high) in metrics.items():
            assert report["intervals"][name][metric] == pytest.approx({"low": low, "high": high})
    assert report["deltas"]["linear"]["mae"] == pytest.approx({"point": -1.6, "low": -2.8, "high": -0.4})
    assert report["deltas"]["linear"]["rmse"] == pytest.approx({
        "point": -2.0498880527646595, "low": -2.8753085555323485, "high": -0.45374822347263466,
    })
    assert report["deltas"]["ridge"]["mae"] == pytest.approx({"point": -1.6, "low": -3.4, "high": 0.4})
    assert report["deltas"]["ridge"]["rmse"] == pytest.approx({
        "point": -2.0498880527646595, "low": -3.198564503421405, "high": 0.12412671458518432,
    })
    comparison = report["comparisons"]["ridge"]
    assert comparison["reference"] == "linear"
    assert comparison["mae"] == pytest.approx({"point": 0, "low": -0.8, "high": 0.8})
    assert comparison["rmse"] == pytest.approx({"point": 0, "low": -0.48323969741913264, "high": 0.577874938057819})
    assert report["relative_reductions"]["linear"]["mae"] == pytest.approx({
        "point": 1.6 / 2.8, "low": 0.4 / 2.8, "high": 1,
    })
    assert report["relative_reductions"]["linear"]["rmse"] == pytest.approx({
        "point": 2.0498880527646595 / math.sqrt(12),
        "low": 0.45374822347263466 / math.sqrt(12),
        "high": 2.8753085555323485 / math.sqrt(12),
    })


def test_identical_models_have_zero_paired_deltas_even_when_their_errors_vary():
    from hypotrail.ml.tabular.intervals import paired_bootstrap

    targets = rows(0, 2, 6, 11)
    prediction = rows(0, 1, 1, 0)
    report = paired_bootstrap(targets, {"reference": prediction, "same": dict(prediction)}, 25, seed=42)

    assert report["intervals"]["same"]["mae"]["low"] < report["intervals"]["same"]["mae"]["high"]
    assert report["deltas"]["same"] == {metric: {"point": 0, "low": 0, "high": 0} for metric in ("mae", "rmse")}


def test_zero_reference_error_has_no_relative_reduction_and_preserves_signed_residual():
    from hypotrail.ml.tabular.intervals import paired_bootstrap

    targets = rows(0, 2, 6)
    report = paired_bootstrap(targets, {"reference": dict(targets), "candidate": rows(2, 4, 8)}, 10, seed=42)

    assert report["models"]["candidate"]["mean_residual"] == -2
    assert report["deltas"]["candidate"]["mae"] == {"point": 2, "low": 2, "high": 2}
    assert report["relative_reductions"]["candidate"] == {
        metric: {"point": None, "low": None, "high": None} for metric in ("mae", "rmse")
    }


@pytest.mark.parametrize("predictions", [
    {},
    {"linear": rows(0, 1)},
    {"linear": dict(reversed(list(rows(0, 1, 2).items())))},
    {"linear": rows(0, 1, math.inf)},
    {"linear": rows(0, [1], 2)},
])
def test_bootstrap_refuses_unmatched_or_invalid_predictions(predictions):
    from hypotrail.ml.tabular.intervals import paired_bootstrap

    with pytest.raises(ValueError):
        paired_bootstrap(rows(1, 2, 3), predictions, 10, seed=42)


@pytest.mark.parametrize("options", [
    {"replicates": 0}, {"replicates": True}, {"seed": -1}, {"level": 1}, {"level": math.nan},
    {"reference": "absent"}, {"pairs": [("linear", "absent")]},
])
def test_bootstrap_validates_the_declared_resampling_and_comparison_request(options):
    from hypotrail.ml.tabular.intervals import paired_bootstrap

    with pytest.raises(ValueError):
        paired_bootstrap(rows(1, 2, 3), {"linear": rows(0, 1, 2)}, **({"replicates": 8, "seed": 42} | options))


def test_fold_errors_and_one_standard_error_keep_the_simpler_model_at_the_bound():
    from hypotrail.ml.tabular.intervals import one_standard_error, per_fold_errors

    targets = rows(0, 0, 0, 0, 0, 0)
    predictions = {"linear": rows(5, 5, 2, 4, 4, 4), "variant": rows(3, 3, 4, 3, 3, 3)}
    by_fold = per_fold_errors(targets, predictions, rows(1, 1, 2, 3, 3, 3))
    rank = {"linear": (0, 1, 1), "variant": (1, 1, 1)}

    assert by_fold["linear"] == [
        {"fold": 1, "n_rows": 2, "mae": 5, "rmse": 5},
        {"fold": 2, "n_rows": 1, "mae": 2, "rmse": 2},
        {"fold": 3, "n_rows": 3, "mae": 4, "rmse": 4},
    ]
    equal_folds = one_standard_error(by_fold, rank)
    assert (equal_folds["pick"], equal_folds["best"]) == ("linear", "variant")
    assert equal_folds["bound"] == pytest.approx(11 / 3)
    assert equal_folds["se_of_best"] == pytest.approx(1 / 3)
    with_pooled_objective = one_standard_error(by_fold, rank, points={"linear": 4, "variant": 19 / 6})
    assert (with_pooled_objective["pick"], with_pooled_objective["best"]) == ("variant", "variant")
    assert with_pooled_objective["bound"] == pytest.approx(3.5)


def test_one_standard_error_preserves_order_on_ties_and_needs_two_matching_folds():
    from hypotrail.ml.tabular.intervals import one_standard_error

    by_fold = {
        "linear": [{"fold": 1, "n_rows": 1, "rmse": 2}, {"fold": 2, "n_rows": 1, "rmse": 4}],
        "variant": [{"fold": 1, "n_rows": 1, "rmse": 2}, {"fold": 2, "n_rows": 1, "rmse": 4}],
    }
    rank = {"linear": (0, 1, 1), "variant": (0, 1, 1)}
    report = one_standard_error(by_fold, rank, metric="rmse")
    assert report == {"pick": "linear", "best": "linear", "bound": 4, "se_of_best": 1}
    assert one_standard_error({model: folds[:1] for model, folds in by_fold.items()}, rank, metric="rmse") is None
    with pytest.raises(ValueError):
        one_standard_error({**by_fold, "variant": by_fold["variant"][:1]}, rank, metric="rmse")
    with pytest.raises(ValueError):
        one_standard_error({**by_fold, "variant": [by_fold["variant"][0], {**by_fold["variant"][1], "n_rows": 2}]}, rank, metric="rmse")
