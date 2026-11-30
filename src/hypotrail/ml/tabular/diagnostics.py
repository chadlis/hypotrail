"""Regression diagnostics on supplied development Observations.

The computations follow the pinned companion at 4ef4925, in diagnostics.py
and the residual grouping of activities.py and eda.py.
"""

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from hypotrail.core import artifacts, canonical, evaluator, exposure, revisions, scorers
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.tabular import assess, development
from hypotrail.ml.tabular.configuration import Preparation
from hypotrail.ml.tabular.study import SAMPLING_ROLE


_NUMERIC = {"numeric", "integer"}
_SEGMENTS = {"category", "binary", "ordinal"}
_MISSING = "(missing)"
_OTHER = "(other values)"
_QUANTILES = 5
_SMALL_CELL_ROWS = 30
_SEGMENT_ROWS = 100
_SCATTER_POINTS = 150
_CHECK_ALPHA = 0.01
_SLOPE_BAND = (0.8, 1.2)
_STAGE = "diagnostics"


def _cell_text(value) -> str:
    if value is None or value != value:
        return _MISSING
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def _category_labels(values) -> tuple[np.ndarray, list[str]]:
    labels = [_cell_text(value) for value in values]
    counts = Counter(labels)
    if len(counts) > 12:
        kept = {label for label, _ in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:11]}
        labels = [label if label in kept else _OTHER for label in labels]
    distinct = set(labels)
    order = sorted(distinct - {_MISSING, _OTHER}) + [label for label in (_OTHER, _MISSING) if label in distinct]
    return np.asarray(labels, dtype=object), order


def _quantile_cut(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    present = ~np.isnan(values)
    quantiles = np.linspace(0, 1, _QUANTILES + 1)
    quantiles = np.where(_QUANTILES * quantiles == np.arange(_QUANTILES + 1), quantiles, np.nextafter(quantiles, 1))
    edges = np.unique(np.quantile(values[present], quantiles))
    labels = np.full(len(values), -1)
    labels[present] = np.maximum(np.searchsorted(edges, values[present], side="left") - 1, 0)
    return labels, edges


def _round_boundary(value: float, precision: int) -> float:
    if value == 0:
        return 0.0
    digits = precision - math.floor(math.log10(abs(value))) - 1 if abs(value) < 1 else precision
    return float(np.around(value, digits))


def _interval_labels(edges: np.ndarray) -> list[str]:
    precision = 3
    rounded = [_round_boundary(edge, precision) for edge in edges]
    for trial in range(4, 20):
        if len(set(rounded)) == len(edges):
            break
        precision = trial
        rounded = [_round_boundary(edge, precision) for edge in edges]
    if len(set(rounded)) != len(edges):
        precision = 3
        rounded = [_round_boundary(edge, precision) for edge in edges]
    rounded[0] -= 10**(-precision)
    return [f"({low}, {high}]" for low, high in zip(rounded, rounded[1:])]


def _errors(residual: np.ndarray) -> dict:
    return {"mean_residual": float(residual.mean()), "mae": float(np.abs(residual).mean())}


def _residual_groups(column: str, values: list, residual: np.ndarray, numeric: bool) -> dict:
    binned = numeric and len({value for value in values if _cell_text(value) != _MISSING}) > _QUANTILES
    if binned:
        labels, edges = _quantile_cut(np.asarray(values, dtype=float))
        bins = list(enumerate(_interval_labels(edges)))
        if np.any(labels == -1):
            bins.append((-1, _MISSING))
    else:
        labels, order = _category_labels(values)
        if numeric:
            order = sorted((label for label in order if label != _MISSING), key=float) + ([_MISSING] if _MISSING in order else [])
        bins = [(label, label) for label in order]
    groups = []
    for code, label in bins:
        selected = residual[labels == code]
        if len(selected):
            groups.append({"value": label, "n": len(selected), **_errors(selected), "small_cell": len(selected) < _SMALL_CELL_ROWS})
    return {
        "column": column, "binned": binned, "binning": f"{_QUANTILES} quantile bins of the rows shown" if binned else None,
        "groups": groups,
    }


def _number_words(value: float) -> str:
    value = float(value)
    if value.is_integer():
        return str(int(value))
    return f"{value:.3g}" if abs(value) < 1_000 else f"{value:.0f}"


def _period_bands(column: str, values: list, residuals: Mapping[str, np.ndarray], unit: str | None) -> dict:
    distinct = sorted({value for value in values if _cell_text(value) != _MISSING}, key=lambda value: (str(type(value)), value))
    binned = len(distinct) > 12
    binning = None
    if binned:
        numbers = np.asarray(values, dtype=float)
        labels, edges = _quantile_cut(numbers)
        intervals = _interval_labels(edges)
        suffix = f" {unit}" if unit else ""
        names = []
        for index, interval in enumerate(intervals):
            group = numbers[labels == index]
            names.append(f"{_number_words(group.min())} to {_number_words(group.max())}{suffix}" if len(group) else interval)
        if len(set(names)) != len(names):
            names = intervals
        bins = list(enumerate(names))
        binning = f"{len(names)} out-of-fold quantile bins"
        if len(names) < _QUANTILES:
            binning += f" ({_QUANTILES} asked; tied values merged the others)"
    else:
        labels = np.asarray([str(value) for value in values], dtype=object)
        bins = [(str(value), str(value)) for value in distinct]

    groups = []
    for code, label in bins:
        mask = labels == code
        count = int(np.count_nonzero(mask))
        if count:
            groups.append({
                "value": label, "n_rows": count, "small_count": count < _SMALL_CELL_ROWS,
                "models": {name: _errors(residual[mask]) for name, residual in residuals.items()},
            })
    return {"column": column, "binned": binned, "binning": binning, "groups": groups, "min_group_rows": _SMALL_CELL_ROWS}


def _scatter(row_keys, observed: np.ndarray, predicted: np.ndarray, order: np.ndarray) -> dict:
    count = len(order)
    if count > _SCATTER_POINTS:
        positions = np.unique(np.linspace(0, count - 1, _SCATTER_POINTS).round().astype(int))
        order = order[positions]
    return {
        "n_rows": count, "n_shown": len(order),
        "sampling": "every row" if count <= _SCATTER_POINTS else f"{_SCATTER_POINTS} rows evenly spaced in prediction order",
        "points": [{"row_key": row_keys[i], "prediction": float(predicted[i]), "observed": float(observed[i]),
                    "residual": float(observed[i] - predicted[i])} for i in order],
    }


def _ranks(values: np.ndarray) -> np.ndarray:
    _, inverse, counts = np.unique(values, return_inverse=True, return_counts=True)
    return (counts.cumsum() - counts / 2 + 0.5)[inverse]


def _heteroscedasticity(predicted: np.ndarray, residual: np.ndarray, order: np.ndarray) -> dict:
    absolute = np.abs(residual)
    correlation = None
    if len(predicted) > 2 and np.ptp(predicted) > 0 and np.ptp(absolute) > 0:
        correlation = float(np.corrcoef(_ranks(predicted), _ranks(absolute))[0, 1])
    third = len(order) // 3
    ratio = None
    if third >= 2:
        bottom = residual[order[:third]].std(ddof=1)
        if bottom > 0:
            ratio = float(residual[order[-third:]].std(ddof=1) / bottom)
    flag = correlation is not None and abs(correlation) >= 0.2 or ratio is not None and (ratio >= 1.5 or ratio <= 1 / 1.5)
    return {"abs_residual_prediction_correlation": correlation, "spread_ratio_top_bottom": ratio, "flag": flag}


def _chi_square_tail(statistic: float, degrees: int) -> float:
    """Use the half-integer gamma recurrence for the chi-square upper tail."""
    half = statistic / 2
    if half == 0:
        return 1.0
    if math.isinf(half):
        return 0.0
    if degrees % 2:
        shape, tail = 0.5, math.erfc(math.sqrt(half))
    else:
        shape, tail = 1.0, math.exp(-half)
    while shape < degrees / 2:
        tail += math.exp(shape * math.log(half) - half - math.lgamma(shape + 1))
        shape += 1
    return min(tail, 1.0)


def _nonlinearity(column: str, values: np.ndarray, observed: np.ndarray, predicted: np.ndarray, sd: float, level: float) -> dict:
    labels, edges = _quantile_cut(values)
    bins, statistic = [], 0.0
    for index in range(len(edges) - 1):
        mask = labels == index
        count = int(np.count_nonzero(mask))
        if count < 2:
            continue
        gap = float(observed[mask].mean() - predicted[mask].mean())
        se = sd / math.sqrt(count)
        statistic += (gap / se)**2 if se > 0 else 0.0
        cells = values[mask]
        bins.append({"bin": index + 1, "n": count, "low": float(cells.min()), "high": float(cells.max()), "gap": gap, "se": se})
    degrees = len(bins)
    p_value = _chi_square_tail(statistic, degrees) if degrees else None
    return {"feature": column, "bins": bins, "statistic": statistic, "df": degrees, "p_value": p_value,
            "level": level, "flagged": p_value is not None and p_value < level}


def _slope(observed: np.ndarray, predicted: np.ndarray) -> tuple[float | None, float | None]:
    if len(predicted) < 3 or np.ptp(predicted) == 0:
        return None, None
    centered = predicted - predicted.mean()
    spread = float((centered**2).sum())
    target = observed - observed.mean()
    slope = float((centered * target).sum() / spread)
    variance = float(((target - slope * centered)**2).sum() / (len(predicted) - 2))
    return slope, math.sqrt(variance / spread)


def _interaction(column: str, values: list, observed: np.ndarray, predicted: np.ndarray, level: float) -> dict:
    labels, order = _category_labels(values)
    groups = []
    for label in order:
        mask = labels == label
        count = int(np.count_nonzero(mask))
        if count < _SEGMENT_ROWS:
            continue
        slope, se = _slope(observed[mask], predicted[mask])
        if slope is not None and se:
            groups.append({"value": label, "n": count, "slope": slope, "se": se})
    q = p_value = None
    degrees = max(len(groups) - 1, 0)
    if degrees:
        weights = np.array([1 / group["se"]**2 for group in groups])
        slopes = np.array([group["slope"] for group in groups])
        pooled = float((weights * slopes).sum() / weights.sum())
        q = float((weights * (slopes - pooled)**2).sum())
        p_value = _chi_square_tail(q, degrees)
    return {"feature": column, "groups": groups, "q": q, "df": degrees, "p_value": p_value,
            "level": level, "flagged": p_value is not None and p_value < level}


def _linear_checks(model, observed, predicted, residual, values, numeric, segments) -> dict:
    tested = {}
    for column in numeric:
        cells = np.asarray(values[column], dtype=float)
        if len(np.unique(cells[~np.isnan(cells)])) > _QUANTILES:
            tested[column] = cells
    sd = float(residual.std(ddof=1)) if len(residual) > 1 else 0.0
    nonlinearity = [_nonlinearity(column, cells, observed, predicted, sd, _CHECK_ALPHA / len(tested))
                    for column, cells in tested.items()]
    interaction = [_interaction(column, values[column], observed, predicted, _CHECK_ALPHA / len(segments)) for column in segments]
    slope, se = _slope(observed, predicted)
    half = 1.959963984540054 * se if se else None
    low = slope - half if half is not None else None
    high = slope + half if half is not None else None
    outside = low is not None and not _SLOPE_BAND[0] <= slope <= _SLOPE_BAND[1] and not low <= 1 <= high
    calibration = {"slope": slope, "se": se, "low": low, "high": high, "band": list(_SLOPE_BAND), "flagged": outside}
    flags = [{"check": kind, "feature": check["feature"], "p_value": check["p_value"]}
             for kind, checks in (("nonlinearity", nonlinearity), ("interaction", interaction))
             for check in checks if check["flagged"]]
    if outside:
        flags.append({"check": "calibration_slope", "feature": None, "p_value": None, "slope": slope})
    return {"model": model, "nonlinearity": nonlinearity, "interaction": interaction, "calibration_slope": calibration,
            "flags": flags, "alpha": _CHECK_ALPHA}


def development_diagnostics(
    partition: str,
    rows: Mapping[str, Mapping[str, float | str | None]],
    observed: Sequence[float],
    predictions: Mapping[str, Sequence[float]],
    feature_types: Mapping[str, str],
    *,
    candidate: str,
    period_column: str | None = None,
    period_unit: str | None = None,
) -> dict:
    """Summarize already verified, aligned development points in the caller's row order.

    Supply the candidate's used features in Workload declaration order. All prediction
    vectors use the same target and row order. No source is opened and no model is fitted.
    """
    if partition != DEV:
        raise ValueError("Diagnostics require the development Partition.")
    target = np.asarray(observed, dtype=float)
    fitted = {name: np.asarray(vector, dtype=float) for name, vector in predictions.items()}
    if (target.shape != (len(rows),) or not len(target) or candidate not in fitted or not np.isfinite(target).all()
            or any(vector.shape != target.shape or not np.isfinite(vector).all() for vector in fitted.values())):
        raise ValueError("Diagnostics require aligned, finite development Observations.")
    residuals = {name: target - vector for name, vector in fitted.items()}
    numeric = [name for name, kind in feature_types.items() if kind in _NUMERIC]
    segments = [name for name, kind in feature_types.items() if kind in _SEGMENTS][:2]
    values = {name: [row[name] for row in rows.values()] for name in segments + numeric}
    predicted = fitted[candidate]
    residual = residuals[candidate]
    order = np.argsort(predicted, kind="stable")
    period = [_period_bands(period_column, [row[period_column] for row in rows.values()], residuals, period_unit)] if period_column else []
    return {
        "by_feature": [_residual_groups(name, values[name], residual, name in numeric) for name in (segments + numeric)[:8]],
        "residuals_by": period,
        "scatter": _scatter(tuple(rows), target, predicted, order),
        "heteroscedasticity": _heteroscedasticity(predicted, residual, order),
        "linear_checks": _linear_checks(candidate, target, predicted, residual, values, numeric, segments),
    }


def _assessment_observation(study, spec, workload, configuration, assessment_id):
    assessment = layout.find_assessment(study, assessment_id)
    if assessment is None:
        raise InvalidInputError(
            "ASSESSMENT_NOT_FOUND", "The Study keeps no Assessment with that ID.",
            stage=_STAGE, details={"assessment_id": assessment_id},
        )
    observation, manifest, references = assess.development_observation_record(
        study, spec, assessment["observation_set_id"], stage=_STAGE,
    )
    effective = manifest["effective_config"]
    recorded_configuration = effective.get("configuration") or {}
    if (
        assessment["study_revision"] != revisions.identity(spec) or assessment["references_ref"] != references
        or manifest["technical_status"] != "completed" or manifest["effective_config_digest"] != canonical.digest(effective)
        or observation["provenance"].get("configuration") != configuration
        or recorded_configuration.get("id") != configuration
        or (recorded_configuration.get("declared") or {}).get("kind") != configuration
        or (effective.get("protocol") or {}).get("protocol_digest") != spec["protocol_digest"]
        or effective.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
        or workload not in manifest["input_refs"]
    ):
        raise InvalidInputError(
            "OBSERVATIONS_INVALID", "The diagnostics require Assessments of the current development Configurations.", stage=_STAGE,
        )
    return observation, effective, references


def _recorded_features(study: Path, spec: dict, declaration: dict, linear_config: dict) -> dict[str, str]:
    """Check the fitted features and read their frozen display order."""
    try:
        expected = Preparation.from_study(study, spec, declaration)
        preparation = linear_config["configuration"]["declared"]["preparation"]
        numeric, categorical = preparation["numeric"], preparation["categorical"]
        if (
            len(numeric) != len(expected.numeric) or set(numeric) != set(expected.numeric)
            or len(categorical) != len(expected.categorical) or set(categorical) != set(expected.categorical)
            or tuple(preparation["log_transform"]) != expected.log_transform
            or tuple(preparation["missing_indicators"]) != expected.missing_indicators
            or preparation.get("fold_preparation") != expected.fold_preparation
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise IntegrityError("DATA_INTEGRITY", "The recorded features differ from the Workload declaration.", stage=_STAGE) from None

    return _feature_types(study, spec, declaration, numeric, categorical)


def _feature_types(
    study: Path, spec: dict, declaration: Mapping, numeric: Sequence[str], categorical: Sequence[str], *, read_verified=None,
) -> dict[str, str]:
    columns = declaration["columns"]
    ref = next((entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == SAMPLING_ROLE), None)
    if ref is None:
        return {name: columns[name]["type"] for name in (*categorical, *numeric)}
    if read_verified is not None and (ref["path"] != "artifacts/sampling.json" or ref["media_type"] != "application/json"):
        raise IntegrityError("ARTIFACT_INTEGRITY", "The frozen column order requires the Study sampling artifact.", stage=_STAGE)
    sampling = canonical.loads((read_verified or artifacts.read_verified)(study, ref))
    order = sampling.get("columns") if isinstance(sampling, dict) else None
    if (not isinstance(order, list) or len(order) != len(columns)
            or not all(isinstance(name, str) for name in order) or set(order) != columns.keys()):
        raise IntegrityError("ARTIFACT_INTEGRITY", "The frozen column order does not match the Workload declaration.", stage=_STAGE)
    used = set(numeric) | set(categorical)
    return {name: columns[name]["type"] for name in order if name in used}


def read_development(
    study: Path, *, linear_assessment_id: str, baseline_assessment_id: str, partition: str = DEV,
) -> dict:
    """Read the out-of-fold diagnostics of the current tabular Study without recording an Exposure."""
    exposure.refuse_public_check(PUBLIC_CHECK, partition)
    if partition != DEV:
        raise InvalidInputError("PARTITION_NOT_DECLARED", "The diagnostics require the development Partition.", stage=_STAGE)
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage="study")
    workload = layout.tabular_workload_ref(spec)
    if workload is None or spec["domain"] != scorers.REGRESSION:
        raise InvalidInputError("UNSUPPORTED_CAPABILITY", "The diagnostics require a tabular Study.", stage="study")

    linear, linear_config, linear_references = _assessment_observation(study, spec, workload, "linear", linear_assessment_id)
    baseline, baseline_config, baseline_references = _assessment_observation(
        study, spec, workload, "mean_baseline", baseline_assessment_id,
    )
    if linear_references["sha256"] != baseline_references["sha256"]:
        raise IntegrityError("DATA_INTEGRITY", "The Assessments used different development References.", stage=_STAGE)
    digest = linear_config["input_digests"].get("dataset")
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None or digest != baseline_config["input_digests"].get("dataset"):
        raise IntegrityError("DATA_INTEGRITY", "The Assessments require the same recorded development export digest.", stage=_STAGE)

    declaration = canonical.loads(artifacts.read_verified(study, workload))
    feature_types = _recorded_features(study, spec, declaration, linear_config)
    return _read_development_points(
        study, spec, declaration, digest, feature_types, (linear, linear_references), (baseline, baseline_references),
    )


def read_verified_development(
    study: Path, spec: dict, declaration: Mapping, preparation: Preparation, *, digest: str,
    linear: tuple[dict, dict], baseline: tuple[dict, dict], read_verified=None,
) -> dict:
    """Calculate the diagnostics from the Models verifier's exact Development inputs."""
    if linear[1]["sha256"] != baseline[1]["sha256"]:
        raise IntegrityError("DATA_INTEGRITY", "The Assessments used different development References.", stage=_STAGE)
    features = _feature_types(study, spec, declaration, preparation.numeric, preparation.categorical, read_verified=read_verified)
    return _read_development_points(study, spec, declaration, digest, features, linear, baseline, read_verified=read_verified)


def _read_development_points(
    study: Path, spec: dict, declaration: Mapping, digest: str, feature_types: Mapping[str, str],
    linear: tuple[dict, dict], baseline: tuple[dict, dict], read_verified=None,
) -> dict:
    linear_observations, linear_references = linear
    baseline_observations, baseline_references = baseline
    data = development.read(study, spec, declaration, expected_digest=digest, read_verified=read_verified)
    ids, observed, predicted = assess.read_development_observations(
        study, linear_observations, linear_references, stage=_STAGE, read_verified=read_verified,
    )
    baseline_ids, _, baseline_predictions = assess.read_development_observations(
        study, baseline_observations, baseline_references, stage=_STAGE, read_verified=read_verified,
    )
    if ids != baseline_ids:
        raise IntegrityError("DATA_INTEGRITY", "The Assessments used different development rows.", stage=_STAGE)
    points_by_id = dict(zip(ids, zip(observed, predicted, baseline_predictions, strict=True), strict=True))
    return _summarize_development(declaration, feature_types, data.ids, data.rows, points_by_id)


def choice_diagnostics(
    study: Path, spec: dict, declaration: Mapping, preparation: Preparation, digest: str,
    targets: Mapping, linear: Mapping, baseline: Mapping, *, read_verified,
) -> dict:
    """Use the Model choice points and the fitted features of the pinned Development export."""
    evaluator.refuse_protected(spec, stage=_STAGE)
    features = _feature_types(study, spec, declaration, preparation.numeric, preparation.categorical, read_verified=read_verified)
    projected = development.project(study, spec, declaration, expected_digest=digest, read_verified=read_verified)
    if set(projected.ids) != targets.keys() or targets.keys() != linear.keys() or targets.keys() != baseline.keys():
        raise IntegrityError("DATA_INTEGRITY", "The Assessments used different development rows.", stage=_STAGE)
    periods = [name for name, column in declaration["columns"].items() if column["role"] == "time"]
    selected = tuple(dict.fromkeys((*features, declaration["target_column"], *(periods if len(periods) == 1 else ()))))
    rows = projected.cells(projected.ids, selected)
    points_by_id = {identifier: (targets[identifier], linear[identifier], baseline[identifier]) for identifier in projected.ids}
    return _summarize_development(declaration, features, projected.ids, rows, points_by_id)


def _summarize_development(
    declaration: Mapping, feature_types: Mapping, ids: Sequence[str], source_rows: Sequence[Mapping], points_by_id: Mapping,
) -> dict:
    values, fitted, reference = zip(*(points_by_id[row_id] for row_id in ids), strict=True)
    target = declaration["target_column"]
    if any(row[target] != value for row, value in zip(source_rows, values, strict=True)):
        raise IntegrityError("DATA_INTEGRITY", "The References differ from the development targets.", stage=_STAGE)

    columns = declaration["columns"]
    periods = [name for name, column in columns.items() if column["role"] == "time"]
    period = periods[0] if len(periods) == 1 else None
    rows = {row_id: {name: row[name] for name in feature_types} for row_id, row in zip(ids, source_rows, strict=True)}
    if period is not None:
        integer = columns[period]["type"] == "integer"
        for row_id, row in zip(ids, source_rows, strict=True):
            value = row[period]
            rows[row_id][period] = int(value) if integer and value is not None else value
    try:
        diagnostics = development_diagnostics(
            DEV, rows, values, {"linear": fitted, "mean_baseline": reference}, feature_types,
            candidate="linear", period_column=period, period_unit=columns[period].get("unit") if period else None,
        )
    except ValueError:
        raise IntegrityError("DATA_INTEGRITY", "The diagnostics require finite, aligned development points.", stage=_STAGE) from None
    return {**diagnostics, "unit": declaration["target_unit"]}
