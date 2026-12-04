"""Replay the Study's verified out-of-fold Development predictions."""

from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from ...core import artifacts, canonical, evaluator, exposure, revisions, study_write, write_journal
from ...core import study as layout
from ...core.cite import fmt_number
from ...core.errors import IntegrityError, InvalidInputError
from ..partitions import DEV, PUBLIC_CHECK
from . import assess, development, diagnostics

_STAGE = "journey"


def _refuse_exposed(study: Path, field: str, identifiers) -> None:
    if any(set(identifiers).intersection(row.get(field, ())) for row in exposure.entries(study)):
        exposure.refuse_public_check(PUBLIC_CHECK, PUBLIC_CHECK)


def from_comparisons(
    study: Path, comparisons: Mapping[str, str], assessments: Mapping[str, str],
    journal: Sequence[Mapping],
) -> dict[str, dict]:
    """Open only the registered current Development Comparisons for the displayed pair."""
    wanted = set(comparisons.values())
    _refuse_exposed(study, "comparison_ids", wanted)
    written = {
        item["id"] for entry in journal if entry.get("phase") == write_journal.END and entry.get("outcome") == write_journal.COMPLETED
        for item in entry["written"] if item["kind"] == study_write.COMPARISON
    }
    admitted = wanted & written
    folder = study / layout.COMPARISONS_DIR
    records = {
        candidate.name: layout.read_record(study, f"{layout.COMPARISONS_DIR}/{candidate.name}/comparison.json")
        for candidate in folder.iterdir() if candidate.name in admitted and (candidate / "comparison.json").is_file()
    } if folder.is_dir() else {}
    if set(records) != wanted:
        raise InvalidInputError("COMPARISON_NOT_FOUND", "What if needs the registered development Comparisons.", stage=_STAGE)
    result = {}
    for name, identifier in comparisons.items():
        record = records[identifier]
        # Current comparison/1 stores partition provenance on its Assessments.
        exposure.refuse_public_check(PUBLIC_CHECK, record.get("partition"))
        control, candidate = assessments["mean_baseline"], assessments.get(name)
        roles = record["roles"]
        if (
            record.get("partition", DEV) != DEV or record.get("check_informed") or record["comparison_id"] != identifier
            or "tabular" not in record or record["comparability"]["status"] != "compatible"
            or (roles["control_assessment_id"], roles["candidate_assessment_id"]) != (control, candidate)
            or (record["left_assessment_id"], record["right_assessment_id"]) != (control, candidate)
            or record["tabular"]["models"]["control"]["configuration"] != "mean_baseline"
            or record["tabular"]["models"]["candidate"]["configuration"] != name
        ):
            raise InvalidInputError("OBSERVATIONS_INVALID", "What if needs Comparisons of the current development fits.", stage=_STAGE)
        result[name] = record
    return result


def comparison_summary(record: Mapping, *, reference: bool = False) -> dict:
    tabular = record["tabular"]
    model = tabular["models"]["control" if reference else "candidate"]
    return {
        "id": record["comparison_id"], "level": tabular["level"], "replicates": tabular["replicates"],
        "mae": {"point": model["mae"], **model["intervals"]["mae"]},
        "difference": None if reference else tabular["differences"]["mae"],
    }


# Verbatim out-of-fold model drafts from the pinned content/drafts.yaml.
_MODEL_DRAFTS = {
    "linear": (
        "Adopt the linear model. On the out-of-fold predictions of the {n} development rows "
        "its mean absolute error is {mae} {unit} against {reference} for the mean "
        "(paired difference {delta}, interval {low} to {high}). These predictions were "
        "used to choose, so the figures are development evidence and optimistic."
    ),
    "mean_baseline": (
        "Keep the mean as the model. On the out-of-fold predictions of the {n} development "
        "rows its mean absolute error is {reference} {unit} against {mae} for the linear "
        "model (paired difference of the linear model {delta}, interval {low} to "
        "{high}). These predictions were used to choose, so the figures are development "
        "evidence and optimistic."
    ),
}


def draft(record: Mapping, name: str, unit: str) -> dict | None:
    template = _MODEL_DRAFTS.get(name)
    if template is None:
        return None
    tabular = record["tabular"]
    delta = tabular["differences"]["mae"]
    restatement = template.format(
        n=fmt_number(record["coverage"]["paired"], "int"), unit=unit,
        mae=fmt_number(tabular["models"]["candidate"]["mae"], "f2"),
        reference=fmt_number(tabular["models"]["control"]["mae"], "f2"),
        delta=fmt_number(delta["point"], "f2"), low=fmt_number(delta["low"], "f2"), high=fmt_number(delta["high"], "f2"),
    )
    short_id = record["comparison_id"][:8]
    return {
        "proposable": True, "restatement": restatement,
        "rationale": f"Chosen by the junior in the companion's What if? view (result {short_id}).",
        "note": "Draft only: nothing was recorded. Proposing creates a proposal, not a decision.",
    }


def _split_limits(export, columns):
    group_column = next((name for name, column in columns.items() if column["role"] == "group_id"), None)
    if group_column is None:
        return None
    group_folds: dict = {}
    for row, fold in zip(export.cells(export.ids, (group_column,)), export.folds, strict=True):
        value = row[group_column]
        if value is not None:
            group_folds.setdefault(value, []).append(fold)
    shared = [folds for folds in group_folds.values() if len(set(folds)) > 1]
    return {"column": group_column, "shared_groups": len(shared), "validation_rows": sum(map(len, shared))} if shared else None


def _groups(study, spec, workload, digest, ids, observed, models):
    declaration = canonical.loads(artifacts.read_verified(study, workload))
    columns = declaration["columns"]
    feature_types = {name: column["type"] for name, column in columns.items() if column["role"] == "feature"}
    segments, numeric = diagnostics.residual_columns(feature_types)
    features = (segments + numeric)[:8]
    try:
        export = development.project(study, spec, declaration, expected_digest=digest)
        if set(export.ids) != set(ids):
            raise IntegrityError("DATA_INTEGRITY", "The replay and development groups use different rows.", stage=_STAGE)
        rows = export.cells(tuple(ids), tuple(features))
    except IntegrityError as error:
        if error.code == "DATA_MISSING":
            return
        raise
    values = {name: [item[name] for item in rows] for name in features}
    for model in models:
        residuals = np.asarray(observed) - np.asarray(model["predicted"])
        by_feature = [diagnostics.residual_groups(name, values[name], residuals, name in numeric) for name in features]
        for feature in by_feature:
            for group in feature["groups"]:
                if group["small_cell"]:
                    del group["mean_residual"]
                    del group["mae"]
        model["by_feature"] = by_feature
    return _split_limits(export, columns)


def read(study: Path, assessments: Mapping[str, str], *, unit: str) -> dict | None:
    if not assessments:
        return None
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage=_STAGE)
    workload = layout.tabular_workload_ref(spec)
    _refuse_exposed(study, "assessment_ids", assessments.values())
    admitted = []
    digests = set()
    for name, identifier in assessments.items():
        assessment = layout.find_assessment(study, identifier)
        if assessment is None:
            raise InvalidInputError("ASSESSMENT_NOT_FOUND", "What if needs the registered development Assessments.", stage=_STAGE)
        if assessment.get("check_informed"):
            exposure.refuse_public_check(PUBLIC_CHECK, PUBLIC_CHECK)
        observation, manifest, references = assess.development_observation_record(
            study, spec, assessment["observation_set_id"], stage=_STAGE,
        )
        config = manifest["effective_config"]
        if (
            assessment["study_revision"] != revisions.identity(spec) or assessment["references_ref"] != references
            or manifest["technical_status"] != "completed" or manifest["operation"] != "execute"
            or manifest["effective_config_digest"] != canonical.digest(config)
            or (config.get("protocol") or {}).get("protocol_digest") != spec["protocol_digest"]
            or workload is None or workload not in manifest["input_refs"]
            or config.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
            or (config.get("configuration") or {}).get("id") != name
            or observation["provenance"].get("configuration") != name
        ):
            raise InvalidInputError("OBSERVATIONS_INVALID", "What if needs Assessments of the current development fits.", stage=_STAGE)
        digest = (config.get("input_digests") or {}).get("dataset")
        digests.add(digest if isinstance(digest, str) else None)
        admitted.append((name, observation, references))
    observed = ids = None
    models = []
    for name, observation, references in admitted:
        current_ids, current, predicted = assess.read_development_observations(study, observation, references, stage=_STAGE)
        if observed is not None and (observed != current or ids != current_ids):
            raise IntegrityError("DATA_INTEGRITY", "The development Assessments do not share the same targets.", stage=_STAGE)
        observed, ids = current, current_ids
        models.append({"configuration": name, "predicted": predicted})
    split_limits = None
    if len(digests) == 1 and (digest := next(iter(digests))):
        split_limits = _groups(study, spec, workload, digest, ids, observed, models)
    return {"partition": DEV, "unit": unit, "observed": observed, "models": models, "split_limits": split_limits}
