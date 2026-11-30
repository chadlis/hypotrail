"""Record an Attempt's out-of-fold predictions on the declared development folds."""

import csv
import io
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from hypotrail.core import (
    artifacts, attempts, canonical, contracts, decisions, deviations, environment, evaluator, exposure, requests, revisions,
    study_write, write_journal,
)
from hypotrail.core import study as layout
from hypotrail.core.errors import InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import development, families, models_records, variants
from hypotrail.ml.tabular.configuration import (
    INNER_FOLDS, INNER_SEED, RIDGE_ALPHA, RIDGE_GRID, Preparation, choose_ridge,
)


def _csv(columns, rows) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def _owned_record(study: Path, relative: str) -> dict:
    record = canonical.loads(models_records._owned_bytes(study, relative))
    contracts.validate(record)
    return record


def _claimed_attempt(study: Path, request_id: str, entries: Sequence[Mapping]) -> dict | None:
    """Check the ordinary request namespace without following a manifest's artifact references."""
    for attempt_id in layout.attempt_ids(study):
        if not models_records._ID.fullmatch(attempt_id):
            raise models_records._invalid_prefix()
        record = _owned_record(study, layout.attempt_manifest_path(attempt_id))
        if record.get("kind") != "attempt" or record["attempt_id"] != attempt_id:
            raise models_records._invalid_prefix()
        if record["request_id"] == request_id:
            return record

    for folder, kind, conflict in (
        (decisions.DECISIONS_DIR, "decision", requests.conflict_with_a_decision),
        (deviations.DEVIATIONS_DIR, "declared_deviation", requests.conflict_with_a_declared_deviation),
    ):
        for name in layout.record_names(study, folder):
            position, _, identifier = name.removesuffix(".json").partition("-")
            if not position.isdecimal() or not models_records._ID.fullmatch(identifier):
                raise models_records._invalid_prefix()
            record = _owned_record(study, f"{folder}/{name}")
            if record.get("kind") != kind or record[f"{kind}_id"] != identifier:
                raise models_records._invalid_prefix()
            if record["request_id"] == request_id:
                raise conflict(request_id, identifier)
    for entry in reversed(entries):
        if entry["command"] == study_write.EXPLORE and entry["request_id"] == request_id and entry.get("outcome") == write_journal.COMPLETED:
            for item in entry["written"]:
                if item["kind"] == study_write.EXPLORATION:
                    raise requests.conflict_with_an_exploration(request_id, item["id"])
    return None


def _fit_model(
    study: Path, evidence: models_records.ModelsEvidence, config_id: str, request_id: str, *, read_sequence: int,
) -> tuple[dict, bool]:
    """Record the pending Models fit from the Preparation and Development pin captured by the journey."""
    study = Path(study)
    study_write.check_arguments(study_write.RUN_ML, read_sequence, request_id)
    if study.resolve() != evidence.study:
        raise models_records._invalid_prefix()
    models_records._require_owned_path(study, layout.STUDY_FILE)
    with study_write.locked(study, study_write.RUN_ML, request_id, read_sequence=read_sequence, has_attempt=True) as write:
        spec = _owned_record(study, layout.STUDY_FILE)
        evaluator.refuse_protected(spec, stage="study")
        entries = [
            _owned_record(study, f"{write_journal.JOURNAL_DIR}/{name}") for name in layout.record_names(study, write_journal.JOURNAL_DIR)
        ]
        if read_sequence is not None and read_sequence < len(entries):
            raise write_journal.study_changed(read_sequence, len(entries), entries[read_sequence:])
        write.require_current()
        if (
            spec != evidence.spec or len(entries) != read_sequence or read_sequence < evidence.sequence
            or canonical.digest(entries[:evidence.sequence]) != evidence.journal_digest
        ):
            raise models_records._invalid_prefix()

        start = evidence.continuation["write_sequence"] + 1
        decision_id, = models_records._written_ids(
            entries[start - 2:start], study_write.DECIDE, evidence.continuation["request_id"], study_write.DECISION,
        )
        if decision_id != evidence.continuation["decision_id"]:
            raise models_records._invalid_prefix()
        offset = len(entries) - start
        if offset not in (0, 4):
            raise models_records._invalid_prefix()
        index = offset // 4
        if config_id != models_records._CONFIGURATIONS[index] or request_id != models_records.model_requests(spec, evidence.continuation)[index]:
            raise models_records._invalid_prefix()

        workload_ref = layout.tabular_workload_ref(spec)
        population = next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships")
        declaration = evidence.declaration
        expected_workload = artifacts.ref_of_bytes(
            "artifacts/workload.json", canonical.dumps(declaration), media_type="application/json", role=layout.TABULAR_WORKLOAD_ROLE,
        )
        if (
            workload_ref != expected_workload
            or population["path"] != "artifacts/memberships.csv" or population["media_type"] != "text/csv"
            or population["sha256"] != declaration["memberships"]["sha256"]
        ):
            raise models_records._invalid_prefix()
        models_records._owned_verified(study, workload_ref)
        if index:
            models_records._verify_baseline(study, spec, evidence, entries, start)
        claimed = _claimed_attempt(study, request_id, entries)
        preparation = evidence.preparation if index else None
        data = development.read(
            study, spec, declaration, expected_digest=evidence.development_sha256, read_verified=models_records._owned_verified,
        )
        return _record_fit(
            study, write, spec, workload_ref, config_id, request_id, data, declaration, preparation,
            variant=None, retry_of=None, bound=True, claimed=claimed,
        )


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
    declaration = canonical.loads(artifacts.read_verified(study, workload_ref))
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
    return _record_fit(
        study, write, spec, workload_ref, config_id, request_id, data, declaration, preparation,
        variant=variant, retry_of=retry_of,
    )


def _record_fit(
    study: Path, write: study_write.Write, spec: dict, workload_ref: dict, config_id: str, request_id: str,
    data: development.Development, declaration: Mapping, preparation: Preparation | None, *, variant: dict | None,
    retry_of: str | None, bound: bool = False, claimed: dict | None = None,
) -> tuple[dict, bool]:
    declared = variant or {"kind": config_id}
    targets = [row[declaration["target_column"]] for row in data.rows]
    references_csv = _csv(("row_id", "y_true"), zip(data.ids, targets, strict=True))
    effective_config = {
        "command": study_write.RUN_ML,
        "workload": spec["workload"],
        "mode": MODE,
        "partition": DEV,
        "configuration": {
            "id": config_id,
            "declared": {**declared, **({"preparation": preparation.manifest()} if preparation else {})},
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
    if variant is not None:
        effective_config["study_revision"] = revisions.identity(spec)
    code_environment = environment.code_environment()
    if claimed is not None:
        differs = requests.differences(
            requests.identity(claimed["effective_config"], claimed["code_environment"]), requests.identity(effective_config, code_environment),
        )
        if differs:
            raise requests.conflict(request_id, claimed["attempt_id"], differs)
        # A pending fit cannot already have an Attempt, even one of identical request identity.
        raise models_records._invalid_prefix()
    if not bound:
        recorded = attempts.replayed(study, write, request_id, effective_config, code_environment)
        if recorded is not None:
            return recorded, True
    if variant is not None:
        manifests = (layout.read_manifest(study, attempt_id) for attempt_id in layout.attempt_ids(study))
        variants.require_variant_slot(spec, manifests, config_id)

    def produce(recording: attempts.Recording) -> attempts.Produced:
        model = "linear" if declared["kind"] == "drop_group" else config_id
        predictions, parameters = _fit_development(data.rows, targets, data.folds, model, preparation)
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
        completed = {**effective_config, "effective_parameters": parameters}
        return attempts.Produced(inputs=[references_ref], outputs=[predictions_ref], effective_config=completed)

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
