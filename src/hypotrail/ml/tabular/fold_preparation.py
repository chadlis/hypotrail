"""Prepare normalized tabular inputs with parameters learnt on one training fold."""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence

import numpy as np


Cell = float | int | str | None


def prepare_fold(
    training: Sequence[Mapping[str, Cell]],
    evaluation: Sequence[Mapping[str, Cell]],
    features: Mapping[str, str],
    preprocessing: Mapping | None,
    *,
    special_missing: Collection[str] = (),
) -> tuple[list[dict[str, Cell]], list[dict[str, Cell]], dict | None]:
    """Apply a typed preparation after the fixed special-value design, before imputation.

    Both inputs already hold their fixed indicators. The evaluation rows supply values
    to transform, while only the training rows supply indicator, grouping and cap rules.
    """
    train = [dict(row) for row in training]
    validation = [dict(row) for row in evaluation]
    if preprocessing is None:
        return train, validation, None

    missing = preprocessing["missing"]
    rare = preprocessing["rare_category_min_rows"]
    caps = preprocessing["caps"]
    logs = preprocessing["log_transform"]
    named = set(caps) | set(logs)
    if isinstance(missing, Mapping):
        named.update(missing)
    if isinstance(rare, Mapping):
        named.update(rare)
    fitted = {
        "missing_indicators": [], "rare_categories": {}, "caps": {}, "log_transform": [],
        "ignored": sorted(named - features.keys()),
    }
    rows = [*train, *validation]

    for column in features:
        strategy = missing.get(column, "none") if isinstance(missing, Mapping) else missing
        if strategy == "indicator" and column not in special_missing and any(row[column] is None for row in train):
            indicator = f"{column}=(missing)"
            for row in rows:
                row[indicator] = int(row[column] is None)
            fitted["missing_indicators"].append(indicator)

    for column, kind in features.items():
        threshold = rare.get(column, 0) if isinstance(rare, Mapping) else rare
        if not threshold or kind in ("numeric", "integer"):
            continue
        counts = Counter(str(row[column]) for row in train if row[column] is not None)
        kept = {value for value, count in counts.items() if count >= threshold}
        folded = sorted(counts.keys() - kept)
        if not folded and all(row[column] is None or str(row[column]) in kept for row in validation):
            continue
        for row in rows:
            if row[column] is not None:
                value = str(row[column])
                row[column] = value if value in kept else "(rare)"
        fitted["rare_categories"][column] = {"kept": len(kept), "folded": folded}

    for column, quantiles in sorted(caps.items()):
        if column not in features:
            continue
        observed = [row[column] for row in train if row[column] is not None]
        bounds = np.quantile(observed, quantiles).tolist() if observed else [None, None]
        low, high = bounds
        if low is not None:
            for row in rows:
                if row[column] is not None:
                    row[column] = min(high, max(low, row[column]))
        fitted["caps"][column] = bounds

    for column in logs:
        if column not in features:
            continue
        for row in rows:
            value = row[column]
            if value is not None:
                row[column] = float(np.sign(value) * np.log1p(abs(value)))
        fitted["log_transform"].append(column)

    return train, validation, fitted
