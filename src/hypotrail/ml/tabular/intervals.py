"""Paired development errors and selection figures on already matched rows."""

import math
from collections.abc import Iterable, Mapping, Sequence

import numpy as np


METRICS = ("mae", "rmse")
METHOD = "paired percentile bootstrap over validation rows"


def _array(cells: Mapping[str, float]) -> np.ndarray:
    try:
        values = np.asarray(tuple(cells.values()), dtype=float)
    except (TypeError, ValueError):
        raise ValueError("Targets and predictions must be finite scalars.") from None
    if values.shape != (len(cells),) or not np.isfinite(values).all():
        raise ValueError("Targets and predictions must be finite scalars.")
    return values


def _residuals(targets: Mapping[str, float], predictions: Mapping[str, Mapping[str, float]]) -> dict[str, np.ndarray]:
    """Use the supplied row order for every model and every draw."""
    if not targets or not predictions:
        raise ValueError("The comparison needs at least one row and one model.")
    row_ids = tuple(targets)
    y = _array(targets)
    out = {}
    for name, model in predictions.items():
        if tuple(model) != row_ids:
            raise ValueError("All predictions must use the same ordered rows as the targets.")
        out[name] = y - _array(model)
    return out


def _metrics(residual: np.ndarray) -> tuple[float, float]:
    mae = float(np.mean(np.abs(residual)))
    rmse = float(np.sqrt(np.mean(residual**2)))
    if not (math.isfinite(mae) and math.isfinite(rmse)):
        raise ValueError("The regression errors must be finite.")
    return mae, rmse


def _summary(residual: np.ndarray) -> dict:
    absolute = np.abs(residual)
    mae, rmse = _metrics(residual)
    return {
        "n": len(residual), "mae": mae, "rmse": rmse, "mean_residual": float(residual.mean()),
        "median_abs_residual": float(np.median(absolute)), "max_abs_residual": float(absolute.max()),
    }


def _interval(samples: np.ndarray, level: float) -> dict:
    alpha = (1.0 - level) / 2.0
    low, high = np.percentile(samples, [100 * alpha, 100 * (1 - alpha)])
    return {"low": float(low), "high": float(high)}


def _relative_reduction(delta: Mapping[str, float], reference: float) -> dict:
    """Scale the paired difference and reverse its bounds using the reference point."""
    if reference <= 0:
        return {"point": None, "low": None, "high": None}
    return {"point": -delta["point"] / reference, "low": -delta["high"] / reference, "high": -delta["low"] / reference}


def paired_bootstrap(
    targets: Mapping[str, float],
    predictions: Mapping[str, Mapping[str, float]],
    replicates: int,
    seed: int,
    *,
    level: float = 0.95,
    reference: str | None = None,
    pairs: Iterable[tuple[str, str]] = (),
) -> dict:
    """Port the old percentile bootstrap with one row draw per replicate."""
    if type(replicates) is not int or replicates < 1:
        raise ValueError("The replicate count must be a positive integer.")
    if type(seed) is not int or seed < 0:
        raise ValueError("The seed must be a nonnegative integer.")
    if not 0 < level < 1:
        raise ValueError("The confidence level must be between zero and one.")

    residuals = _residuals(targets, predictions)
    reference = next(iter(residuals)) if reference is None else reference
    pairs = tuple(pairs)
    if reference not in residuals or any(name not in residuals or other not in residuals for name, other in pairs):
        raise ValueError("Every requested comparison must name recorded models.")

    points = {name: _summary(residual) for name, residual in residuals.items()}
    samples = {name: np.empty((replicates, len(METRICS))) for name in residuals}
    size = len(targets)
    rng = np.random.default_rng(seed)
    for replicate in range(replicates):
        positions = rng.integers(0, size, size)
        for name, residual in residuals.items():
            samples[name][replicate] = _metrics(residual[positions])

    def difference(name: str, other: str) -> dict:
        differences = samples[name] - samples[other]
        return {
            metric: {"point": points[name][metric] - points[other][metric], **_interval(differences[:, index], level)}
            for index, metric in enumerate(METRICS)
        }

    intervals = {
        name: {metric: _interval(draws[:, index], level) for index, metric in enumerate(METRICS)}
        for name, draws in samples.items()
    }
    deltas = {name: difference(name, reference) for name in residuals if name != reference}
    reductions = {
        name: {metric: _relative_reduction(delta[metric], points[reference][metric]) for metric in METRICS}
        for name, delta in deltas.items()
    }
    return {
        "replicates": replicates, "seed": seed, "level": level, "method": METHOD, "reference": reference,
        "models": points, "intervals": intervals, "deltas": deltas, "relative_reductions": reductions,
        "comparisons": {name: {"reference": other, **difference(name, other)} for name, other in pairs},
    }


def per_fold_errors(
    targets: Mapping[str, float], predictions: Mapping[str, Mapping[str, float]], folds: Mapping[str, int],
) -> dict[str, list[dict]]:
    """Derive each model's errors on the declared development folds."""
    if folds.keys() != targets.keys() or any(type(fold) is not int or fold < 1 for fold in folds.values()):
        raise ValueError("Fold assignments must cover the target rows with positive integer labels.")
    residuals = _residuals(targets, predictions)
    assignment = np.asarray(tuple(folds[row_id] for row_id in targets))
    result = {name: [] for name in residuals}
    for fold in sorted(set(folds.values())):
        mask = assignment == fold
        size = int(mask.sum())
        for name, residual in residuals.items():
            mae, rmse = _metrics(residual[mask])
            result[name].append({"fold": fold, "n_rows": size, "mae": mae, "rmse": rmse})
    return result


def one_standard_error(
    by_fold: Mapping[str, Sequence[Mapping]],
    complexity: Mapping[str, tuple[int, int, int]],
    *,
    metric: str = "mae",
    points: Mapping[str, float] | None = None,
) -> dict | None:
    """Keep the simplest model within one standard error of the best.

    Use the equal-weight fold means unless an explicit objective supplies its pooled points.
    Supply the candidate and its variants in declared order to break exact ties.
    """
    if metric not in METRICS or complexity.keys() != by_fold.keys() or (points is not None and points.keys() != by_fold.keys()):
        raise ValueError("Selection requires a supported metric and matching model metadata.")
    if not by_fold:
        return None

    populations = [tuple((item["fold"], item["n_rows"]) for item in fold_errors) for fold_errors in by_fold.values()]
    common = populations[0]
    if any(population != common for population in populations) or len({fold for fold, _ in common}) != len(common):
        raise ValueError("Selection requires the same ordered folds and counts for each model.")
    size = len(common)
    if size < 2:
        return None

    values = {name: [float(item[metric]) for item in errors] for name, errors in by_fold.items()}
    means = {name: sum(metrics) / size for name, metrics in values.items()}
    selected_points = means if points is None else points
    if not all(math.isfinite(value) for errors in values.values() for value in errors) or not all(
        math.isfinite(value) for value in selected_points.values()
    ):
        raise ValueError("Selection requires finite errors for every model and fold.")

    best = min(values, key=selected_points.__getitem__)
    fold_sd = math.sqrt(sum((value - means[best]) ** 2 for value in values[best]) / (size - 1))
    error = fold_sd / math.sqrt(size)
    bound = selected_points[best] + error
    eligible = (name for name in values if selected_points[name] <= bound + 1e-12)
    pick = min(eligible, key=complexity.__getitem__)
    return {"pick": pick, "best": best, "bound": bound, "se_of_best": error}
