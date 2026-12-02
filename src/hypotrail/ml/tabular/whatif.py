"""Replay the Study's verified out-of-fold Development predictions."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from ...core import canonical, evaluator, exposure, revisions, write_journal
from ...core import study as layout
from ...core.errors import IntegrityError, InvalidInputError
from ..partitions import DEV, PUBLIC_CHECK
from . import assess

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


def read(study: Path, assessments: Mapping[str, str], *, unit: str) -> dict | None:
    if not assessments:
        return None
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage=_STAGE)
    workload = layout.tabular_workload_ref(spec)
    _refuse_exposed(study, "assessment_ids", assessments.values())
    admitted = []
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
        admitted.append((name, observation, references))
    observed = None
    models = []
    for name, observation, references in admitted:
        _, current, predicted = assess.read_development_observations(study, observation, references, stage=_STAGE)
        if observed is not None and observed != current:
            raise IntegrityError("DATA_INTEGRITY", "The development Assessments do not share the same targets.", stage=_STAGE)
        observed = current
        models.append({"configuration": name, "predicted": predicted})
    return {"partition": DEV, "unit": unit, "observed": observed, "models": models}
