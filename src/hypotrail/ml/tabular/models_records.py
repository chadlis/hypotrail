"""Verify the recorded development prefix of the Models step."""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from hypotrail.core import artifacts, canonical, contracts, evaluator, exposure, revisions, scorers, study_write, write_journal
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import assess


_CONFIGURATIONS = ("mean_baseline", "linear")
_SCORERS = ("regression_mae_v1", "regression_rmse_v1")
_STAGE = "journey"
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class ModelEvidence(NamedTuple):
    """The IDs of one Attempt and its Assessment, when recorded."""

    attempt_id: str
    observation_set_id: str
    assessment_id: str | None


def model_requests(spec: Mapping, continuation: Mapping) -> tuple[str, ...]:
    """Derive one request per Configuration from the keeping revision and Decision."""
    identity = canonical.digest([spec["revision"], continuation["decision_id"]])
    return tuple(f"journey-models-{identity}-{configuration}" for configuration in _CONFIGURATIONS)


def _invalid_prefix() -> IntegrityError:
    return IntegrityError(
        "ARTIFACT_INTEGRITY", "The recorded development Models prefix could not be verified.", stage=_STAGE,
    )


def _written_ids(entries: Sequence[Mapping], command: str, request: str | None, *kinds: str) -> tuple[str, ...]:
    if len(entries) != 2:
        raise _invalid_prefix()
    begin, end = entries
    written = end.get("written") or ()
    if (
        begin["phase"] != write_journal.BEGIN or end["phase"] != write_journal.END
        or begin["command"] != command or end["command"] != command
        or begin["request_id"] != request or end["request_id"] != request
        or end.get("outcome") != write_journal.COMPLETED
        or tuple(item["kind"] for item in written) != kinds
        or any(not _ID.fullmatch(item["id"]) for item in written)
    ):
        raise _invalid_prefix()
    return tuple(item["id"] for item in written)


def _require_metadata_path(study: Path, relative: str) -> None:
    path = artifacts.resolve(study, relative)
    if path.resolve() != path or not path.is_file():
        raise _invalid_prefix()


def _attempt_references(
    study: Path, spec: dict, workload: dict, configuration: str, request: str,
    development_sha256: str, attempt_id: str, observation_set_id: str,
) -> dict:
    _require_metadata_path(study, layout.attempt_manifest_path(attempt_id))
    manifest = layout.read_manifest(study, attempt_id)
    effective = manifest["effective_config"]
    exposure.refuse_public_check(PUBLIC_CHECK, effective.get("partition"), (effective.get("bounds") or {}).get("fit_partition"))
    declared = effective.get("configuration") or {}
    protocol = {"protocol_id": spec["protocol_id"], "protocol_digest": spec["protocol_digest"]}
    if (
        manifest["attempt_id"] != attempt_id or manifest["request_id"] != request
        or manifest["technical_status"] != "completed" or manifest["operation"] != "execute"
        or manifest["mode"] != MODE or effective.get("mode") != MODE
        or manifest["effective_config_digest"] != canonical.digest(effective)
        or effective.get("workload") != spec["workload"] or effective.get("partition") != DEV
        or effective.get("protocol") != protocol or effective.get("input_digests", {}).get("dataset") != development_sha256
        or effective.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
        or declared.get("id") != configuration or (declared.get("declared") or {}).get("kind") != configuration
        or workload not in manifest["input_refs"]
    ):
        raise _invalid_prefix()

    observation_path = f"{layout.ATTEMPTS_DIR}/{attempt_id}/observation_set.json"
    refs = layout.observation_set_refs(manifest)
    if len(refs) != 1 or refs[0]["path"] != observation_path:
        raise _invalid_prefix()
    _require_metadata_path(study, observation_path)
    observation = canonical.loads(artifacts.read_verified(study, refs[0]))
    contracts.validate(observation)
    if (
        observation["observation_set_id"] != observation_set_id or observation["mode"] != MODE
        or observation["origin"] != "generated"
        or observation["provenance"] != {"produced_by": "hypotrail", "configuration": configuration, "partition": DEV}
    ):
        raise _invalid_prefix()
    references, _ = assess.development_sources(spec, observation, manifest, stage=_STAGE)
    return references


def _verify_assessment(
    study: Path, spec: dict, assessment_id: str, observation_set_id: str, references: dict, scorer: scorers.Scorer,
) -> None:
    folder = f"{layout.ASSESSMENTS_DIR}/{assessment_id}"
    relative = f"{folder}/assessment.json"
    _require_metadata_path(study, relative)
    record = layout.read_record(study, relative)
    if (
        record["assessment_id"] != assessment_id or record["observation_set_id"] != observation_set_id
        or record["study_revision"] != revisions.identity(spec) or record["references_ref"] != references
        or record["scorer"] != {"id": scorer.id, "version": scorer.version, "config_digest": scorer.config_digest}
        or record["per_item_ref"]["path"] != f"{folder}/per_item.csv"
    ):
        raise _invalid_prefix()


def models_progress(
    study: Path, spec: dict, entries: Sequence[Mapping], continuation: Mapping,
    *, development_sha256: str, scorer_id: str,
) -> tuple[ModelEvidence | None, ...]:
    """Read up to four exact successful Writes after the caller's applying Step 9 Decision.

    The caller selects that Decision and captures the journal before asking for this read.
    A partial result keeps the Observation set ID for an Assessment that has yet to run.
    Writes after the completed Models prefix are outside its evidence.
    """
    evaluator.refuse_protected(spec, stage=_STAGE)
    workload = layout.tabular_workload_ref(spec)
    offset = continuation.get("write_sequence")
    if (
        workload is None or scorer_id not in _SCORERS or not re.fullmatch(r"[0-9a-f]{64}", development_sha256 or "")
        or type(offset) is not int or not 0 < offset < len(entries)
        or continuation.get("question_id") != "journey:train_eda" or continuation.get("option_id") != "continue"
        or continuation.get("revision") != spec["revision"] or continuation.get("cited_ids") != [spec["revision"]]
        or not continuation.get("request_id")
    ):
        raise _invalid_prefix()

    decision_id, = _written_ids(
        entries[offset - 1:offset + 1], study_write.DECIDE, continuation["request_id"], study_write.DECISION,
    )
    if continuation.get("decision_id") != decision_id:
        raise _invalid_prefix()

    scorer = scorers.get(scorer_id)
    prefix = entries[offset + 1:offset + 9]
    progress = [None, None]
    for index, (configuration, request) in enumerate(zip(_CONFIGURATIONS, model_requests(spec, continuation), strict=True)):
        recorded = prefix[index * 4:index * 4 + 4]
        if not recorded:
            break
        attempt_id, observation_set_id = _written_ids(recorded[:2], study_write.RUN_ML, request, study_write.ATTEMPT, "observation_set")
        references = _attempt_references(study, spec, workload, configuration, request, development_sha256, attempt_id, observation_set_id)
        assessment_id = None
        if len(recorded) > 2:
            assessment_id, = _written_ids(recorded[2:], study_write.ASSESS, None, study_write.ASSESSMENT)
            _verify_assessment(study, spec, assessment_id, observation_set_id, references, scorer)
        progress[index] = ModelEvidence(attempt_id, observation_set_id, assessment_id)
    return tuple(progress)
