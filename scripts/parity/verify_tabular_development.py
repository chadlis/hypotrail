"""Attest a pinned development-only export before handing it to an offline worker."""

import csv
import hashlib
import io
import math


def _records(raw):
    return csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)


def _require(condition):
    if not condition:
        raise ValueError("Development export verification failed")


def verify_development(assignment, export, *, assignment_sha256, export_sha256, columns):
    """Match exact development IDs and folds and return aggregate counts.

    The export pin comes from the trusted producer of the development input.
    Matching the assignment alone cannot attest the provenance of its values.
    """
    _require(hashlib.sha256(assignment).hexdigest() == assignment_sha256)
    _require(hashlib.sha256(export).hexdigest() == export_sha256)
    try:
        members = _records(assignment)
        _require(next(members, None) == ["row_id", "partition", "fold"])
        seen = set()
        expected = {}
        for member in members:
            _require(len(member) == 3)
            row_id, partition, fold = member
            _require(row_id and row_id not in seen)
            seen.add(row_id)
            if partition == "dev":
                _require(fold.isascii() and fold.isdecimal() and int(fold) > 0 and str(int(fold)) == fold)
                expected[row_id] = fold
            else:
                _require(partition == "public_check" and not fold)

        exported = _records(export)
        header = next(exported, [])
        columns = set(columns)
        _require(header[:2] == ["row_id", "fold"] and set(header[2:]) == columns and len(header) == len(columns) + 2)
        actual = {}
        for row in exported:
            _require(len(row) == len(header))
            row_id, fold = row[:2]
            _require(row_id in expected and row_id not in actual and expected[row_id] == fold)
            actual[row_id] = fold
        _require(expected and actual == expected)
    except (csv.Error, ValueError):
        raise ValueError("Development export verification failed") from None

    return {"development_rows": len(actual), "folds": len(set(actual.values()))}


def replay_development(command, study, *, rows, unit):
    """Exercise the exact candidate's writers and keep only bounded aggregates."""
    summary = {"development_rows": rows}
    configurations = ("mean_baseline", "linear")
    observations = {}
    for index, configuration in enumerate(configurations):
        result = command(
            "run", "ml", "--study", study, "--config", configuration, "--partition", "dev",
            "--request-id", f"parity-{configuration}", "--read-sequence", str(2 + 2 * index),
        )
        attempt = result["attempt"]
        identifier = result["observation_set_id"]
        effective = attempt["effective_config"]
        _require(result["ok"] is True and result["replayed"] is False and isinstance(identifier, str) and identifier)
        _require(identifier not in observations.values() and effective["partition"] == "dev")
        _require(effective["configuration"]["id"] == configuration)
        _require(attempt["item_counts"] == {"produced": rows, "failed": 0, "missing": 0})
        observations[configuration] = identifier

    names = {"mae", "rmse", "mean_residual"}
    for index, (configuration, identifier) in enumerate(observations.items()):
        result = command(
            "assess", "--study", study, "--observations", identifier, "--scorer", "regression_mae_v1",
            "--references", "tabular_dev", "--read-sequence", str(6 + 2 * index),
        )
        assessment = result["assessment"]
        _require(result["ok"] is True and assessment["observation_set_id"] == identifier)
        _require(assessment["counts"]["scored"] == rows)
        metrics = assessment["metrics"]
        _require(len(metrics) == len(names) and {metric["id"] for metric in metrics} == names)
        values = {}
        for metric in metrics:
            value = metric["value"]
            _require(metric["unit"] == unit and metric["status"] == "scored" and metric["denominator"] == rows)
            _require(type(value) in (float, int) and math.isfinite(value))
            values[metric["id"]] = value
        summary[configuration] = values
    return summary


def match_reference(summary, expected):
    """Check the pinned MAEs and return only aggregate values at reference precision."""
    names = ("mean_baseline", "linear")
    _require(set(expected) == set(names))
    for name in names:
        _require(math.isclose(summary[name]["mae"], float(expected[name]), abs_tol=1e-9, rel_tol=0))
    actual = {name: f"{summary[name]['mae']:.2f}" for name in names}
    return {"development_rows": summary["development_rows"], **actual}
