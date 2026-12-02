"""Compare saved out-of-fold Assessments and derive the fold selection figures."""

import math
import statistics
import uuid
from collections.abc import Sequence
from pathlib import Path

from hypotrail.core import artifacts, canonical, comparison, evaluator, exposure, revisions
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.assess import csv_rows, per_item_csv
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import final_test, intervals
from hypotrail.ml.tabular.assess import development_sources, development_values, final_sources, regression_metrics


CONTROL = "control"
CANDIDATE = "candidate"


def _invalid_comparison() -> IntegrityError:
    return IntegrityError(
        "DATA_INTEGRITY", "The Comparison requires current matched development Assessments.",
        stage=comparison.STAGE,
    )


def _found(study: Path, assessment_id: str) -> tuple[dict, dict, dict]:
    assessment = layout.find_assessment(study, assessment_id)
    if assessment is None:
        raise InvalidInputError("ASSESSMENT_NOT_FOUND", "The Study keeps no Assessment with that ID.", stage=comparison.STAGE)
    found = layout.find_observation_set(study, assessment["observation_set_id"])
    if found is None:
        raise InvalidInputError(
            "OBSERVATION_SET_NOT_FOUND", "The Study keeps no Observation set with that ID.", stage=comparison.STAGE,
        )
    return assessment, *found


def _on_final_test(study: Path, assessment_id: str) -> bool:
    _, observation, manifest = _found(study, assessment_id)
    return PUBLIC_CHECK in (observation["provenance"].get("partition"), manifest["effective_config"].get("partition"))


def _side(study: Path, spec: dict, assessment_id: str, *, final: bool = False) -> dict:
    assessment, observation, manifest = _found(study, assessment_id)
    if final:
        references = final_sources(spec, observation, manifest, stage=comparison.STAGE)
        population = observation["population_ref"]
    else:
        references, population = development_sources(spec, observation, manifest, stage=comparison.STAGE)
    configuration = manifest["effective_config"]
    declared = configuration.get("configuration")
    name = declared.get("id") if isinstance(declared, dict) else None
    datasets = configuration.get("input_digests", {})
    if (
        assessment["assessment_id"] != assessment_id or assessment["references_ref"] != references
        or assessment.get("study_revision") != revisions.identity(spec) or observation["mode"] != MODE
        or manifest["operation"] != "execute" or manifest["technical_status"] != "completed"
        or manifest["effective_config_digest"] != canonical.digest(configuration)
        or layout.tabular_workload_ref(spec) not in manifest["input_refs"]
        or configuration.get("protocol", {}).get("protocol_digest") != spec["protocol_digest"]
        or configuration.get("bounds") != (final_test.BOUNDS if final else {"fit_partition": DEV, "validation": "out_of_fold"})
        or not isinstance(name, str) or not name or name != observation["provenance"].get("configuration")
        or not isinstance(datasets.get("dataset"), str) or len(datasets["dataset"]) != 64
    ):
        raise _invalid_comparison()
    per_item_ref = assessment["per_item_ref"]
    if (
        per_item_ref["path"] != f"{layout.ASSESSMENTS_DIR}/{assessment_id}/per_item.csv"
        or per_item_ref["role"] != "per_item" or per_item_ref["media_type"] != "text/csv"
    ):
        raise _invalid_comparison()
    counts = assessment["counts"]
    size = counts["expected"]
    metrics = assessment["metrics"]
    if (
        size < 1 or any(counts[key] != size for key in ("attempted", "produced", "scored"))
        or counts["unscored"] != 0 or counts["errored"] != 0
        or counts["correct"] is not None or counts["incorrect"] is not None
        or not metrics or metrics[0]["id"] not in intervals.METRICS
        or any(metric["status"] != "scored" or metric["denominator"] != size for metric in metrics)
    ):
        raise _invalid_comparison()
    for ref in (per_item_ref, references, observation["normalized_ref"], *observation["raw_refs"]):
        try:
            location = artifacts.resolve(study, ref["path"])
            if location.resolve() != location:
                raise _invalid_comparison()
        except (OSError, RuntimeError):
            raise _invalid_comparison() from None
    return {
        "assessment": assessment, "observation": observation, "manifest": manifest, "references": references,
        "population": population, "dataset": datasets["dataset"], "configuration": name, "metric": metrics[0],
    }


def _checked_pair(study: Path, spec: dict, control_id: str, candidate_id: str, *, final: bool = False) -> tuple[dict, dict, list]:
    control, candidate = (_side(study, spec, assessment_id, final=final) for assessment_id in (control_id, candidate_id))
    if control["population"] != candidate["population"] or control["dataset"] != candidate["dataset"]:
        raise _invalid_comparison()
    checks = [{"check": "population", "passed": True, "reason": None}]
    comparison.check_assessments(control, candidate, checks)
    if control["metric"]["id"] != candidate["metric"]["id"]:
        raise _invalid_comparison()
    return control, candidate, checks


def _check_sizes(size: int, *sides: dict) -> None:
    if any(side["assessment"]["counts"]["expected"] != size for side in sides):
        raise _invalid_comparison()


def _points(study: Path, side: dict, expected: Sequence[str]) -> tuple[dict, dict]:
    recorded = artifacts.read_verified(study, side["assessment"]["per_item_ref"])
    targets, predictions = development_values(study, side["observation"], side["references"], expected, stage=comparison.STAGE)
    # The native Assessment uses canonical Item order, independent of fit order.
    canonical_scores = per_item_csv(
        (row, "produced", "scored", abs(targets[row] - predictions[row]), None)
        for row in sorted(expected)
    )
    if recorded != canonical_scores:
        raise _invalid_comparison()
    return targets, predictions


def _bootstrap(control: dict, candidate: dict, targets: dict, predictions: dict, resampling: dict) -> dict:
    try:
        report = intervals.paired_bootstrap(
            targets, predictions, resampling["replicates"], resampling["seed"], level=resampling["level"],
        )
    except ValueError:
        raise _invalid_comparison() from None
    models = {
        role: {
            "configuration": side["configuration"], "intervals": report["intervals"][role],
            **{metric: report["models"][role][metric] for metric in (*intervals.METRICS, "mean_residual")},
        }
        for role, side in ((CONTROL, control), (CANDIDATE, candidate))
    }
    return {
        "method": report["method"], "replicates": report["replicates"], "seed": report["seed"], "level": report["level"],
        "models": models, "differences": report["deltas"][CANDIDATE], "relative_reductions": report["relative_reductions"][CANDIDATE],
    }


def prepare_comparison(study: Path, spec: dict, control_id: str, candidate_id: str):
    """Prepare paired errors from verified Assessments while the caller holds the Study lock.

    Development Assessments are compared out of fold and the result is `(record, population, pairs)`. Two
    final-test Assessments are compared only as the opened final test permits (`final_test`): the result is then a
    `comparison.ExposedPreparation`, so that the core journals the Exposure before any final-test value is read.
    """
    evaluator.refuse_protected(spec, stage="study")
    final = any(_on_final_test(study, assessment_id) for assessment_id in (control_id, candidate_id))
    if not final:
        return _prepare(study, spec, control_id, candidate_id, DEV, str(uuid.uuid4()))
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    final_test.require_open(study, spec, workload)
    control, candidate, _ = _checked_pair(study, spec, control_id, candidate_id, final=True)
    final_test.require_comparison(study, spec, workload, control, candidate)
    comparison_id = str(uuid.uuid4())
    return comparison.ExposedPreparation(
        ids={
            "attempt_ids": [side["manifest"]["attempt_id"] for side in (control, candidate)],
            "assessment_ids": [control_id, candidate_id], "comparison_ids": [comparison_id],
        },
        live_basis=final_test.freeze_basis(study, workload),
        finish=lambda: _prepare(study, spec, control_id, candidate_id, PUBLIC_CHECK, comparison_id),
    )


def _prepare(
    study: Path, spec: dict, control_id: str, candidate_id: str, partition: str, comparison_id: str,
) -> tuple[dict, dict, list[tuple[str, float, float]]]:
    final = partition == PUBLIC_CHECK
    control, candidate, checks = _checked_pair(study, spec, control_id, candidate_id, final=final)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    expected = layout.expected_row_ids(study, control["population"], partition)
    _check_sizes(len(expected), control, candidate)
    targets, left = _points(study, control, expected)
    other_targets, right = _points(study, candidate, expected)
    if list(other_targets.items()) != list(targets.items()):
        raise _invalid_comparison()
    summary = _bootstrap(control, candidate, targets, {CONTROL: left, CANDIDATE: right}, workload["resampling"])
    canonical.dumps(summary)
    checks.extend({"check": name, "passed": True, "reason": None} for name in ("items", "mode", "coverage"))

    count = len(expected)
    population = {
        "partition": partition, "row_ids": expected, "count": count,
        "population_sha256": canonical.digest({"partition": partition, "row_ids": expected}),
    }
    pair = [(row, abs(target - left[row]), abs(target - right[row])) for row, target in targets.items()]
    metric = control["metric"]
    delta = summary["differences"][metric["id"]]
    interval = {
        "level": summary["level"], "lower": delta["low"], "upper": delta["high"], "method": "percentile_bootstrap",
        "unit": "item", "units": count, "variant": None, "block_length": None, "resamples": summary["replicates"],
        "seed": summary["seed"], "reason": None,
    }
    environment, environment_sentence = comparison.describe_environments(control["manifest"], candidate["manifest"])
    record = {
        "kind": "comparison", "schema_version": "comparison/1", "comparison_id": comparison_id,
        "left_assessment_id": control_id, "right_assessment_id": candidate_id,
        "roles": {"control_assessment_id": control_id, "candidate_assessment_id": candidate_id},
        "comparability": {"status": "compatible", "checks": checks},
        "coverage": {"paired": count, "expected": count, "control_scored": count, "candidate_scored": count},
        "delta": {
            "metric": metric["id"], "value": delta["point"], "unit": metric["unit"], "definition": comparison.DELTA_DEFINITION,
        },
        "interval": interval, "tabular": summary,
        "code_environment": environment, "warnings": [],
        "limitations": [
            "These final-test errors measure the chosen Configuration and the reference, each fitted on every development row, once."
            if final else "These out-of-fold development errors were used to compare Configurations.",
            environment_sentence,
        ],
        **exposure.marks(study, [control["manifest"], candidate["manifest"]], [control["assessment"], candidate["assessment"]]),
    }
    return record, population, pair


def _complexity(side: dict) -> tuple[int, int, int]:
    configuration = side["manifest"]["effective_config"]["configuration"]["declared"]
    preparation = configuration["preparation"]
    kind = configuration["kind"]
    family = {"ebm": 1, "hgb": 2}.get(kind, 0)
    penalty = {"ridge_stronger": 0, "ridge_weaker": 2}.get(kind, 1)
    return family, len(preparation["numeric"]) + len(preparation["categorical"]), penalty


def _fold_differences(by_fold: dict, metric: str) -> dict:
    linear = by_fold["linear"]
    result = {}
    for name, folds in by_fold.items():
        if name != "linear":
            diffs = [fold[metric] - base[metric] for fold, base in zip(folds, linear, strict=True)]
            mean = statistics.mean(diffs)
            sd = statistics.stdev(diffs)
            se = sd / math.sqrt(len(diffs))
            result[name] = {
                "against": "linear", "mean": mean, "sd": sd, "se": se, "low": mean - se, "high": mean + se,
                "within_fold_noise": abs(mean) <= se,
            }
    return result


def fold_errors(study: Path, control_id: str, candidate_id: str) -> dict[str, list[dict]]:
    """Read two development Assessments' errors on the declared folds, by Configuration, without refitting."""
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage="study")
    if layout.tabular_workload_ref(spec) is None:
        raise _invalid_comparison()
    control, candidate, _ = _checked_pair(study, spec, control_id, candidate_id)
    rows = csv_rows(artifacts.read_verified(study, control["population"]))
    folds = {row["row_id"]: int(row["fold"]) for row in rows if row["partition"] == DEV}
    _check_sizes(len(folds), control, candidate)
    targets, reference = _points(study, control, tuple(folds))
    other, predictions = _points(study, candidate, tuple(folds))
    if list(other.items()) != list(targets.items()):
        raise _invalid_comparison()
    return intervals.per_fold_errors(
        targets, {control["configuration"]: reference, candidate["configuration"]: predictions}, folds,
    )


def selection(study: Path, comparison_ids: Sequence[str], *, metric: str = "mae") -> dict:
    """Read the fold errors, paired fold differences and one-standard-error rule without refitting."""
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage="study")
    if layout.tabular_workload_ref(spec) is None or metric not in intervals.METRICS:
        raise _invalid_comparison()
    records = {record["comparison_id"]: record for record in layout.comparison_records(study)}
    sides = {}
    baseline = None
    for identifier in comparison_ids:
        record = records.get(identifier)
        if record is None or "tabular" not in record:
            raise _invalid_comparison()
        control, candidate, _ = _checked_pair(study, spec, record["left_assessment_id"], record["right_assessment_id"])
        name = candidate["configuration"]
        if (
            control["configuration"] != "mean_baseline" or name == "mean_baseline" or name in sides
            or record["tabular"]["models"][CONTROL]["configuration"] != control["configuration"]
            or record["tabular"]["models"][CANDIDATE]["configuration"] != name
            or (baseline is not None and control["assessment"]["assessment_id"] != baseline["assessment"]["assessment_id"])
        ):
            raise _invalid_comparison()
        baseline = control
        sides[name] = candidate
    if "linear" not in sides:
        return {"configurations": {}, "differences": {}, "one_se": None}
    sides = {"linear": sides["linear"], **sides}
    rows = csv_rows(artifacts.read_verified(study, baseline["population"]))
    folds = {row["row_id"]: int(row["fold"]) for row in rows if row["partition"] == DEV}
    _check_sizes(len(folds), baseline, *sides.values())
    targets, _ = _points(study, baseline, tuple(folds))
    predictions = {}
    for name, side in sides.items():
        other, predictions[name] = _points(study, side, tuple(folds))
        if list(other.items()) != list(targets.items()):
            raise _invalid_comparison()
    by_fold = intervals.per_fold_errors(targets, predictions, folds)
    points = {
        name: regression_metrics(tuple(targets.values()), tuple(model.values()))[metric]
        for name, model in predictions.items()
    }
    picked = intervals.one_standard_error(by_fold, {name: _complexity(side) for name, side in sides.items()}, metric=metric, points=points)
    return {
        "configurations": by_fold, "differences": _fold_differences(by_fold, metric) if picked else {}, "one_se": picked,
    }
