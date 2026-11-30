"""Regression metrics over aligned development targets and predictions."""

import math
import uuid
from collections.abc import Sequence
from itertools import chain
from pathlib import Path

from hypotrail.core import artifacts, canonical, contracts, evaluator, exposure, rescoring, revisions, scorers, study_write
from hypotrail.core import study as layout
from hypotrail.core.attempts import now
from hypotrail.core.errors import InvalidInputError
from hypotrail.core.scorers import mean_absolute_error, root_mean_squared_error
from hypotrail.ml.assess import csv_rows, per_item_csv
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK

STAGE = "assess"
REFERENCES_ID = "tabular_dev"


def _invalid_observations(stage=STAGE) -> InvalidInputError:
    return InvalidInputError(
        "OBSERVATIONS_INVALID", "The development Observations and References must match their frozen population.",
        stage=stage, details={"problem": "population_mismatch", "row_id": None},
    )


def development_sources(spec: dict, observation: dict, manifest: dict, *, stage=STAGE) -> tuple[dict, dict]:
    """Verify development Observation provenance before opening point data."""
    partition = observation["provenance"].get("partition")
    config = manifest["effective_config"]
    declared_partition = config.get("partition")
    exposure.refuse_public_check(PUBLIC_CHECK, partition, declared_partition)
    if (
        partition != DEV or declared_partition != DEV or observation["domain"] != scorers.REGRESSION
        or config.get("command") != study_write.RUN_ML or observation["attempt_id"] != manifest["attempt_id"]
    ):
        raise _invalid_observations(stage)

    references = next((ref for ref in manifest["input_refs"] if ref["role"] == "references"), None)
    population = next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships")
    digests = config.get("input_digests", {})
    attempt_folder = f"{layout.ATTEMPTS_DIR}/{manifest['attempt_id']}"
    if (
        references is None or references["sha256"] != digests.get("references")
        or references["path"] != f"{attempt_folder}/references.csv"
        or population != observation["population_ref"] or population["sha256"] != digests.get("population")
        or observation["normalized_ref"]["path"] != f"{attempt_folder}/observations.csv"
        or [ref["path"] for ref in observation["raw_refs"]] != [f"{attempt_folder}/predictions.csv"]
    ):
        raise _invalid_observations(stage)
    return references, population


def development_observation_record(study: Path, spec: dict, observation_set_id: str, *, stage: str) -> tuple[dict, dict, dict]:
    """Look up and verify development Observation provenance before opening point data."""
    found = layout.find_observation_set(study, observation_set_id)
    if found is None:
        raise InvalidInputError(
            "OBSERVATION_SET_NOT_FOUND", "The Study keeps no Observation set with that ID.", stage=stage,
            details={"observation_set_id": observation_set_id},
        )
    observation, manifest = found
    references, _ = development_sources(spec, observation, manifest, stage=stage)
    return observation, manifest, references


def development_values(study: Path, observation: dict, references: dict, expected: Sequence[str], *, stage=STAGE) -> tuple[dict, dict]:
    """Read the verified predictions and targets in the Reference artifact's row order."""
    for ref in observation["raw_refs"]:
        artifacts.read_verified(study, ref)
    observations = csv_rows(artifacts.read_verified(study, observation["normalized_ref"]))
    targets = csv_rows(artifacts.read_verified(study, references))
    predicted = {row["row_id"]: row["y_pred"] for row in observations if row["status"] == "produced"}
    observed = {row["row_id"]: row["y_true"] for row in targets}
    if (
        len(observations) != len(expected) or len(targets) != len(expected)
        or predicted.keys() != observed.keys() or observed.keys() != set(expected)
    ):
        raise _invalid_observations(stage)
    try:
        # The Reference artifact keeps the fit's original positional order.
        observed = {row_id: float(value) for row_id, value in observed.items()}
        predicted = {row_id: float(predicted[row_id]) for row_id in observed}
    except (OverflowError, ValueError):
        raise _invalid_observations(stage) from None
    if not all(map(math.isfinite, chain(observed.values(), predicted.values()))):
        raise _invalid_observations(stage)
    return observed, predicted


def read_development_observations(study: Path, observation: dict, references: dict, *, stage: str) -> tuple[list, list, list]:
    """Read aligned IDs, targets and predictions in canonical Assessment order."""
    expected = layout.expected_row_ids(study, observation["population_ref"], DEV)
    observed, predicted = development_values(study, observation, references, expected, stage=stage)
    return expected, [observed[row_id] for row_id in expected], [predicted[row_id] for row_id in expected]


def assess_locked(
    study: Path, write: study_write.Write, spec: dict, observation_set_id: str, scorer: scorers.Scorer, references_id: str,
) -> dict:
    """Score the development Observations and References already recorded by their Attempt."""
    evaluator.refuse_protected(spec, stage="study")
    if references_id != REFERENCES_ID:
        raise InvalidInputError(
            "REFERENCES_NOT_FOUND", "Give the development References set of the tabular Attempt.", stage=STAGE,
            details={"references_id": references_id, "available": [REFERENCES_ID]},
        )
    if scorer.domain != scorers.REGRESSION:
        raise InvalidInputError(
            "UNSUPPORTED_CAPABILITY", "The tabular Track requires a regression Scorer.", stage=STAGE,
            details={"scorer": scorer.id, "scorer_domain": scorer.domain, "observation_set_domain": scorers.REGRESSION},
        )
    from hypotrail.ml.tabular import final_test

    final = final_test.final_side(study, observation_set_id)
    if final is not None:
        return _assess_final(study, write, spec, scorer, *final)
    observation, manifest, references = development_observation_record(study, spec, observation_set_id, stage=STAGE)
    expected, values, predictions = read_development_observations(study, observation, references, stage=STAGE)
    return _record(study, write, spec, scorer, observation_set_id, manifest, references, expected, values, predictions,
                   ["These are development errors on out-of-fold predictions."])


def final_sources(spec: dict, observation: dict, manifest: dict, *, stage=STAGE) -> dict:
    """Verify a final-test Observation set's provenance before opening point data; return its References ref."""
    from hypotrail.ml.tabular import final_test

    config = manifest["effective_config"]
    references = next((ref for ref in manifest["input_refs"] if ref["role"] == "references"), None)
    population = next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships")
    digests = config.get("input_digests", {})
    attempt_folder = f"{layout.ATTEMPTS_DIR}/{manifest['attempt_id']}"
    if (
        observation["provenance"].get("partition") != PUBLIC_CHECK or config.get("partition") != PUBLIC_CHECK
        or config.get("bounds") != final_test.BOUNDS or observation["domain"] != scorers.REGRESSION
        or config.get("command") != study_write.RUN_ML or observation["attempt_id"] != manifest["attempt_id"]
        or references is None or references["sha256"] != digests.get("references")
        or references["path"] != f"{attempt_folder}/references.csv"
        or population != observation["population_ref"] or population["sha256"] != digests.get("population")
        or observation["normalized_ref"]["path"] != f"{attempt_folder}/observations.csv"
        or [ref["path"] for ref in observation["raw_refs"]] != [f"{attempt_folder}/predictions.csv"]
    ):
        raise _invalid_observations(stage)
    return references


def _assess_final(study: Path, write: study_write.Write, spec: dict, scorer: scorers.Scorer, observation: dict, manifest: dict) -> dict:
    """Score one of the opening's two final fits: an Exposure, journaled before any final-test value is read."""
    from hypotrail.ml.tabular import final_test

    declaration = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(spec)))
    final_test.require_assessment(study, spec, declaration, observation, manifest)
    references = final_sources(spec, observation, manifest)
    assessment_id = str(uuid.uuid4())
    exposure.record(
        study, write, spec, final_test.freeze_basis(study, declaration),
        attempt_ids=[manifest["attempt_id"]], assessment_ids=[assessment_id],
    )
    expected = layout.expected_row_ids(study, observation["population_ref"], PUBLIC_CHECK)
    observed, predicted = development_values(study, observation, references, expected, stage=STAGE)
    values, predictions = [observed[row_id] for row_id in expected], [predicted[row_id] for row_id in expected]
    return _record(study, write, spec, scorer, observation["observation_set_id"], manifest, references, expected, values, predictions,
                   ["These are final-test errors of a Configuration fitted on every development row."], assessment_id=assessment_id)


def _record(
    study: Path, write: study_write.Write, spec: dict, scorer: scorers.Scorer, observation_set_id: str, manifest: dict,
    references: dict, expected: Sequence[str], values: Sequence[float], predictions: Sequence[float], limitations: list,
    *, assessment_id: str | None = None,
) -> dict:
    try:
        results = regression_metrics(values, predictions)
    except (OverflowError, ValueError):
        raise _invalid_observations() from None

    size = len(expected)
    order = [scorer.metric_id, *(name for name in results if name != scorer.metric_id)]
    metrics = [
        {
            "id": name, "value": results[name], "unit": spec["primary_metric"]["unit"],
            "direction": "descriptive" if name == "mean_residual" else "lower_is_better",
            "denominator": size, "status": "scored", "reason": None,
        }
        for name in order
    ]
    per_item = per_item_csv(
        (row_id, "produced", "scored", abs(target - prediction), None)
        for row_id, target, prediction in zip(expected, values, predictions, strict=True)
    )
    assessment_id = assessment_id or str(uuid.uuid4())
    folder = f"{layout.ASSESSMENTS_DIR}/{assessment_id}"
    per_item_ref = {
        "path": f"{folder}/per_item.csv", "sha256": canonical.sha256_hex(per_item), "size_bytes": len(per_item),
        "media_type": "text/csv", "role": "per_item",
    }
    scorer_record = {"id": scorer.id, "version": scorer.version, "config_digest": scorer.config_digest}
    record = {
        "kind": "assessment", "schema_version": "assessment/1", "assessment_id": assessment_id,
        "observation_set_id": observation_set_id, "references_ref": references, "scorer": scorer_record,
        "counts": {
            "expected": size, "attempted": size, "produced": size, "scored": size,
            "correct": None, "incorrect": None, "unscored": 0, "errored": 0,
        },
        "per_item_ref": per_item_ref, "metrics": metrics,
        "limitations": limitations,
        "study_revision": revisions.identity(spec), "recorded_at": now(),
        "rescoring": rescoring.describe(
            study, observation_set_id=observation_set_id, scorer=scorer_record, references_ref=references, per_item=per_item,
        ),
        **exposure.marks(study, [manifest]),
    }
    contracts.validate(record)
    write.begin()
    artifacts.publish_bytes(study, per_item_ref["path"], per_item, media_type="text/csv", role="per_item")
    write.wrote(study_write.ASSESSMENT, assessment_id)
    artifacts.publish_record(study, f"{folder}/assessment.json", record, role="assessment")
    return record


def regression_metrics(targets: Sequence[float], predictions: Sequence[float]) -> dict[str, float]:
    """Return errors in the target unit, with residuals observed minus predicted."""
    residuals = [observed - predicted for observed, predicted in zip(targets, predictions, strict=True)]
    if not residuals or not all(map(math.isfinite, residuals)):
        raise ValueError("Development residuals must be nonempty and finite.")
    absolute_errors = [abs(value) for value in residuals]
    return {
        "mae": mean_absolute_error(absolute_errors),
        "rmse": root_mean_squared_error(absolute_errors),
        "mean_residual": math.fsum(residuals) / len(residuals),
    }
