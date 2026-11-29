"""Compute exploration values on projected cells of verified development rows."""

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

import numpy as np
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform
from scipy.stats import rankdata, skew

from hypotrail.core.canonical import sha256_hex
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK


Cell = float | int | str | None
Projection = Callable[[tuple[str, ...], tuple[str, ...]], Sequence[Mapping[str, Cell]]]
NUMERIC_TYPES = ("numeric", "integer")
SAMPLE_ROWS = 8
MIN_GROUP_ROWS = 30
MAX_GROUPS = 20
OTHER_GROUP = "(other values)"
MIN_PAIR_ROWS = 10
COLLINEARITY_LEVEL = 0.8


@dataclass(frozen=True)
class DevelopmentView:
    """A verified development population and a reader of precisely requested cells.

    The projection supplies one mapping per requested ID, in the same order.
    It must not decode columns or rows outside that projection.
    """

    ids: tuple[str, ...]
    folds: tuple[int, ...]
    read: Projection

    def __post_init__(self):
        if len(self.ids) != len(self.folds) or len(set(self.ids)) != len(self.ids):
            raise ValueError("Development rows and fold assignments must align.")


def sample_seed(workload_id: str, created: str, dataset_sha256: str) -> str:
    """Derive the old step-1 sample seed from the Workload and recorded Study stamp."""
    value = "\n".join(("hypotrail.sample/1", workload_id, created, dataset_sha256))
    return sha256_hex(value.encode())[:16]


def _source_line(key: str) -> tuple[int, int | str]:
    number = key.removeprefix("L")
    return (0, int(number)) if number.isascii() and number.isdigit() else (1, key)


def _project(source: DevelopmentView, ids: tuple[str, ...], columns: tuple[str, ...]) -> list[tuple]:
    rows = [tuple(row[name] for name in columns) for row in source.read(ids, columns)]
    if len(rows) != len(ids):
        raise ValueError("The development projection has the wrong number of rows.")
    return rows


def _plain(value: Cell) -> Cell:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _sample(source: DevelopmentView, columns: tuple[str, ...], seed: str) -> dict:
    ranked = sorted(source.ids, key=lambda key: (sha256_hex(f"{seed}\n{key}".encode()), key))
    ids = tuple(sorted(ranked[:SAMPLE_ROWS], key=_source_line))
    rows = _project(source, ids, columns)
    return {
        "columns": list(columns), "n_rows": len(ids), "seed": seed, "target_shown": bool(ids),
        "items": [
            {"row_key": key, "values": {name: _plain(value) for name, value in zip(columns, row, strict=True)}}
            for key, row in zip(ids, rows, strict=True)
        ],
    }


def _share(count: int, total: int) -> float | None:
    return count / total if total else None


def _quality(columns: Mapping, names: tuple[str, ...], rows: Sequence[tuple]) -> dict:
    total = len(rows)
    repeats = Counter(rows)
    patterns = Counter(tuple(name for name, value in zip(names, row, strict=True) if value is None) for row in rows)
    rows_with_missing = total - patterns.pop((), 0)
    co_missing = sorted(patterns.items(), key=lambda item: (-item[1], item[0]))[:10]
    missing, cardinality, ranges = [], [], []
    for index, name in enumerate(names):
        column = columns[name]
        kind = column["type"]
        ordinary = [row[index] for row in rows if row[index] is not None]
        count = total - len(ordinary)
        missing.append({"column": name, "n_missing": count, "share": _share(count, total)})
        if kind in NUMERIC_TYPES:
            array = np.array(ordinary, dtype=float)
            quantiles = {str(q): float(np.quantile(array, q)) if ordinary else None for q in (0.01, 0.5, 0.99)}
            skewness = float(skew(array, bias=False)) if len(ordinary) >= 3 and min(ordinary) < max(ordinary) else None
            declared = column.get("range")
            low, high = (declared.get("min"), declared.get("max")) if declared else (None, None)
            ranges.append({
                "column": name, "type": kind, "min": _plain(min(ordinary)) if ordinary else None,
                "max": _plain(max(ordinary)) if ordinary else None, "n_special": 0, "declared": declared,
                "n_below": int(np.count_nonzero(array < low)) if low is not None else None,
                "n_above": int(np.count_nonzero(array > high)) if high is not None else None,
                "quantiles": quantiles, "skewness": skewness if skewness is None or math.isfinite(skewness) else None,
            })
        else:
            counts = Counter(map(str, ordinary))
            rare = sorted(((value, count) for value, count in counts.items() if count < MIN_GROUP_ROWS), key=lambda item: (item[1], item[0]))
            cardinality.append({
                "column": name, "type": kind, "n_distinct": len(counts),
                "rare": [{"value": value, "n_rows": count} for value, count in rare],
                "rare_rows": MIN_GROUP_ROWS,
            })
    return {
        "partition": DEV, "n_rows": total, "n_columns": len(names), "target_read": False,
        "missing": missing, "n_rows_with_missing": rows_with_missing,
        "co_missing": [{"columns": list(pattern), "n_rows": count, "share": _share(count, total)} for pattern, count in co_missing],
        "duplicates": {
            "n_rows": sum(count - 1 for count in repeats.values()),
            "n_groups": sum(count > 1 for count in repeats.values()),
            "definition": "rows identical on every column except the target",
        },
        "cardinality": cardinality, "ranges": ranges,
        "question": "Are there missing cells, repeated rows, rare categories, or values outside their possible range in the development rows?",
        "note": "Structural reading of the development rows: the target is not read, and nothing here is a rate or an association. "
                "A range is checked only against a range the case declares.",
    }


def _bins(values: np.ndarray, edges: np.ndarray, total: int) -> list[dict]:
    size = len(edges) - 1
    positions = np.clip(np.searchsorted(edges, values, side="right") - 1, 0, size - 1)
    counts = np.bincount(positions, minlength=size)
    return [
        {
            "low": float(edges[index]), "high": float(edges[index + 1]), "n_rows": int(count),
            "share": _share(int(count), total), "closed": "both" if index == size - 1 else "left",
        }
        for index, count in enumerate(counts)
    ]


def _log_bins(values: np.ndarray, total: int) -> dict:
    if values.min() < 0:
        return {"zeros": None, "skewed": False, "log_bins": None}
    zero_count = int(np.count_nonzero(values == 0))
    zeros = {"n_rows": zero_count, "share": _share(zero_count, total)}
    positive = values[values > 0]
    q75 = float(np.quantile(values, 0.75))
    tail = q75 > 0 and values.max() >= 10 * q75
    if len(positive) < 2 or (zero_count / len(values) < 0.2 and not tail) or positive.min() == positive.max():
        return {"zeros": zeros, "skewed": False, "log_bins": None}
    low, high = float(positive.min()), float(positive.max())
    edges = [low]
    for power in range(math.floor(math.log10(low)), math.ceil(math.log10(high))):
        for factor in (1, 3):
            edge = factor * 10.0 ** power
            if low < edge < high and not math.isclose(edge, edges[-1]):
                edges.append(edge)
    edges.append(high)
    return {"zeros": zeros, "skewed": True, "log_bins": _bins(positive, np.array(edges), total)}


def _numeric_distribution(ordinary: Sequence[Cell], total: int) -> dict:
    values = np.array(ordinary, dtype=float)
    low, high = float(values.min()), float(values.max())
    q25, median, q75 = np.quantile(values, (0.25, 0.5, 0.75))
    return {
        "n": len(values), "min": low, "q25": float(q25), "median": float(median), "q75": float(q75),
        "max": high, "mean": float(values.mean()), "sd": float(values.std(ddof=1)), "n_bins": 10,
        "bin_width": (high - low) / 10, "bins": _bins(values, np.linspace(low, high, 11), total),
        **_log_bins(values, total),
    }


def _grouped_distribution(ordinary: Sequence[Cell], total: int, numeric: bool) -> tuple[list, int, dict | None]:
    counts = Counter(ordinary if numeric else map(str, ordinary))
    ranked = sorted(counts, key=lambda value: (-counts[value], value))
    kept, folded = ranked[:MAX_GROUPS], ranked[MAX_GROUPS:]
    if numeric:
        kept.sort()

    def group(value: Cell, count: int) -> dict:
        return {"value": _plain(value), "n_rows": count, "share": _share(count, total), "small_count": count < MIN_GROUP_ROWS}

    groups = [group(value, counts[value]) for value in kept]
    other = None
    if folded:
        count = sum(counts[value] for value in folded)
        groups.append(group(OTHER_GROUP, count))
        other = {"n_values": len(folded), "n_rows": count, "share": _share(count, total)}
    return groups, len(counts), other


def _distribution(name: str, column: Mapping, values: Sequence[Cell]) -> dict:
    total = len(values)
    ordinary = [value for value in values if value is not None]
    numeric = column["type"] in NUMERIC_TYPES
    summary, groups, n_groups, other, warnings = None, None, None, None, []
    if numeric and len(set(ordinary)) > 12:
        kind = "numeric"
        summary = _numeric_distribution(ordinary, total)
    else:
        kind = "discrete" if numeric else "categorical"
        groups, n_groups, other = _grouped_distribution(ordinary, total, numeric)
        if other:
            warnings.append(
                f"{name} has {n_groups} values: the {MAX_GROUPS} largest groups are shown and the other {other['n_values']} "
                f"values are grouped as {OTHER_GROUP!r} ({other['n_rows']} development rows)."
            )
    return {
        "partition": DEV, "column": name, "role": column["role"], "type": column["type"], "kind": kind,
        "n_rows": total, "n_missing": total - len(ordinary), "special_values": [], "numeric": summary,
        "groups": groups, "n_groups": n_groups, "max_groups": MAX_GROUPS, "other": other,
        "min_group_rows": MIN_GROUP_ROWS, "warnings": warnings,
        "question": f"How are the values of {name} distributed among the development rows?",
        "note": "Counts of development rows only. A distribution describes this sample; it is not a rate of the outcome and says nothing about causes.",
    }


def _spearman(left: Sequence[Cell], right: Sequence[Cell]) -> tuple[float | None, int]:
    pairs = [(a, b) for a, b in zip(left, right, strict=True) if a is not None and b is not None]
    size = len(pairs)
    if size < MIN_PAIR_ROWS:
        return None, size
    a, b = (rankdata(column) for column in zip(*pairs))
    if np.ptp(a) == 0 or np.ptp(b) == 0:
        return None, size
    return float(np.corrcoef(a, b)[0, 1]), size


def _category(value: Cell) -> str:
    return "(missing)" if value is None else str(value)


def _cramers_v(left: Sequence[Cell], right: Sequence[Cell]) -> tuple[float | None, int]:
    size = len(left)
    if size < MIN_PAIR_ROWS:
        return None, size
    a, b = tuple(map(_category, left)), tuple(map(_category, right))
    row_keys, column_keys = sorted(set(a)), sorted(set(b))
    r, k = len(row_keys), len(column_keys)
    if min(r, k) < 2:
        return None, size
    counts = Counter(zip(a, b, strict=True))
    table = np.array([[counts[(row, column)] for column in column_keys] for row in row_keys], dtype=float)
    expected = table.sum(axis=1, keepdims=True) * table.sum(axis=0, keepdims=True) / size
    phi = float(((table - expected) ** 2 / expected).sum()) / size
    corrected = max(0.0, phi - (k - 1) * (r - 1) / (size - 1))
    denominator = min(r - 1 - (r - 1)**2 / (size - 1), k - 1 - (k - 1)**2 / (size - 1))
    return (min(1.0, math.sqrt(corrected / denominator)) if denominator > 0 else None), size


def _eta(numeric: Sequence[Cell], categories: Sequence[Cell]) -> tuple[float | None, int]:
    pairs = [(value, _category(category)) for value, category in zip(numeric, categories, strict=True) if value is not None]
    size = len(pairs)
    if size < MIN_PAIR_ROWS:
        return None, size
    values, groups = zip(*pairs)
    ranks = rankdata(values)
    by_group = defaultdict(list)
    for group, rank in zip(groups, ranks, strict=True):
        by_group[group].append(rank)
    means = {group: np.mean(group_ranks) for group, group_ranks in by_group.items()}
    mean = ranks.mean()
    total = float(((ranks - mean) ** 2).sum())
    if total == 0 or len(means) < 2:
        return None, size
    between = math.fsum(float((means[group] - mean) ** 2) for group in groups)
    return min(1.0, math.sqrt(between / total)), size


def _correlation(columns: Mapping, names: tuple[str, ...], rows: Sequence[tuple]) -> dict:
    kinds = {name: "numeric" if columns[name]["type"] in NUMERIC_TYPES else "categorical" for name in names}
    series = {name: [row[index] for row in rows] for index, name in enumerate(names)}
    pairs = []
    distances = np.ones((len(names), len(names))) - np.eye(len(names))
    for (i, a), (j, b) in combinations(enumerate(names), 2):
        left, right = series[a], series[b]
        if kinds[a] == kinds[b] == "numeric":
            measure, (value, size) = "spearman", _spearman(left, right)
        elif kinds[a] == kinds[b] == "categorical":
            measure, (value, size) = "cramers_v", _cramers_v(left, right)
        else:
            measure, (value, size) = "eta", _eta(left, right) if kinds[a] == "numeric" else _eta(right, left)
        flagged = value is not None and abs(value) >= COLLINEARITY_LEVEL
        if value is not None:
            distances[i, j] = distances[j, i] = max(0.0, 1.0 - abs(value))
        pairs.append({"a": a, "b": b, "measure": measure, "value": value, "n_rows": size, "flag": flagged})
    flagged = sorted((pair for pair in pairs if pair["flag"]), key=lambda pair: (-abs(pair["value"]), pair["a"], pair["b"]))
    order = list(names) if len(names) < 3 else [
        names[index] for index in leaves_list(linkage(squareform(distances, checks=False), method="average"))
    ]
    return {
        "partition": DEV, "n_rows": len(rows), "target_read": False,
        "columns": [{"name": name, "kind": kinds[name]} for name in names], "order": order, "pairs": pairs,
        "flagged": [{key: pair[key] for key in ("a", "b", "measure", "value")} for pair in flagged],
        "n_flagged": len(flagged), "level": COLLINEARITY_LEVEL,
        "measures": {
            "spearman": "Spearman's rank correlation (two numeric features, signed)",
            "cramers_v": "Cramér's V, bias-corrected (two categorical features, unsigned)",
            "eta": "Correlation ratio of the ranks across the categories (a numeric and a categorical feature, unsigned)",
        },
        "question": "Do any two predictors carry nearly the same information in the development rows, so that a model would split its weight between them?",
        "note": "Structural reading of the development rows: the target is not read, so this is not a look at the outcome. "
                "An association between two predictors is not an effect on the outcome; a flagged pair only asks whether both are needed.",
    }


def compute(
    analysis: str, declaration: Mapping, source: DevelopmentView, *, column: str | None = None, seed: str | None = None,
) -> dict:
    """Return values, count of projected rows, and whether the projection included the target."""
    if column is not None and analysis != "distribution":
        raise ValueError("Only distribution takes a column.")
    if analysis == "split":
        counts = Counter(source.folds)
        values = {
            "n_rows": len(source.ids), "folds": len(counts),
            "fold_rows": [{"fold": fold, "n_rows": count} for fold, count in sorted(counts.items())],
            "public_check_rows": declaration["memberships"][PUBLIC_CHECK],
        }
        return {"values": values, "rows_read": 0, "reads_target": False}

    columns = declaration["columns"]
    target = declaration["target_column"]
    structural = tuple(name for name, metadata in columns.items() if name != target and metadata["role"] != "target")
    if analysis == "data_card":
        if not seed:
            raise ValueError("The data card requires the declared sample seed.")
        sample = _sample(source, (target, *structural), seed)
        return {"values": {"rows": sample}, "rows_read": sample["n_rows"], "reads_target": sample["target_shown"]}
    if analysis == "quality":
        rows = _project(source, source.ids, structural)
        values = _quality(columns, structural, rows)
    elif analysis == "distribution":
        if column not in structural or columns[column]["role"] not in ("feature", "time"):
            raise ValueError("Distribution requires a feature or time column.")
        rows = _project(source, source.ids, (column,))
        values = _distribution(column, columns[column], [row[0] for row in rows])
    elif analysis == "correlation":
        features = tuple(name for name in structural if columns[name]["role"] == "feature")
        rows = _project(source, source.ids, features)
        values = _correlation(columns, features, rows)
    else:
        raise ValueError("Unknown exploration analysis.")
    return {"values": values, "rows_read": len(rows), "reads_target": False}
