"""Summarize projected development targets with the pinned old exploration rules."""

from collections import Counter
from collections.abc import Mapping, Sequence
from itertools import combinations

import numpy as np

from hypotrail.ml.partitions import DEV
from hypotrail.ml.profile import student_t_mean_interval


MIN_GROUP_ROWS = 30
MAX_GROUPS = 20
OTHER_GROUP = "(other values)"
QUANTILE_BINS = 5
MAX_DISTINCT_BEFORE_BINNING = 12
NULL_SEED = 20261019
NULL_SHUFFLES = 19
NULL_BAND_NOTE = (
    f"The band is the range of the same figure after shuffling the target among the training rows {NULL_SHUFFLES} times (fixed seed): "
    "what chance alone draws. A pattern inside it is not distinguishable from chance; one above every shuffle happens by chance "
    f"about once in {NULL_SHUFFLES + 1} looks."
)


def _mean(values: np.ndarray) -> float | None:
    return float(values.mean()) if len(values) else None


def _sd(values: np.ndarray) -> float | None:
    return float(values.std(ddof=1)) if len(values) > 1 else None


def target_summary(target: str, unit: str, values: np.ndarray) -> dict:
    present = values[~np.isnan(values)]
    quartiles = np.quantile(present, (0, 0.25, 0.5, 0.75, 1)).tolist() if len(present) else [None] * 5
    return {
        "partition": DEV, "target": target, "unit": unit, "n_rows": len(values), "n_missing": len(values) - len(present),
        "n": len(present), "mean": _mean(present), "sd": _sd(present),
        **dict(zip(("min", "q25", "median", "q75", "max"), quartiles, strict=True)),
        "note": "Distribution of the target on training rows, in its unit. The mean is what the baseline predicts for every row.",
        "mean_interval": student_t_mean_interval(present), "question": "How is the target distributed among the training rows?",
    }


def _marker_pair(a: dict, b: dict, overlap: int) -> dict:
    return {
        "a": {key: a[key] for key in ("column", "value")}, "b": {key: b[key] for key in ("column", "value")},
        "n_a": a["n_rows"], "n_b": b["n_rows"], "n_both": overlap, "n_either": a["n_rows"] + b["n_rows"] - overlap,
        "same_rows": overlap > 0 and overlap == a["n_rows"] == b["n_rows"],
    }


def special_values(target: str, unit: str, values: np.ndarray, markers: Mapping, features: Sequence[tuple]) -> dict:
    items, masks = [], []
    for index, (name, marker) in enumerate(markers.items()):
        mask = np.array([cells[index] is None for cells in features], dtype=bool)
        masks.append(mask)
        count = int(mask.sum())
        items.append({
            "column": name, "value": marker["value"], "meaning": marker["meaning"],
            "status": marker.get("status"), "source": marker.get("source"),
            "n_rows": count, "share": count / len(values) if len(values) else None,
            "mean_target": _mean(values[mask & ~np.isnan(values)]),
        })
    pairs = [_marker_pair(items[i], items[j], int((masks[i] & masks[j]).sum())) for i, j in combinations(range(len(items)), 2)]
    return {
        "partition": DEV, "n_rows": len(values), "target": target, "unit": unit,
        "special_values": items, "co_occurrence": pairs,
        "note": "Counts on training rows. A missing-value marker is imputed by the model, with an indicator column for a numeric variable.",
        "question": "How many training rows carry each special value, and how does the target look among them?",
    }


def _bound(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return f"{value:.3g}" if abs(value) < 1000 else f"{value:.0f}"


def _round_edge(value: float, precision: int) -> float:
    if 0 < abs(value) < 1:
        precision -= int(np.floor(np.log10(abs(value)))) + 1
    return float(np.around(value, precision))


def _interval_labels(edges: np.ndarray) -> list[str]:
    # Reproduce the legacy qcut display when a bin is empty or observed bounds share a label.
    for precision in range(3, 20):
        bounds = [_round_edge(value, precision) for value in edges]
        if len(set(bounds)) == len(bounds):
            break
    else:
        precision = 3
        bounds = [_round_edge(value, precision) for value in edges]
    bounds[0] -= 10**(-precision)
    return [f"({a}, {b}]" for a, b in zip(bounds, bounds[1:])]


def _quantile_labels(ordinary: list, unit: str | None) -> tuple[dict, list]:
    values = np.array(ordinary, dtype=float)
    probabilities = np.linspace(0, 1, QUANTILE_BINS + 1)
    np.putmask(probabilities, QUANTILE_BINS * probabilities != np.arange(len(probabilities)), np.nextafter(probabilities, 1))
    edges = np.unique(np.quantile(values, probabilities))
    indices = np.maximum(np.searchsorted(edges, values, side="left") - 1, 0)
    intervals = _interval_labels(edges)
    suffix = f" {unit}" if unit else ""
    labels = []
    for index, interval in enumerate(intervals):
        inside = values[indices == index]
        labels.append(f"{_bound(inside.min())} to {_bound(inside.max())}{suffix}" if len(inside) else interval)
    if len(set(labels)) < len(labels):
        labels = intervals
    return {value: labels[index] for value, index in zip(ordinary, indices, strict=True)}, labels


def _groups(features: Sequence, metadata: Mapping) -> tuple[list, list, int, int]:
    ordinary = [value for value in features if value is not None]
    counts = Counter(ordinary)
    numeric = metadata["type"] in ("numeric", "integer")
    if numeric and len(counts) > MAX_DISTINCT_BEFORE_BINNING:
        labels, order = _quantile_labels(ordinary, metadata.get("unit"))
        bins, folded = len(order), 0
    else:
        ordered = sorted(counts)
        kept = set(sorted(ordered, key=lambda value: (-counts[value], value))[:MAX_GROUPS])
        integer = metadata["type"] == "integer" and len(ordinary) == len(features)
        labels = {value: str(int(value) if integer else value) if value in kept else OTHER_GROUP for value in ordered}
        order = [labels[value] for value in ordered if value in kept]
        bins, folded = 0, len(ordered) - len(kept)
        if folded:
            order.append(OTHER_GROUP)
    marker = metadata.get("special_missing")
    missing_label = f'{marker["value"]} (special value)' if marker else "(missing)"
    if len(ordinary) != len(features):
        order.append(missing_label)
    return [labels[value] if value is not None else missing_label for value in features], order, bins, folded


def _spread(values: list[float | None], groups: Sequence[dict]) -> float | None:
    large = [value for value, group in zip(values, groups, strict=True) if value is not None and group["n_rows"] >= MIN_GROUP_ROWS]
    pool = large if len(large) >= 2 else [value for value in values if value is not None]
    return max(pool) - min(pool) if len(pool) >= 2 else None


def _add_null_band(groups: Sequence[dict], masks: Sequence[np.ndarray], values: np.ndarray) -> dict:
    random = np.random.default_rng(NULL_SEED)
    shuffled_means = []
    for _ in range(NULL_SHUFFLES):
        shuffled = random.permutation(values)
        shuffled_means.append([_mean(shuffled[mask & ~np.isnan(shuffled)]) for mask in masks])
    for group, band in zip(groups, zip(*shuffled_means), strict=True):
        finite = [value for value in band if value is not None]
        group["null_band"] = {"low": min(finite) if finite else None, "high": max(finite) if finite else None}
    observed = _spread([group["mean"] for group in groups], groups)
    spreads = [value for means in shuffled_means if (value := _spread(means, groups)) is not None]
    chart = {
        "statistic": f"spread between the largest and the smallest group value among groups of at least {MIN_GROUP_ROWS} training rows",
        "observed": observed, "null_min": min(spreads) if spreads else None, "null_max": max(spreads) if spreads else None,
        "outside": observed is not None and bool(spreads) and observed > max(spreads),
    }
    return {"chart": chart, "shuffles": NULL_SHUFFLES, "seed": NULL_SEED, "note": NULL_BAND_NOTE}


def mean_by(target: str, unit: str, values: np.ndarray, column: str, metadata: Mapping, features: Sequence) -> dict:
    labels, order, bins, folded = _groups(features, metadata)
    labels = np.array(labels, dtype=object)
    groups, masks, warnings = [], [], []
    for label in order:
        mask = labels == label
        count = int(mask.sum())
        if not count:
            continue
        masks.append(mask)
        present = values[mask & ~np.isnan(values)]
        small = count < MIN_GROUP_ROWS
        groups.append({
            "value": label, "n_rows": count, "mean": _mean(present), "sd": _sd(present),
            "small_count": small, "interval": student_t_mean_interval(present),
        })
        if small:
            warnings.append(f"{column} = {label}: only {count} training rows; its mean is too noisy to read on its own.")
    other = None
    if folded:
        folded_group = next(group for group in groups if group["value"] == OTHER_GROUP)
        other = {"n_values": folded, "n_rows": folded_group["n_rows"], "mean": folded_group["mean"]}
        warnings.insert(0, f"{column} has {MAX_GROUPS + folded} values: the {MAX_GROUPS} largest groups are shown and the other "
                        f"{folded} values are grouped as {OTHER_GROUP!r} ({other['n_rows']} training rows).")
    binning = f"{bins} development quantile bins" if bins else None
    if 0 < bins < QUANTILE_BINS:
        binning += f" ({QUANTILE_BINS} asked; tied values merged the others)"
    return {
        "partition": DEV, "column": column, "target": target, "unit": unit, "n_rows": len(values),
        "overall_mean": _mean(values[~np.isnan(values)]), "binned": bool(bins), "binning": binning,
        "groups": groups, "min_group_rows": MIN_GROUP_ROWS, "warnings": warnings, "max_groups": MAX_GROUPS,
        "n_groups": len(groups) + (folded - 1 if folded else 0), "other": other,
        "note": "Mean target by group on training rows: associations, not effects of the variable.",
        "question": f"Does the mean target differ across the groups of {column} by more than chance alone draws?",
        "null_band": _add_null_band(groups, masks, values),
    }
