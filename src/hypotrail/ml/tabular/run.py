"""Record an Attempt's out-of-fold predictions on the declared development folds."""

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path

import numpy as np

from hypotrail.core import artifacts, attempts, canonical, environment, evaluator, exposure, study_write
from hypotrail.core import study as layout
from hypotrail.core.errors import InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import development
from hypotrail.ml.tabular.configuration import Preparation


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
    exposure.refuse_public_check(PUBLIC_CHECK, partition)
    if partition != DEV:
        raise InvalidInputError(
            "PARTITION_NOT_DECLARED", "This writer accepts only the development Partition.",
            stage="metrics", details={"partition": partition},
        )
    if config_id not in ("mean_baseline", "linear"):
        raise InvalidInputError(
            "CONFIGURATION_NOT_DECLARED", "The Workload has no such Configuration.",
            stage="configuration", details={"config_id": config_id},
        )
    if retry_of is not None and retry_of not in layout.attempt_ids(study):
        raise InvalidInputError(
            "RETRY_OF_UNKNOWN", "The retry does not name an Attempt of this Study.",
            stage="request", details={"retry_of": retry_of},
        )

    declaration = canonical.loads(artifacts.read_verified(study, workload_ref))
    try:
        preparation = Preparation.from_workload(declaration) if config_id == "linear" else None
    except ValueError as error:
        raise InvalidInputError("WORKLOAD_DECLARATION_INVALID", str(error), stage="config") from None
    data = development.read(study, spec, declaration)
    targets = [row[declaration["target_column"]] for row in data.rows]
    references_csv = _csv(("row_id", "y_true"), zip(data.ids, targets, strict=True))
    effective_config = {
        "command": study_write.RUN_ML,
        "workload": spec["workload"],
        "mode": MODE,
        "partition": DEV,
        "configuration": {
            "id": config_id,
            "declared": {"kind": config_id, **({"preparation": asdict(preparation)} if preparation else {})},
        },
        "protocol": {"protocol_id": spec["protocol_id"], "protocol_digest": spec["protocol_digest"]},
        "input_digests": {
            "dataset": data.digest,
            "population": data.population["sha256"],
            "references": canonical.sha256_hex(references_csv),
        },
        "effective_parameters": None,
        "bounds": {"fit_partition": DEV, "validation": "out_of_fold"},
    }
    code_environment = environment.code_environment()
    recorded = attempts.replayed(study, write, request_id, effective_config, code_environment)
    if recorded is not None:
        return recorded, True

    def produce(recording: attempts.Recording) -> attempts.Produced:
        predictions = predict_development(data.rows, targets, data.folds, config_id, preparation)
        pairs = tuple(zip(data.ids, predictions, strict=True))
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
            population_ref=data.population, raw_refs=[predictions_ref],
            provenance={"produced_by": "hypotrail", "configuration": config_id, "partition": DEV}, unknown_fields=[],
        )
        return attempts.Produced(inputs=[references_ref], outputs=[predictions_ref], effective_config=effective_config)

    terminal = attempts.record(
        study, write, request_id=request_id, operation="execute", mode=MODE,
        effective_config=effective_config, code_environment=code_environment,
        input_refs=[workload_ref, data.population], produce=produce, retry_of=retry_of,
        marks=exposure.marks(study, [{"effective_config": effective_config}]),
    )
    return terminal, False


def predict_development(
    rows: Sequence[Mapping[str, float | str | None]],
    targets: Sequence[float],
    folds: Sequence[int],
    configuration: str,
    preparation: Preparation | None = None,
) -> tuple[float, ...]:
    """Predict each row with a model fitted on the other folds, in the original order."""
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
    if configuration == "mean_baseline":
        for fold in fold_ids:
            validation = membership == fold
            predictions[validation] = observed[~validation].mean()
    elif configuration == "linear" and preparation is not None:
        inputs = preparation.inputs(rows)
        for fold in fold_ids:
            validation = membership == fold
            training = ~validation
            model = preparation.pipeline().fit(inputs[training], observed[training])
            predictions[validation] = model.predict(inputs[validation])
    else:
        raise ValueError("Unknown development Configuration or missing linear preparation.")
    return tuple(predictions.tolist())
