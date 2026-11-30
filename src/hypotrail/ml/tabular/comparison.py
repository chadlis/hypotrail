"""Compare saved out-of-fold Assessments and derive the fold selection figures."""

import math
import statistics
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hypotrail.core import artifacts, canonical, comparison, evaluator, exposure, revisions, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.assess import csv_rows, per_item_csv
from hypotrail.ml.partitions import DEV
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import intervals
from hypotrail.ml.tabular.assess import development_sources, development_values, regression_metrics


if TYPE_CHECKING:
    from hypotrail.ml.tabular.models_records import VariantEvidence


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
    return check_side(study, spec, assessment_id, assessment, observation, manifest)


def check_side(study: Path, spec: dict, assessment_id: str, assessment: dict, observation: dict, manifest: dict) -> dict:
    """Check the metadata of a named Development Assessment and its originating Attempt."""
    references, population = development_sources(spec, observation, manifest, stage=comparison.STAGE)
    configuration = manifest["effective_config"]
    declared = configuration.get("configuration")
    name = declared.get("id") if isinstance(declared, dict) else None
    datasets = configuration.get("input_digests", {})
    if (
        assessment["assessment_id"] != assessment_id or assessment["references_ref"] != references
        or assessment["observation_set_id"] != observation["observation_set_id"]
        or assessment.get("study_revision") != revisions.identity(spec) or observation["mode"] != MODE
        or manifest["operation"] != "execute" or manifest["technical_status"] != "completed"
        or manifest["effective_config_digest"] != canonical.digest(configuration)
        or layout.tabular_workload_ref(spec) not in manifest["input_refs"]
        or configuration.get("protocol", {}).get("protocol_digest") != spec["protocol_digest"]
        or configuration.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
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


def _checked_pair(study: Path, spec: dict, control_id: str, candidate_id: str) -> tuple[dict, dict, list]:
    control, candidate = (_side(study, spec, assessment_id) for assessment_id in (control_id, candidate_id))
    return control, candidate, _comparison_checks(control, candidate)


def _comparison_checks(control: dict, candidate: dict) -> list[dict]:
    if control["population"] != candidate["population"] or control["dataset"] != candidate["dataset"]:
        raise _invalid_comparison()
    checks = [{"check": "population", "passed": True, "reason": None}]
    comparison.check_assessments(control, candidate, checks)
    if control["metric"]["id"] != candidate["metric"]["id"]:
        raise _invalid_comparison()
    return checks


def _check_sizes(size: int, *sides: dict) -> None:
    if any(side["assessment"]["counts"]["expected"] != size for side in sides):
        raise _invalid_comparison()


def _points(study: Path, side: dict, expected: Sequence[str], *, read_verified=None) -> tuple[dict, dict]:
    read_verified = read_verified or artifacts.read_verified
    recorded = read_verified(study, side["assessment"]["per_item_ref"])
    targets, predictions = development_values(
        study, side["observation"], side["references"], expected, stage=comparison.STAGE, read_verified=read_verified,
    )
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


def compare_choice(study: Path, token: "VariantEvidence", control_id: str, candidate_id: str, *, read_sequence: int) -> dict:
    """Write the next paired Development Comparison authorized by the captured Model choice prefix."""
    from hypotrail.ml.tabular import models_records

    study_write.check_read_sequence(study_write.COMPARE, read_sequence)
    models_records.require_model_study(Path(study), token.models)
    study = token.models.study
    with study_write.locked(study, study_write.COMPARE, read_sequence=read_sequence, owned_spec=True) as write:
        control, candidate = models_records.choice_sides_locked(study, write, token, control_id, candidate_id, read_sequence)
        destination = study / layout.COMPARISONS_DIR
        if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
            raise _invalid_comparison()
        record, population, pairs = prepare_comparison_from_sides(
            study, token.models.spec, control, candidate,
            read_verified=models_records.read_owned_verified, read_record=models_records.read_exposure_record,
        )
        folder = destination / record["comparison_id"]
        if folder.exists() or folder.is_symlink():
            raise _invalid_comparison()
        return comparison.publish_tabular_comparison(study, write, record, population, pairs)


def prepare_comparison(
    study: Path, spec: dict, control_id: str, candidate_id: str,
) -> tuple[dict, dict, list[tuple[str, float, float]]]:
    """Prepare paired dev errors from verified Assessments while the caller holds the Study lock."""
    evaluator.refuse_protected(spec, stage="study")
    control, candidate = (_side(study, spec, identifier) for identifier in (control_id, candidate_id))
    return prepare_comparison_from_sides(study, spec, control, candidate)


def prepare_comparison_from_sides(
    study: Path, spec: dict, control: dict, candidate: dict, *, read_verified=None, read_record=None,
) -> tuple[dict, dict, list[tuple[str, float, float]]]:
    """Prepare a paired Development Comparison from checked sides under the caller's lock."""
    evaluator.refuse_protected(spec, stage="study")
    checks = _comparison_checks(control, candidate)
    read_verified = read_verified or artifacts.read_verified
    workload = canonical.loads(read_verified(study, layout.tabular_workload_ref(spec)))
    expected = layout.expected_row_ids(study, control["population"], DEV, read_verified=read_verified)
    _check_sizes(len(expected), control, candidate)
    targets, left = _points(study, control, expected, read_verified=read_verified)
    other_targets, right = _points(study, candidate, expected, read_verified=read_verified)
    if list(other_targets.items()) != list(targets.items()):
        raise _invalid_comparison()
    summary = _bootstrap(control, candidate, targets, {CONTROL: left, CANDIDATE: right}, workload["resampling"])
    canonical.dumps(summary)
    checks.extend({"check": name, "passed": True, "reason": None} for name in ("items", "mode", "coverage"))

    comparison_id = str(uuid.uuid4())
    control_id, candidate_id = (side["assessment"]["assessment_id"] for side in (control, candidate))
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
        **exposure.marks(
            study, [control["manifest"], candidate["manifest"]], [control["assessment"], candidate["assessment"]],
            read_record=read_record,
        ),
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
    return selection_from_sides(study, baseline, sides, metric=metric)


class SelectionPoints(NamedTuple):
    folds: dict
    targets: dict
    reference: dict
    predictions: dict


def selection_from_sides(
    study: Path, baseline: dict | None, sides: dict[str, dict], *, metric: str, read_verified=None,
    verify_summary: tuple[dict, dict] | None = None,
) -> dict:
    """Read fold selection and optionally verify one stored bootstrap summary against the same points."""
    if metric not in intervals.METRICS:
        raise _invalid_comparison()
    if baseline is None or "linear" not in sides:
        return {"configurations": {}, "differences": {}, "one_se": None}
    points = read_selection_points(study, baseline, sides, read_verified=read_verified)
    return fold_selection(baseline, sides, points, metric=metric, verify_summary=verify_summary)


def read_selection_points(study: Path, baseline: dict, sides: dict[str, dict], *, read_verified) -> SelectionPoints:
    """Read the matched Development targets and each candidate's predictions once."""
    read_verified = read_verified or artifacts.read_verified
    sides = {"linear": sides["linear"], **sides}
    rows = csv_rows(read_verified(study, baseline["population"]))
    folds = {row["row_id"]: int(row["fold"]) for row in rows if row["partition"] == DEV}
    _check_sizes(len(folds), baseline, *sides.values())
    targets, reference = _points(study, baseline, tuple(folds), read_verified=read_verified)
    predictions = {}
    for name, side in sides.items():
        other, predictions[name] = _points(study, side, tuple(folds), read_verified=read_verified)
        if list(other.items()) != list(targets.items()):
            raise _invalid_comparison()
    return SelectionPoints(folds, targets, reference, predictions)


def fold_selection(
    baseline: dict, sides: dict[str, dict], points: SelectionPoints, *, metric: str, verify_summary: tuple[dict, dict] | None,
) -> dict:
    """Apply the native fold and bootstrap computations to the supplied verified points."""
    folds, targets, reference, predictions = points
    if verify_summary is not None:
        record, resampling = verify_summary
        candidate = record["tabular"]["models"][CANDIDATE]["configuration"]
        if candidate not in sides:
            raise _invalid_comparison()
        _comparison_checks(baseline, sides[candidate])
        summary = _bootstrap(baseline, sides[candidate], targets, {CONTROL: reference, CANDIDATE: predictions[candidate]}, resampling)
        if canonical.dumps(summary) != canonical.dumps(record["tabular"]):
            raise _invalid_comparison()
    by_fold = intervals.per_fold_errors(targets, predictions, folds)
    pooled = {
        name: regression_metrics(tuple(targets.values()), tuple(model.values()))[metric]
        for name, model in predictions.items()
    }
    picked = intervals.one_standard_error(by_fold, {name: _complexity(side) for name, side in sides.items()}, metric=metric, points=pooled)
    return {
        "configurations": by_fold, "differences": _fold_differences(by_fold, metric) if picked else {}, "one_se": picked,
    }
