"""Record exploration analyses on projected cells of verified development rows."""

import math
import os
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import numpy as np

from hypotrail.core import artifacts, canonical, explorations, requests, revisions, study_write, write_journal
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.profile import LEVEL, associate, clustering_order
from hypotrail.ml.tabular import development, target_exploration
from hypotrail.ml.tabular.exploration_records import record_path
from hypotrail.ml.tabular.preparation_rules import EXTREME_TAIL_QUANTILE, EXTREME_TAIL_RATIO, MISSING_MIN_SHARE, SKEW_LOG_MIN
from hypotrail.ml.tabular.study import SAMPLING_ROLE, split_order_column


Cell = float | int | str | None
Projection = Callable[[tuple[str, ...], tuple[str, ...]], Sequence[Mapping[str, Cell]]]
NUMERIC_TYPES = ("numeric", "integer")
SAMPLE_ROWS = 8
MIN_GROUP_ROWS = target_exploration.MIN_GROUP_ROWS
MAX_GROUPS = target_exploration.MAX_GROUPS
OTHER_GROUP = target_exploration.OTHER_GROUP
TARGET_ANALYSES = ("target_summary", "special_values", "mean_by")
COLUMN_ANALYSES = ("distribution", "mean_by")
ANALYSES = ("data_card", "split", "quality", "distribution", "correlation", *TARGET_ANALYSES)
MEDIA_TYPE = "application/json"
_WORDED_KEYS = {"question", "note", "warnings", "binning", "text"}


@dataclass(frozen=True)
class DevelopmentView:
    """A verified development population and a reader of precisely requested cells.

    The projection supplies one mapping per requested ID, in the same order.
    It must not decode columns or rows outside that projection.
    """

    ids: tuple[str, ...]
    folds: tuple[int, ...]
    read: Projection | None = None

    def __post_init__(self):
        if len(self.ids) != len(self.folds) or len(set(self.ids)) != len(self.ids):
            raise ValueError("Development rows and fold assignments must align.")


def sample_seed(dataset_id: str, created: str, dataset_sha256: str) -> str:
    """Derive the old step-1 sample seed from the dataset and recorded Study stamp."""
    value = "\n".join(("hypotrail.sample/1", dataset_id, created, dataset_sha256))
    return canonical.sha256_hex(value.encode())[:16]


def _source_line(key: str) -> tuple[int, int | str]:
    number = key.removeprefix("L")
    return (0, int(number)) if number.isascii() and number.isdigit() else (1, key)


def _project(source: DevelopmentView, ids: tuple[str, ...], columns: tuple[str, ...]) -> list[tuple]:
    if source.read is None:
        raise ValueError("This analysis requires projected development cells.")
    rows = [tuple(row[name] for name in columns) for row in source.read(ids, columns)]
    if len(rows) != len(ids):
        raise ValueError("The development projection has the wrong number of rows.")
    return rows


def _plain(value: Cell) -> Cell:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _sample(source: DevelopmentView, columns: tuple[str, ...], seed: str) -> dict:
    ranked = sorted(source.ids, key=lambda key: (canonical.sha256_hex(f"{seed}\n{key}".encode()), key))
    ids = tuple(sorted(ranked[:SAMPLE_ROWS], key=_source_line))
    rows = _project(source, ids, columns)
    return {
        "columns": list(columns), "n_rows": len(ids), "seed": seed, "target_shown": bool(ids),
        "items": [
            {"row_key": key, "values": {name: _plain(value) for name, value in zip(columns, row, strict=True)}}
            for key, row in zip(ids, rows, strict=True)
        ],
    }


def _structure(columns: Mapping, names: tuple[str, ...], rows: Sequence[tuple]) -> dict:
    """The old card's `data_structure`: each group column's distinct values and the rows sharing theirs with another row,
    and the duplicates counted as the Quality look counts them, on every column but the target, and on the features."""
    features = [index for index, name in enumerate(names) if columns[name]["role"] == "feature"]
    groups = []
    for index, name in enumerate(names):
        if columns[name]["role"] == "group_id":
            counts = Counter(row[index] for row in rows if row[index] is not None)
            groups.append({"column": name, "groups": len(counts),
                           "rows_in_repeated_groups": sum(count for count in counts.values() if count > 1)})

    def repeats(keys) -> int:
        return sum(count - 1 for count in Counter(keys).values())

    return {
        "duplicates": {"rows": repeats(rows), "identical_feature_rows": repeats(tuple(row[i] for i in features) for row in rows)},
        "groups": groups,
    }


def _special_rows(columns: Mapping, names: tuple[str, ...], ids: Sequence[str], rows: Sequence[tuple]) -> dict:
    """The old card's rows that hold a declared special value, in source order. A declared special value is read as a
    missing cell, so the cell shows the declared value again."""
    markers = {name: columns[name]["special_missing"]["value"] for name in names if "special_missing" in columns[name]}
    items = [
        {"row_key": key, "values": {name: markers[name] if name in markers and value is None else _plain(value)
                                    for name, value in zip(names, row, strict=True)}}
        for key, row in sorted(zip(ids, rows, strict=True), key=lambda pair: _source_line(pair[0]))
        if any(value is None and name in markers for name, value in zip(names, row, strict=True))
    ]
    return {"columns": list(names), "n_rows": len(items), "items": items}


def _share(count: int, total: int) -> float | None:
    return count / total if total else None


def _skewness(values: np.ndarray) -> float | None:
    size = len(values)
    if size < 3 or values.min() == values.max():
        return None
    centered = values - values.mean()
    variance = float(np.mean(centered**2))
    if variance <= 0:
        return None
    skewness = math.sqrt(size * (size - 1)) / (size - 2) * float(np.mean(centered**3)) / variance**1.5
    return skewness if math.isfinite(skewness) else None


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
            quantiles = {
                str(q): float(np.quantile(array, q)) if ordinary else None
                for q in (0.01, 0.5, EXTREME_TAIL_QUANTILE)
            }
            tail_quantile = quantiles[str(EXTREME_TAIL_QUANTILE)]
            tail_bound = EXTREME_TAIL_RATIO * tail_quantile if tail_quantile is not None and tail_quantile > 0 else None
            declared = column.get("range")
            low, high = (declared.get("min"), declared.get("max")) if declared else (None, None)
            below = int(np.count_nonzero(array < low)) if low is not None else None
            above = int(np.count_nonzero(array > high)) if high is not None else None
            ranges.append({
                "column": name, "type": kind, "min": _plain(min(ordinary)) if ordinary else None,
                "max": _plain(max(ordinary)) if ordinary else None,
                "n_special": count if "special_missing" in column else 0, "declared": declared,
                "n_below": below, "n_above": above,
                "n_outside": (below or 0) + (above or 0) if declared is not None else None,
                "quantiles": quantiles, "skewness": _skewness(array),
                "extreme_tail_bound": tail_bound,
            })
        else:
            counts = Counter(map(str, ordinary))
            rare = sorted(((value, count) for value, count in counts.items() if count < MIN_GROUP_ROWS), key=lambda item: (item[1], item[0]))
            cardinality.append({
                "column": name, "type": kind, "n_distinct": len(counts),
                "rare": [{"value": value, "n_rows": count} for value, count in rare],
                "rare_rows": MIN_GROUP_ROWS, "n_rare": len(rare),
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
        "preparation_rules": {
            "missing_min_share": MISSING_MIN_SHARE,
            "skew_log_min": SKEW_LOG_MIN,
            "extreme_tail_ratio": EXTREME_TAIL_RATIO,
            "extreme_tail_quantile": EXTREME_TAIL_QUANTILE,
        },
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
    if numeric and len(set(ordinary)) > target_exploration.MAX_DISTINCT_BEFORE_BINNING:
        kind = "numeric"
        summary = _numeric_distribution(ordinary, total)
    else:
        kind = "discrete" if numeric else "categorical"
        groups, n_groups, other = _grouped_distribution(ordinary, total, numeric)
        if other:
            warnings.append(
                f"{name} has {n_groups} values: the {MAX_GROUPS} largest groups are shown and the other {other['n_values']} "
                f"values are grouped as {OTHER_GROUP!r} ({other['n_rows']} training rows)."
            )
    missing = total - len(ordinary)
    marker = column.get("special_missing")
    specials = [] if marker is None else [{
        "value": marker["value"], "meaning": marker["meaning"], "n_rows": missing, "share": _share(missing, total),
    }]
    return {
        "partition": DEV, "column": name, "role": column["role"], "type": column["type"], "kind": kind,
        "n_rows": total, "n_missing": missing if marker is None else 0, "special_values": specials, "numeric": summary,
        "groups": groups, "n_groups": n_groups, "max_groups": MAX_GROUPS, "other": other,
        "min_group_rows": MIN_GROUP_ROWS, "warnings": warnings,
        "question": f"How are the values of {name} distributed among the training rows?",
        "note": "Counts of training rows only. A distribution describes this sample; it is not a rate of the outcome and says nothing about causes.",
    }


def _category(value: Cell) -> str:
    return "(missing)" if value is None else str(value)


def _correlation(columns: Mapping, names: tuple[str, ...], rows: Sequence[tuple]) -> dict:
    kinds = {name: "numeric" if columns[name]["type"] in NUMERIC_TYPES else "categorical" for name in names}
    series = {
        name: [_category(row[index]) if kinds[name] == "categorical" else row[index] for row in rows]
        for index, name in enumerate(names)
    }
    pairs, strengths = [], {}
    for a, b in combinations(names, 2):
        aligned = [(left, right) for left, right in zip(series[a], series[b], strict=True) if left is not None and right is not None]
        left, right = map(list, zip(*aligned)) if aligned else ([], [])
        measure, value, _ = associate(kinds[a], left, kinds[b], right)
        strengths[a, b] = value
        flag = value is not None and abs(value) >= LEVEL
        pairs.append({"a": a, "b": b, "measure": measure, "value": value, "n_rows": len(aligned), "flag": flag})
    flagged = sorted((pair for pair in pairs if pair["flag"]), key=lambda pair: (-abs(pair["value"]), pair["a"], pair["b"]))
    return {
        "partition": DEV, "n_rows": len(rows), "target_read": False,
        "columns": [{"name": name, "kind": kinds[name]} for name in names],
        "order": clustering_order(list(names), strengths), "pairs": pairs,
        "flagged": [{key: pair[key] for key in ("a", "b", "measure", "value")} for pair in flagged],
        "n_flagged": len(flagged), "level": LEVEL,
        "measures": {
            "spearman": "Spearman's rank correlation (two numeric features, signed)",
            "cramers_v": "Cramér's V, bias-corrected (two categorical features, unsigned)",
            "eta": "Correlation ratio of the ranks across the categories (a numeric and a categorical feature, unsigned)",
        },
        "question": "Do any two predictors carry nearly the same information in the development rows, so that a model would split its weight between them?",
        "note": "Structural reading of the development rows: the target is not read, so this is not a look at the outcome. "
                "An association between two predictors is not an effect on the outcome; a flagged pair only asks whether both are needed.",
    }


def _split(declaration: Mapping, source: DevelopmentView) -> dict:
    counts = Counter(source.folds)
    values = {
        "n_rows": len(source.ids), "folds": len(counts),
        "fold_rows": [{"fold": fold, "n_rows": count} for fold, count in sorted(counts.items())],
        "public_check_rows": declaration["memberships"][PUBLIC_CHECK],
    }
    column = declaration.get("split_order_column")
    if column is None:
        return {"values": values, "rows_read": 0, "reads_target": False}

    times = _project(source, source.ids, (column,))
    by_fold = {fold: [] for fold in counts}
    for fold, (value,) in zip(source.folds, times, strict=True):
        if value is None:
            raise IntegrityError("DATA_INTEGRITY", "The ordered split requires a time value for every development row.", stage="integrity")
        by_fold[fold].append(value)
    values["order_column"] = column
    values["fold_ranges"] = [
        {"fold": fold, "min": min(members), "max": max(members)} for fold, members in sorted(by_fold.items())
    ]
    return {"values": values, "rows_read": len(times), "reads_target": False}


def _is_feature_or_time(declaration: Mapping, column: str | None) -> bool:
    return column != declaration["target_column"] and declaration["columns"].get(column, {}).get("role") in ("feature", "time")


def _development_words(value, key: str | None = None):
    """Use the cross-validation wording from eda.py at 4ef4925 on rendered copy fields."""
    if isinstance(value, str):
        if key in _WORDED_KEYS:
            return value.replace("the training rows", "the development rows").replace("training rows", "development rows")
        return value
    if isinstance(value, dict):
        return {name: _development_words(part, name if name in _WORDED_KEYS else key) for name, part in value.items()}
    if isinstance(value, list):
        return [_development_words(part, key) for part in value]
    return value


def _target_values(analysis: str, declaration: Mapping, source: DevelopmentView, column: str | None) -> dict:
    target, unit, columns = declaration["target_column"], declaration["target_unit"], declaration["columns"]
    markers = {}
    extras = ()
    if analysis == "special_values":
        markers = {name: fields["special_missing"] for name, fields in columns.items()
                   if name != target and fields["role"] == "feature" and "special_missing" in fields}
        extras = tuple(markers)
    elif analysis == "mean_by":
        extras = (column,)
    rows = _project(source, source.ids, (target, *extras))
    values = np.array([row[0] for row in rows], dtype=float)
    if analysis == "target_summary":
        result = target_exploration.target_summary(target, unit, values)
    elif analysis == "special_values":
        result = target_exploration.special_values(target, unit, values, markers, [row[1:] for row in rows])
    else:
        result = target_exploration.mean_by(target, unit, values, column, columns[column], [row[1] for row in rows])
    return {"values": _development_words(result), "rows_read": len(rows), "reads_target": True}


def compute(
    analysis: str, declaration: Mapping, source: DevelopmentView, *, column: str | None = None, seed: str | None = None,
) -> dict:
    """Return values, count of projected rows, and whether the projection included the target."""
    if column is not None and analysis not in COLUMN_ANALYSES:
        raise ValueError("Only distribution and mean_by take a column.")
    if analysis == "split":
        return _split(declaration, source)
    if analysis in COLUMN_ANALYSES and not _is_feature_or_time(declaration, column):
        raise ValueError("The analysis requires a feature or time column.")
    if analysis in TARGET_ANALYSES:
        return _target_values(analysis, declaration, source, column)

    columns = declaration["columns"]
    target = declaration["target_column"]
    structural = tuple(name for name, metadata in columns.items() if name != target and metadata["role"] != "target")
    if analysis == "data_card":
        if not seed:
            raise ValueError("The data card requires the declared sample seed.")
        sample = _sample(source, (target, *structural), seed)
        # `rows_read` stays the look's rows: the structure and the special rows read every development row, but not
        # their target.
        rows = _project(source, source.ids, structural)
        structure = _structure(columns, structural, rows)
        special = _special_rows(columns, structural, source.ids, rows)
        return {"values": {"rows": sample, "structure": structure, "special_rows": special}, "rows_read": sample["n_rows"],
                "reads_target": sample["target_shown"]}
    if analysis == "quality":
        rows = _project(source, source.ids, structural)
        values = _quality(columns, structural, rows)
    elif analysis == "distribution":
        rows = _project(source, source.ids, (column,))
        values = _distribution(column, columns[column], [row[0] for row in rows])
    elif analysis == "correlation":
        features = tuple(name for name in structural if columns[name]["role"] == "feature")
        rows = _project(source, source.ids, features)
        values = _correlation(columns, features, rows)
    else:
        raise ValueError("Unknown exploration analysis.")
    return {"values": values, "rows_read": len(rows), "reads_target": False}


def _sampling(study: Path, spec: dict, declaration: dict) -> dict:
    ref = next((entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == SAMPLING_ROLE), None)
    if ref is None:
        return {"created_at": spec["study_id"], "columns": list(declaration["columns"])}
    return canonical.loads(artifacts.read_verified(study, ref))


def _receipt(identifier: str, record: dict, ref: dict) -> dict:
    return {
        "exploration_id": identifier, "artifact": ref,
        **{key: record[key] for key in ("analysis", "column", "rows_read", "reads_target")},
    }


def _replay(study: Path, identifier: str, request_id: str, identity: dict) -> dict:
    problem = IntegrityError("ARTIFACT_INTEGRITY", "The recorded exploration could not be verified.", stage="artifact")
    entries = write_journal.entries(study)
    matches = [write for write in explorations.completed_writes(entries, require_exact_marks=True) if write.request == request_id]
    if len(matches) != 1 or matches[0].identifier != identifier:
        raise problem
    write, = matches
    if write.reads_target is not None:
        completed = sum(
            1 for entry in entries
            if entry["command"] == study_write.EXPLORE and entry["request_id"] == request_id
            and entry.get("outcome") == write_journal.COMPLETED
        )
        if completed != 1:
            raise problem
    specs = {spec["revision"]: spec for spec in revisions.revision_specs(study)}
    header = explorations.read_header(study, write, specs, expected_target=write.reads_target is True)
    if header is None and write.reads_target is None:
        header = explorations.read_header(study, write, specs, expected_target=True)
    if header is None:
        raise problem

    metadata = header.metadata
    requested_pin = os.environ.get(development.PIN_ENV) if metadata["development_sha256"] is not None else None
    differs = [key for key, value in identity.items() if metadata[key] != value]
    if requested_pin and metadata["development_sha256"] != requested_pin:
        differs.append("development_sha256")
    if differs:
        raise requests.conflict_with_an_exploration(request_id, identifier, differs)

    reads_target = identity["analysis"] in ("data_card", *TARGET_ANALYSES)
    if metadata["reads_target"] != reads_target or (evidence := explorations.verify_body(header)) is None:
        raise problem
    try:
        record = canonical.loads(evidence.data)
    except InvalidInputError:
        raise problem from None
    if not isinstance(record.get("values"), dict) or canonical.dumps(record) != evidence.data:
        raise problem
    ref = artifacts.ref_of_bytes(record_path(identifier), evidence.data, media_type=MEDIA_TYPE, role=study_write.EXPLORATION)
    return _receipt(identifier, record, ref)


def _explore_locked(study: Path, write: study_write.Write, analysis: str, column: str | None, request_id: str) -> tuple[dict, bool]:
    spec = layout.read_spec(study)
    workload_ref = layout.tabular_workload_ref(spec)
    if workload_ref is None:
        raise InvalidInputError("UNSUPPORTED_CAPABILITY", "This Study's Track does not support tabular exploration.", stage="study")
    identity = {"study_revision": spec["revision"], "analysis": analysis, "column": column}
    recorded = write.replay_record(lambda identifier: _replay(study, identifier, request_id, identity))
    if recorded is not None:
        return recorded, True

    declaration = canonical.loads(artifacts.read_verified(study, workload_ref))
    if analysis in COLUMN_ANALYSES and not _is_feature_or_time(declaration, column):
        message = "Distribution requires a feature or time column." if analysis == "distribution" else "Target means require a feature or time column."
        raise study_write.invalid_arguments(message, study_write.EXPLORE)
    digest, seed = None, None
    if analysis == "split" and split_order_column(declaration) is None:
        expected, population = development.assignments(study, spec)
        source = DevelopmentView(tuple(expected), tuple(int(value) for value in expected.values()))
    else:
        if analysis != "split":
            sampling = _sampling(study, spec, declaration)
            declaration["columns"] = {name: declaration["columns"][name] for name in sampling["columns"]}
        export = development.project(study, spec, declaration)
        digest, population = export.digest, export.population
        source = DevelopmentView(export.ids, export.folds, export.cells)
        if analysis == "data_card":
            dataset = declaration["data_source"]
            seed = sample_seed(dataset["dataset_id"], sampling["created_at"], dataset["sha256"])
    record = {
        **identity, "partition": DEV, "request_id": request_id, "development_sha256": digest,
        "membership_sha256": population["sha256"], **compute(analysis, declaration, source, column=column, seed=seed),
    }
    identifier = f"exploration-{canonical.digest(record)}"
    write.begin()
    ref = artifacts.publish_record(study, record_path(identifier), record, role=study_write.EXPLORATION)
    write.wrote(study_write.EXPLORATION, identifier)
    if record["reads_target"]:
        write.wrote(study_write.TARGET_LOOK, identifier)
    else:
        write.wrote(study_write.EXPLORATION_WITHOUT_TARGET, identifier)
    return _receipt(identifier, record, ref), False


def explore(study: Path, analysis: str, column: str | None, *, read_sequence: int, request_id: str) -> tuple[dict, bool]:
    """Record an analysis under the ordinary Study writer lock and return its receipt."""
    study_write.check_arguments(study_write.EXPLORE, read_sequence, request_id)
    if read_sequence is None:
        raise study_write.invalid_arguments("Give --read-sequence for an exploration.", study_write.EXPLORE)
    if analysis not in ANALYSES:
        raise study_write.invalid_arguments("Give a declared exploration analysis.", study_write.EXPLORE)
    if (column is not None) != (analysis in COLUMN_ANALYSES):
        raise study_write.invalid_arguments("Give --column for distribution or mean_by only.", study_write.EXPLORE)
    layout.read_spec(study)
    with study_write.locked(study, study_write.EXPLORE, request_id, read_sequence=read_sequence) as write:
        return _explore_locked(study, write, analysis, column, request_id)
