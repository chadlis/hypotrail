"""Regression metrics over aligned development targets and predictions."""

import math
import uuid
from collections.abc import Mapping, Sequence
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


def development_values(
    study: Path, observation: dict, references: dict, expected: Sequence[str], *, stage=STAGE, read_verified=None,
) -> tuple[dict, dict]:
    """Read the verified predictions and targets in the Reference artifact's row order."""
    read_verified = read_verified or artifacts.read_verified
    for ref in observation["raw_refs"]:
        read_verified(study, ref)
    observations = csv_rows(read_verified(study, observation["normalized_ref"]))
    targets = csv_rows(read_verified(study, references))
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


def read_development_observations(
    study: Path, observation: dict, references: dict, *, stage: str, read_verified=None,
) -> tuple[list, list, list]:
    """Read aligned IDs, targets and predictions in canonical Assessment order."""
    expected = layout.expected_row_ids(study, observation["population_ref"], DEV, read_verified=read_verified)
    observed, predicted = development_values(study, observation, references, expected, stage=stage, read_verified=read_verified)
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
    observation, manifest, references = development_observation_record(study, spec, observation_set_id, stage=STAGE)
    return publish_development_assessment(study, write, spec, observation, manifest, references, scorer)


def publish_development_assessment(
    study: Path, write: study_write.Write, spec: dict, observation: dict, manifest: dict,
    references: dict, scorer: scorers.Scorer, *, first_count: int | None = None, read_verified=None, read_exposure=None,
) -> dict:
    """Score and publish under the Assessment lock, using the verified Models count for a first Assessment."""
    observation_set_id = observation["observation_set_id"]
    expected, values, predictions = read_development_observations(
        study, observation, references, stage=STAGE, read_verified=read_verified,
    )
    if first_count is not None and len(expected) != first_count:
        raise _invalid_observations()
    try:
        results = regression_metrics(values, predictions)
    except (OverflowError, ValueError):
        raise _invalid_observations() from None

    size = len(expected)
    per_item = per_item_csv(
        (row_id, "produced", "scored", abs(target - prediction), None)
        for row_id, target, prediction in zip(expected, values, predictions, strict=True)
    )
    assessment_id = str(uuid.uuid4())
    folder = f"{layout.ASSESSMENTS_DIR}/{assessment_id}"
    per_item_ref = {
        "path": f"{folder}/per_item.csv", "sha256": canonical.sha256_hex(per_item), "size_bytes": len(per_item),
        "media_type": "text/csv", "role": "per_item",
    }
    scorer_record = {"id": scorer.id, "version": scorer.version, "config_digest": scorer.config_digest}
    summary = development_summary(scorer, size, spec["primary_metric"]["unit"], results)
    record = {
        "kind": summary["kind"], "schema_version": "assessment/1", "assessment_id": assessment_id,
        "observation_set_id": observation_set_id, "references_ref": references, "scorer": scorer_record,
        "counts": summary["counts"], "per_item_ref": per_item_ref, "metrics": summary["metrics"],
        "limitations": summary["limitations"], "study_revision": revisions.identity(spec), "recorded_at": now(),
        "rescoring": None if first_count is not None else rescoring.describe(
            study, observation_set_id=observation_set_id, scorer=scorer_record, references_ref=references, per_item=per_item,
        ),
        **exposure.marks(study, [manifest], read_record=read_exposure),
    }
    contracts.validate(record)
    write.begin()
    artifacts.publish_bytes(study, per_item_ref["path"], per_item, media_type="text/csv", role="per_item")
    write.wrote(study_write.ASSESSMENT, assessment_id)
    artifacts.publish_record(study, f"{folder}/assessment.json", record, role="assessment")
    return record


def development_summary(scorer: scorers.Scorer, size: int, unit: str, results: Mapping[str, float | None]) -> dict:
    """Build the canonical aggregate fields that precede the Observation set link."""
    order = [scorer.metric_id, *(name for name in results if name != scorer.metric_id)]
    return {
        "kind": "assessment",
        "counts": {
            "expected": size, "attempted": size, "produced": size, "scored": size,
            "correct": None, "incorrect": None, "unscored": 0, "errored": 0,
        },
        "limitations": ["These are development errors on out-of-fold predictions."],
        "metrics": [
            {
                "id": name, "value": results[name], "unit": unit,
                "direction": "descriptive" if name == "mean_residual" else "lower_is_better",
                "denominator": size, "status": "scored", "reason": None,
            }
            for name in order
        ],
    }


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
