"""Compare saved out-of-fold Assessments and derive the fold selection figures."""

import math
import statistics
import uuid
from collections.abc import Sequence
from pathlib import Path

from hypotrail.core import artifacts, canonical, comparison, contracts, evaluator, exposure, revisions, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.assess import csv_rows
from hypotrail.ml.partitions import DEV
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import intervals
from hypotrail.ml.tabular.assess import development_sources, development_values, regression_metrics


CONTROL = "control"
CANDIDATE = "candidate"


def _invalid_comparison() -> IntegrityError:
    return IntegrityError(
        "DATA_INTEGRITY", "The Comparison requires current matched development Assessments.",
        stage=comparison.STAGE,
    )


def _side(study: Path, spec: dict, assessment_id: str) -> dict:
    assessment = layout.find_assessment(study, assessment_id)
    if assessment is None:
        raise InvalidInputError("ASSESSMENT_NOT_FOUND", "The Study keeps no Assessment with that ID.", stage=comparison.STAGE)
    found = layout.find_observation_set(study, assessment["observation_set_id"])
    if found is None:
        raise InvalidInputError(
            "OBSERVATION_SET_NOT_FOUND", "The Study keeps no Observation set with that ID.", stage=comparison.STAGE,
        )
    observation, manifest = found
    references, population = development_sources(spec, observation, manifest, stage=comparison.STAGE)
    configuration = manifest["effective_config"]
    name = (configuration.get("configuration") or {}).get("id")
    datasets = configuration.get("input_digests", {})
    if (
        assessment["assessment_id"] != assessment_id or assessment["references_ref"] != references
        or assessment.get("study_revision") != revisions.identity(spec) or observation["mode"] != MODE
        or manifest["operation"] != "execute" or configuration.get("protocol", {}).get("protocol_digest") != spec["protocol_digest"]
        or configuration.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
        or name is None or name != observation["provenance"].get("configuration")
        or not isinstance(datasets.get("dataset"), str) or len(datasets["dataset"]) != 64
    ):
        raise _invalid_comparison()
    metric = assessment["metrics"][0]
    if metric["id"] not in intervals.METRICS or metric["status"] != "scored":
        raise _invalid_comparison()
    return {
        "assessment": assessment, "observation": observation, "manifest": manifest, "references": references,
        "population": population, "dataset": datasets["dataset"], "configuration": name, "metric": metric,
    }


def _checked_pair(study: Path, spec: dict, control_id: str, candidate_id: str) -> tuple[dict, dict, list]:
    control, candidate = (_side(study, spec, assessment_id) for assessment_id in (control_id, candidate_id))
    if control["population"] != candidate["population"] or control["dataset"] != candidate["dataset"]:
        raise _invalid_comparison()
    checks = [{"check": "population", "passed": True, "reason": None}]
    comparison.check_assessments(control, candidate, checks)
    if control["metric"]["id"] != candidate["metric"]["id"]:
        raise _invalid_comparison()
    return control, candidate, checks


def _points(study: Path, side: dict, expected: Sequence[str]) -> tuple[dict, dict]:
    return development_values(study, side["observation"], side["references"], expected, stage=comparison.STAGE)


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


def compare_locked(study: Path, write: study_write.Write, spec: dict, control_id: str, candidate_id: str) -> dict:
    """Record paired dev errors under the same lock and sequence guard as other Comparisons."""
    evaluator.refuse_protected(spec, stage="study")
    control, candidate, checks = _checked_pair(study, spec, control_id, candidate_id)
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    expected = layout.expected_row_ids(study, control["population"], DEV)
    targets, left = _points(study, control, expected)
    other_targets, right = _points(study, candidate, expected)
    if list(other_targets.items()) != list(targets.items()):
        raise _invalid_comparison()
    summary = _bootstrap(control, candidate, targets, {CONTROL: left, CANDIDATE: right}, workload["resampling"])
    canonical.dumps(summary)
    checks.extend({"check": name, "passed": True, "reason": None} for name in ("items", "mode", "coverage"))

    comparison_id = str(uuid.uuid4())
    folder = f"{layout.COMPARISONS_DIR}/{comparison_id}"
    count = len(expected)
    population = {
        "partition": DEV, "row_ids": expected, "count": count,
        "population_sha256": canonical.digest({"partition": DEV, "row_ids": expected}),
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
        "limitations": ["These out-of-fold development errors were used to compare Configurations.", environment_sentence],
        **exposure.marks(study, [control["manifest"], candidate["manifest"]], [control["assessment"], candidate["assessment"]]),
    }
    write.begin()
    record["population_ref"] = artifacts.publish_record(study, f"{folder}/population.json", population, role="comparison_population")
    record["paired_deltas_ref"] = comparison.publish_paired_deltas(study, folder, pair)
    contracts.validate(record)
    artifacts.publish_record(study, f"{folder}/comparison.json", record, role="comparison")
    write.wrote(study_write.COMPARISON, comparison_id)
    return record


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
