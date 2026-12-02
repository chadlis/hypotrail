"""Record an Attempt's out-of-fold predictions on the declared development folds."""

import csv
import io
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from hypotrail.core import artifacts, attempts, canonical, environment, evaluator, exposure, revisions, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import development, families, final_test, variants
from hypotrail.ml.tabular.configuration import (
    INNER_FOLDS, INNER_SEED, RIDGE_ALPHA, RIDGE_GRID, Preparation, choose_ridge,
)


def _csv(columns, rows) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def run_locked(
    study: Path,
    write: study_write.Write,
    spec: dict,
    workload_ref: dict,
    config_id: str,
    partition: str,
    request_id: str,
    *,
    retry_of: str | None = None,
) -> tuple[dict, bool]:
    """The tabular branch of run ml, entered under its Study writer lock."""
    evaluator.refuse_protected(spec, stage="study")
    if partition not in (DEV, PUBLIC_CHECK):
        raise InvalidInputError(
            "PARTITION_NOT_DECLARED", "This writer accepts only the development Partition.",
            stage="metrics", details={"partition": partition},
        )
    declaration = canonical.loads(artifacts.read_verified(study, workload_ref))
    final = partition == PUBLIC_CHECK
    # Under the writer lock, before any export is opened: the opening and its two fits only.
    opening = final_test.require_fit(study, spec, declaration, config_id, request_id) if final else None
    variant = variants.declared_variant(declaration, config_id)
    if config_id not in ("mean_baseline", "linear") and variant is None:
        raise InvalidInputError(
            "CONFIGURATION_NOT_DECLARED", "The Workload has no such Configuration.",
            stage="configuration", details={"config_id": config_id},
        )
    if retry_of is not None and retry_of not in layout.attempt_ids(study):
        raise InvalidInputError(
            "RETRY_OF_UNKNOWN", "The retry does not name an Attempt of this Study.",
            stage="request", details={"retry_of": retry_of},
        )

    declared = variant or {"kind": config_id}
    try:
        preparation = (
            None if config_id == "mean_baseline"
            else Preparation.from_study(study, spec, declaration, dropped_group=declared.get("group"))
        )
    except ValueError as error:
        raise InvalidInputError("WORKLOAD_DECLARATION_INVALID", str(error), stage="config") from None
    data = development.read(study, spec, declaration)
    record_opening = (
        opening is not None and not final_test.has_opened_before(study)
        and write.replay_attempt(lambda _recorded: None) is None
    )

    def begin_opening() -> None:
        write.begin(final_test_opening={"decision_id": opening.decision_id, "opened_at": attempts.now()})

    scored = development.read_final(
        study, spec, declaration, before_access=begin_opening if record_opening else None,
    ) if final else data
    targets = [row[declaration["target_column"]] for row in scored.rows]
    references_csv = _csv(("row_id", "y_true"), zip(scored.ids, targets, strict=True))
    effective_config = {
        "command": study_write.RUN_ML,
        "workload": spec["workload"],
        "mode": MODE,
        "partition": partition,
        "configuration": {
            "id": config_id,
            "declared": {**declared, **({"preparation": preparation.manifest()} if preparation else {})},
        },
        "protocol": {"protocol_id": spec["protocol_id"], "protocol_digest": spec["protocol_digest"]},
        "input_digests": {
            "dataset": scored.digest,
            "population": scored.population["sha256"],
            "references": canonical.sha256_hex(references_csv),
            **({"development": data.digest} if final else {}),
        },
        "effective_parameters": None,
        "bounds": dict(final_test.BOUNDS) if final else {"fit_partition": DEV, "validation": "out_of_fold"},
    }
    if variant is not None:
        effective_config["study_revision"] = revisions.identity(spec)
    code_environment = environment.code_environment()
    if not record_opening:
        recorded = attempts.replayed(study, write, request_id, effective_config, code_environment)
        if recorded is not None:
            return recorded, True
    if variant is not None and not final:
        manifests = (layout.read_manifest(study, attempt_id) for attempt_id in layout.attempt_ids(study))
        variants.require_variant_slot(spec, manifests, config_id)

    def produce(recording: attempts.Recording) -> attempts.Produced:
        model = "linear" if declared["kind"] == "drop_group" else config_id
        if final:
            development_targets = [row[declaration["target_column"]] for row in data.rows]
            predictions, parameters = predict_final(data.rows, development_targets, scored.rows, model, preparation)
        else:
            predictions, parameters = _fit_development(data.rows, targets, data.folds, model, preparation)
        pairs = tuple(zip(scored.ids, predictions, strict=True))
        raw = _csv(("row_id", "y_pred_raw", "y_pred"), ((row_id, value, value) for row_id, value in pairs))
        normalized = _csv(
            ("row_id", "status", "reason", "y_pred_raw", "y_pred"),
            ((row_id, "produced", "", value, value) for row_id, value in pairs),
        )
        folder, writes = recording.folder, recording.writes
        predictions_ref = writes.publish(f"{folder}/predictions.csv", raw, media_type="text/csv", role="predictions")
        references_ref = writes.publish(f"{folder}/references.csv", references_csv, media_type="text/csv", role="references")
        recording.observations(
            "observations.csv", normalized, ["produced"] * len(pairs), media_type="text/csv", domain=spec["domain"], origin="generated",
            population_ref=scored.population, raw_refs=[predictions_ref],
            provenance={"produced_by": "hypotrail", "configuration": config_id, "partition": partition}, unknown_fields=[],
        )
        completed = {**effective_config, "effective_parameters": parameters}
        return attempts.Produced(inputs=[references_ref], outputs=[predictions_ref], effective_config=completed)

    terminal = attempts.record(
        study, write, request_id=request_id, operation="execute", mode=MODE,
        effective_config=effective_config, code_environment=code_environment,
        input_refs=[workload_ref, scored.population], produce=produce, retry_of=retry_of,
        marks=exposure.marks(study, [{"effective_config": effective_config}]),
    )
    return terminal, False


def predict_final(
    rows: Sequence[Mapping[str, float | str | None]],
    targets: Sequence[float],
    evaluation: Sequence[Mapping[str, float | str | None]],
    configuration: str,
    preparation: Preparation | None,
) -> tuple[tuple[float, ...], dict | None]:
    """Fit on every development row and predict the final-test rows, as the old engine's final evaluation does."""
    observed = np.asarray(targets, dtype=float)
    if observed.shape != (len(rows),) or not len(rows) or not evaluation or not np.isfinite(observed).all():
        raise ValueError("The final fit needs finite development targets and final-test rows.")
    parameters = None
    if configuration == "mean_baseline":
        return tuple(np.full(len(evaluation), observed.mean()).tolist()), None
    if (configuration == "linear" or configuration in variants.RIDGE_VARIANTS) and preparation is not None:
        # The adopted preparation is learned on the development rows only and applied to the final rows, exactly as each
        # development fold learns it on its training rows (`Preparation.prepared_pair`).
        train = preparation.fitting_rows(rows)
        alpha = RIDGE_ALPHA.get(configuration)
        if configuration == "ridge_nested_cv":
            choice = choose_ridge(preparation, train, observed)
            alpha = choice["value"]
            parameters = {"tuning": {
                "parameter": "alpha", "values": RIDGE_GRID, "inner_folds": INNER_FOLDS, "seed": INNER_SEED,
                "metric": "mae", "choice": choice,
            }}
        elif alpha is not None:
            parameters = {"alpha": alpha}
        design, fitted, pending = preparation.prepared_pair(train, preparation.fitting_rows(evaluation))
        predictions = design.pipeline(alpha).fit(fitted, observed).predict(pending)
        return tuple(np.asarray(predictions, dtype=float).tolist()), parameters
    if configuration in variants.MODEL_FAMILIES and preparation is not None:
        predictions, parameters = families.fit_final(configuration, rows, observed, evaluation, preparation)
        return tuple(np.asarray(predictions, dtype=float).tolist()), parameters
    raise ValueError("This Configuration has no final fit in this version.")


def predict_development(
    rows: Sequence[Mapping[str, float | str | None]],
    targets: Sequence[float],
    folds: Sequence[int],
    configuration: str,
    preparation: Preparation | None = None,
) -> tuple[float, ...]:
    """Predict each row with a model fitted on the other folds, in the original order."""
    predictions, _ = _fit_development(rows, targets, folds, configuration, preparation)
    return predictions


def _fit_development(
    rows: Sequence[Mapping[str, float | str | None]],
    targets: Sequence[float],
    folds: Sequence[int],
    configuration: str,
    preparation: Preparation | None,
) -> tuple[tuple[float, ...], dict | None]:
    observed = np.asarray(targets, dtype=float)
    membership = np.asarray(folds)
    if observed.shape != (len(rows),) or membership.shape != observed.shape:
        raise ValueError("Development rows, targets, and folds must align.")
    if not np.isfinite(observed).all():
        raise ValueError("Development targets must be finite.")
    fold_ids = np.unique(membership)
    if len(fold_ids) < 2 or membership.dtype.kind not in "iu" or fold_ids[0] < 1:
        raise ValueError("Development predictions require at least two valid folds.")

    predictions = np.empty_like(observed)
    parameters = None
    if configuration == "mean_baseline":
        for fold in fold_ids:
            validation = membership == fold
            predictions[validation] = observed[~validation].mean()
    elif (configuration == "linear" or configuration in variants.RIDGE_VARIANTS) and preparation is not None:
        inputs = preparation.fitting_rows(rows)
        alpha = RIDGE_ALPHA.get(configuration)
        choices = []
        for fold in fold_ids:
            validation = membership == fold
            train, train_targets = inputs[~validation], observed[~validation]
            if configuration == "ridge_nested_cv":
                choice = choose_ridge(preparation, train, train_targets)
                choices.append({"fold": int(fold), **choice})
                alpha = choice["value"]
            design, fitted, pending = preparation.prepared_pair(train, inputs[validation])
            model = design.pipeline(alpha).fit(fitted, train_targets)
            predictions[validation] = model.predict(pending)
        if choices:
            parameters = {"tuning": {
                "parameter": "alpha", "values": RIDGE_GRID, "inner_folds": INNER_FOLDS,
                "seed": INNER_SEED, "metric": "mae", "per_fold": choices,
            }}
        elif alpha is not None:
            parameters = {"alpha": alpha}
    elif configuration in variants.MODEL_FAMILIES and preparation is not None:
        predictions, parameters = families.fit_development(configuration, rows, observed, membership, fold_ids, preparation)
    else:
        raise ValueError("Unknown development Configuration or missing preparation.")
    return tuple(predictions.tolist()), parameters
