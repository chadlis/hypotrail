"""Replay the Study's verified out-of-fold Development predictions."""

from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from ...core import artifacts, canonical, evaluator, exposure, revisions, write_journal
from ...core import study as layout
from ...core.cite import fmt_number
from ...core.errors import IntegrityError, InvalidInputError
from ..partitions import DEV, PUBLIC_CHECK
from . import assess, development, diagnostics

_STAGE = "journey"


def _refuse_exposed(study: Path, field: str, identifiers) -> None:
    if any(set(identifiers).intersection(row.get(field, ())) for row in exposure.entries(study)):
        exposure.refuse_public_check(PUBLIC_CHECK, PUBLIC_CHECK)


def from_comparisons(study: Path, candidates: Mapping[str, str], journal: Sequence[Mapping]) -> dict[str, dict]:
    """Bind the candidate Assessments to Comparisons completed in the captured journal."""
    _refuse_exposed(study, "comparison_ids", candidates.values())
    written = {
        item["id"] for entry in journal if entry.get("outcome") == write_journal.COMPLETED
        for item in entry["written"]
    }
    wanted = set(candidates.values()) & written
    records = {record["comparison_id"]: record for record in layout.comparison_records(study) if record["comparison_id"] in wanted}
    if wanted != set(candidates.values()) or set(records) != wanted:
        raise InvalidInputError("COMPARISON_NOT_FOUND", "What if needs the registered development Comparisons.", stage=_STAGE)
    result = {}
    for name, identifier in candidates.items():
        record = records[identifier]
        exposure.refuse_public_check(PUBLIC_CHECK, record["partition"])
        if record["partition"] != DEV or record.get("check_informed"):
            raise InvalidInputError("OBSERVATIONS_INVALID", "What if needs Comparisons on development rows.", stage=_STAGE)
        result[name] = record
    return result


def comparison_summary(record: Mapping, *, reference: bool = False) -> dict:
    tabular = record["tabular"]
    model = tabular["models"]["control" if reference else "candidate"]
    return {
        "id": record["comparison_id"], "level": tabular["level"],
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


def _groups(study, spec, workload, digest, ids, observed, models):
    declaration = canonical.loads(artifacts.read_verified(study, workload))
    columns = declaration["columns"]
    segments = [name for name, column in columns.items() if column["role"] == "feature"
                and column["type"] in diagnostics._SEGMENTS][:2]
    numeric = [name for name, column in columns.items() if column["role"] == "feature"
               and column["type"] in diagnostics._NUMERIC]
    features = (segments + numeric)[:8]
    if not features:
        return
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
        model["by_feature"] = [
            diagnostics._residual_groups(name, values[name], residuals, name in numeric) for name in features
        ]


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
    if len(digests) == 1 and (digest := next(iter(digests))):
        _groups(study, spec, workload, digest, ids, observed, models)
    return {"partition": DEV, "unit": unit, "observed": observed, "models": models}
