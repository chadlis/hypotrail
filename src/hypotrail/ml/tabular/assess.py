"""Regression metrics over aligned development targets and predictions."""

import math
from collections.abc import Sequence

from hypotrail.core.scorers import mean_absolute_error, root_mean_squared_error


def regression_metrics(targets: Sequence[float], predictions: Sequence[float]) -> dict[str, float]:
    """Return errors in the target unit, with residuals observed minus predicted."""
    residuals = [observed - predicted for observed, predicted in zip(targets, predictions, strict=True)]
    if not residuals or not all(map(math.isfinite, residuals)):
        raise ValueError("Development residuals must be nonempty and finite.")
    absolute_errors = [abs(value) for value in residuals]
    return {
        "mae": mean_absolute_error(absolute_errors),
        "rmse": root_mean_squared_error(absolute_errors),
        "mean_residual": math.fsum(residuals) / len(residuals),
    }
