import math

import pytest


def test_mean_baseline_weights_other_fold_rows_and_keeps_input_order():
    from hypotrail.ml.tabular.run import predict_development

    targets = (2.0, 11.0, 4.0, 20.0, 14.0)
    folds = (1, 2, 1, 3, 2)

    predictions = predict_development(({},) * 5, targets, folds, "mean_baseline")

    assert predictions == pytest.approx((15.0, 26 / 3, 15.0, 31 / 4, 26 / 3))


def test_linear_applies_signed_log_before_fitting_fold_local_imputation():
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.run import predict_development

    rows = tuple({"power": value} for value in (-3, 15, None, 0, 3, 255))
    preparation = Preparation(numeric=("power",), log_transform=("power",))

    predictions = predict_development(rows, (-2, 4, 1, 0, 2, 8), (1, 1, 1, 2, 2, 2), "linear", preparation)

    assert predictions == pytest.approx((-2, 4, 2, 0, 2, 8), abs=1e-12)


def test_linear_treats_numeric_category_codes_as_nominal_and_ignores_unseen_levels():
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.run import predict_development

    rows = tuple({"origin": code} for code in (1, 1, 2, None, 3, None, 2))
    preparation = Preparation(categorical=("origin",))

    predictions = predict_development(
        rows, (10, 10, 20, 10, 100, 110, 120), (1, 1, 1, 1, 2, 2, 2), "linear", preparation
    )

    assert predictions[4:] == pytest.approx((15.0, 10.0, 20.0))


def test_development_metrics_use_every_row_and_observed_minus_predicted():
    from hypotrail.ml.tabular.assess import regression_metrics

    assert regression_metrics((2, 1, 14), (5, 1, 8)) == pytest.approx({
        "mae": 3.0,
        "rmse": math.sqrt(15),
        "mean_residual": 1.0,
    })


@pytest.mark.parametrize("targets,folds", [((1, 2), (1, 1)), ((1, 2), (1,)), ((1, math.inf), (1, 2))])
def test_predictions_refuse_malformed_development_inputs(targets, folds):
    from hypotrail.ml.tabular.run import predict_development

    with pytest.raises(ValueError):
        predict_development(({}, {}), targets, folds, "mean_baseline")


@pytest.mark.parametrize("targets,predictions", [((), ()), ((1, 2), (1,)), ((1,), (math.nan,))])
def test_assessment_refuses_unaligned_or_non_finite_values(targets, predictions):
    from hypotrail.ml.tabular.assess import regression_metrics

    with pytest.raises(ValueError):
        regression_metrics(targets, predictions)
