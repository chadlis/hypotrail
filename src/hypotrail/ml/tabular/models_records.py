"""Verify the recorded development prefix of the Models step."""

import os
import re
from contextlib import ExitStack
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hypotrail.core import artifacts, canonical, contracts, decisions, deviations, evaluator, exposure, lock, requests, revisions, scorers, study_write, write_journal
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import assess
from hypotrail.ml.tabular.exploration_records import preparation_receipts_match
from hypotrail.ml.tabular.study import SAMPLING_ROLE

if TYPE_CHECKING:
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.final_opening import OpeningChoice, OpeningStep


_CONFIGURATIONS = ("mean_baseline", "linear")
_SCORERS = ("regression_mae_v1", "regression_rmse_v1")
_STAGE = "journey"
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class ModelEvidence(NamedTuple):
    """The IDs of one Attempt and its Assessment, when recorded."""

    attempt_id: str
    observation_set_id: str
    assessment_id: str | None


class _RecordedModel(NamedTuple):
    ids: ModelEvidence
    observation: dict
    manifest: dict
    references: dict


class ModelsEvidence(NamedTuple):
    """Verified Models records and the framing inputs that authenticated them."""

    study: Path
    spec: dict
    declaration: Mapping
    preparation: "Preparation"
    development_sha256: str
    records: tuple[_RecordedModel | None, ...]
    continuation: Mapping
    scorer_id: str
    sequence: int
    journal_digest: str

    @property
    def progress(self) -> tuple[ModelEvidence | None, ...]:
        """Expose the IDs needed to resume an incomplete Models step."""
        return _progress(self.records)


def _progress(records: Sequence[_RecordedModel | None]) -> tuple[ModelEvidence | None, ...]:
    return tuple(record.ids if record is not None else None for record in records)


def model_requests(spec: Mapping, continuation: Mapping) -> tuple[str, ...]:
    """Derive one request per Configuration from the keeping revision and Decision."""
    identity = canonical.digest([spec["revision"], continuation["decision_id"]])
    return tuple(f"journey-models-{identity}-{configuration}" for configuration in _CONFIGURATIONS)


def _run_command(configuration: str, request_id: str) -> dict:
    return {"command": "run", "arguments": [
        "ml", f"--config={configuration}", f"--partition={DEV}", f"--request-id={request_id}",
    ]}


def pending_commands(evidence: ModelsEvidence, continuation: Mapping, measure: str) -> list[dict]:
    """Resume the four Models Writes from their verified prefix."""
    commands = []
    requests = model_requests(evidence.spec, continuation)
    for configuration, request, recorded in zip(_CONFIGURATIONS, requests, evidence.progress, strict=True):
        if recorded is None:
            commands.append(_run_command(configuration, request))
        if recorded is None or recorded.assessment_id is None:
            arguments = [f"--scorer=regression_{measure}_v1", f"--references={assess.REFERENCES_ID}"]
            if recorded is not None:
                arguments.append(f"--observations={recorded.observation_set_id}")
            commands.append({"command": "assess", "arguments": arguments})
    return commands


def fit_observation_id(study: Path, manifest: Mapping, *, read_sequence: int) -> str:
    """Return the ID minted by the verified Models fit receipt, without opening its Observation set."""
    _, entries = write_journal.since(study, read_sequence)
    attempt_id, observation_id = _written_ids(
        entries[:2], study_write.RUN_ML, manifest["request_id"], study_write.ATTEMPT, "observation_set",
    )
    if attempt_id != manifest["attempt_id"] or attempt_id == observation_id:
        raise _invalid_prefix()
    return observation_id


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


def _require_owned_path(study: Path, relative: str) -> Path:
    return artifacts.require_owned_path(study, relative, failure=_invalid_prefix)


def _open_owned(study: Path, relative: str):
    return artifacts.open_owned(study, relative, failure=_invalid_prefix)


def _owned_bytes(study: Path, relative: str) -> bytes:
    with _open_owned(study, relative) as source:
        return source.read()


def read_owned_verified(study: Path, ref: dict) -> bytes:
    """Read the pinned, singly linked Study file named by the verified reference."""
    return artifacts.verified_bytes(ref, _owned_bytes(study, ref["path"]))


def _require_frozen_inputs(study: Path, spec: Mapping) -> None:
    for entry in spec["artifacts"]:
        ref = entry["ref"]
        if ref["role"] in ("memberships", SAMPLING_ROLE):
            _require_owned_path(study, ref["path"])


def _attempt_observation(
    study: Path, spec: dict, workload: dict, configuration: str, request: str,
    development_sha256: str, attempt_id: str, observation_set_id: str, preparation: Mapping | None, *, owned_handles=False, variant: Mapping | None = None,
) -> tuple[dict, dict, dict, int]:
    _require_owned_path(study, layout.attempt_manifest_path(attempt_id))
    if owned_handles:
        manifest = canonical.loads(_owned_bytes(study, layout.attempt_manifest_path(attempt_id)))
        contracts.validate(manifest)
    else:
        manifest = layout.read_manifest(study, attempt_id)
    effective = manifest["effective_config"]
    exposure.refuse_public_check(PUBLIC_CHECK, effective.get("partition"), (effective.get("bounds") or {}).get("fit_partition"))
    if variant is not None and (
        canonical.dumps(effective.get("study_revision")) != canonical.dumps(revisions.identity(spec)) or manifest.get("retry_of") is not None
    ):
        raise _invalid_prefix()
    declared = dict(variant) if variant is not None else {"kind": configuration}
    if preparation is not None:
        declared["preparation"] = dict(preparation)
    expected_configuration = {"id": configuration, "declared": declared}
    counts = manifest.get("item_counts") or {}
    size = counts.get("produced")
    protocol = {"protocol_id": spec["protocol_id"], "protocol_digest": spec["protocol_digest"]}
    if (
        manifest["attempt_id"] != attempt_id or manifest["request_id"] != request
        or manifest["technical_status"] != "completed" or manifest["operation"] != "execute"
        or manifest["mode"] != MODE or effective.get("mode") != MODE
        or manifest["effective_config_digest"] != canonical.digest(effective)
        or effective.get("workload") != spec["workload"] or effective.get("partition") != DEV
        or effective.get("protocol") != protocol or effective.get("input_digests", {}).get("dataset") != development_sha256
        or effective.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
        or canonical.dumps(effective.get("configuration")) != canonical.dumps(expected_configuration)
        or workload not in manifest["input_refs"] or type(size) is not int or size < 1
        or counts != {"produced": size, "failed": 0, "missing": 0}
    ):
        raise _invalid_prefix()

    observation_path = f"{layout.ATTEMPTS_DIR}/{attempt_id}/observation_set.json"
    refs = layout.observation_set_refs(manifest)
    if len(refs) != 1 or refs[0]["path"] != observation_path:
        raise _invalid_prefix()
    _require_owned_path(study, observation_path)
    read_verified = read_owned_verified if owned_handles else artifacts.read_verified
    observation = canonical.loads(read_verified(study, refs[0]))
    contracts.validate(observation)
    if (
        observation["observation_set_id"] != observation_set_id or observation["mode"] != MODE
        or observation["origin"] != "generated"
        or observation["provenance"] != {"produced_by": "hypotrail", "configuration": configuration, "partition": DEV}
    ):
        raise _invalid_prefix()
    references, population = assess.development_sources(spec, observation, manifest, stage=_STAGE)
    if (
        manifest["input_refs"] != [workload, population, references]
        or manifest["output_refs"] != [*observation["raw_refs"], observation["normalized_ref"], refs[0]]
        or observation["raw_refs"][0]["role"] != "predictions" or observation["normalized_ref"]["role"] != "observations"
    ):
        raise _invalid_prefix()
    return observation, manifest, references, size


def _read_assessment(source_file, assessment_id: str, observation_set_id: str, summary: dict) -> dict:
    # The DEV link is near the front of this canonical record, before any rescoring entries.
    # Use one unbuffered file so neither preflight nor reopening can consume an unrelated body.
    head = bytearray()
    with source_file as source:
        def take() -> bytes:
            byte = source.read(1)
            if not byte:
                raise _invalid_prefix()
            head.extend(byte)
            return byte

        def expect(token: bytes) -> None:
            for byte in token:
                if take()[0] != byte:
                    raise _invalid_prefix()

        expect(canonical.dumps({"assessment_id": assessment_id}).removesuffix(b"}") + b',"c')
        if (branch := take()) == b"h":
            expect(b'eck_informed":true,"counts":')
        elif branch == b"o":
            expect(b'unts":')
        else:
            raise _invalid_prefix()
        expect(canonical.dumps(summary["counts"]) + b',"kind":' + canonical.dumps(summary["kind"]))
        expect(b',"limitations":' + canonical.dumps(summary["limitations"]) + b',"metrics":[')
        for index, metric in enumerate(summary["metrics"]):
            if index:
                expect(b",")
            expect(canonical.dumps(metric).removesuffix(b"null}"))
            start = len(head)
            while take() in b"-+0123456789.eE":
                if len(head) - start > 32:
                    raise _invalid_prefix()
            if head[-1] != ord("}") or len(head) == start + 1:
                raise _invalid_prefix()
            number = bytes(head[start:-1])
            try:
                if canonical.dumps(canonical.loads(number)) != number:
                    raise _invalid_prefix()
            except InvalidInputError:
                raise _invalid_prefix() from None

        expect(b'],"observation_set_id":' + canonical.dumps(observation_set_id) + b",")
        record = canonical.loads(bytes(head) + source.read())
    contracts.validate(record)
    return record


def _verify_assessment(
    study: Path, spec: dict, assessment_id: str, observation_set_id: str, references: dict, scorer: scorers.Scorer,
    size: int, *, owned_handles=False,
) -> dict:
    folder = f"{layout.ASSESSMENTS_DIR}/{assessment_id}"
    path = _require_owned_path(study, f"{folder}/assessment.json")
    shape = assess.development_summary(
        scorer, size, spec["primary_metric"]["unit"], {"mae": None, "rmse": None, "mean_residual": None},
    )
    source = _open_owned(study, f"{folder}/assessment.json") if owned_handles else path.open("rb", buffering=0)
    record = _read_assessment(source, assessment_id, observation_set_id, shape)
    if (
        record["assessment_id"] != assessment_id or record["observation_set_id"] != observation_set_id
        or record["study_revision"] != revisions.identity(spec) or record["references_ref"] != references
        or record["scorer"] != {"id": scorer.id, "version": scorer.version, "config_digest": scorer.config_digest}
        or record["rescoring"] is not None or record["per_item_ref"]["path"] != f"{folder}/per_item.csv"
    ):
        raise _invalid_prefix()
    return record


def models_progress(
    study: Path, spec: dict, entries: Sequence[Mapping], continuation: Mapping,
    *, development_sha256: str, scorer_id: str, linear_preparation: Mapping,
) -> tuple[ModelEvidence | None, ...]:
    """Read up to four exact successful Writes after the caller's applying Step 9 Decision.

    The caller selects that Decision and the verified linear preparation before this read.
    A partial result keeps the Observation set ID for an Assessment that has yet to run.
    Writes after the completed Models prefix are outside its evidence.
    """
    return _progress(_recorded_models(
        study, spec, entries, continuation, development_sha256=development_sha256,
        scorer_id=scorer_id, linear_preparation=linear_preparation,
    ))


def _recorded_models(
    study: Path, spec: dict, entries: Sequence[Mapping], continuation: Mapping,
    *, development_sha256: str, scorer_id: str, linear_preparation: Mapping, owned_handles=False,
) -> tuple[_RecordedModel | None, ...]:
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
    models = [None, None]
    seen = {decision_id}
    for index, (configuration, request) in enumerate(zip(_CONFIGURATIONS, model_requests(spec, continuation), strict=True)):
        recorded = prefix[index * 4:index * 4 + 4]
        if not recorded:
            break
        attempt_id, observation_set_id = _written_ids(recorded[:2], study_write.RUN_ML, request, study_write.ATTEMPT, "observation_set")
        if attempt_id == observation_set_id or not seen.isdisjoint((attempt_id, observation_set_id)):
            raise _invalid_prefix()
        seen.update((attempt_id, observation_set_id))
        preparation = linear_preparation if configuration == "linear" else None
        observation, manifest, references, size = _attempt_observation(
            study, spec, workload, configuration, request, development_sha256, attempt_id, observation_set_id, preparation, owned_handles=owned_handles,
        )
        assessment_id = None
        if len(recorded) > 2:
            assessment_id, = _written_ids(recorded[2:], study_write.ASSESS, None, study_write.ASSESSMENT)
            if assessment_id in seen:
                raise _invalid_prefix()
            seen.add(assessment_id)
            _verify_assessment(study, spec, assessment_id, observation_set_id, references, scorer, size, owned_handles=owned_handles)
        models[index] = _RecordedModel(ModelEvidence(attempt_id, observation_set_id, assessment_id), observation, manifest, references)
    return tuple(models)


def models_evidence(
    study: Path, spec: dict, declaration: Mapping, entries: Sequence[Mapping], continuation: Mapping,
    *, preparation: Mapping, evidence: tuple[tuple[str, Mapping], Mapping[str, tuple[str, Mapping]]],
    kept_uncertain: Sequence[str], measure: str, development_sha256: str, owned_handles=False,
) -> ModelsEvidence:
    """Verify the Models prefix from the journey's already selected framing evidence.

    The caller supplies the applying Preparation and Continue Decisions, the frozen declaration,
    chosen measure and features, and verified Quality and Distribution records. This handoff
    does not rediscover those selections.
    """
    from hypotrail.ml.tabular.configuration import Preparation, draft_from_verified_evidence

    evaluator.refuse_protected(spec, stage=_STAGE)
    quality, distributions = evidence
    _, quality_record = quality
    selected = (quality, *distributions.values())
    cited = {identifier for identifier, _ in selected}
    memberships = next((entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == "memberships"), None)
    offset = preparation.get("write_sequence")
    continuation_offset = continuation.get("write_sequence")
    if (
        type(offset) is not int or type(continuation_offset) is not int
        or not 0 < offset < continuation_offset < len(entries)
        or not preparation.get("request_id")
        or preparation.get("question_id") != "journey:preprocessing"
        or preparation.get("revision") != spec["revision"] or preparation.get("option_id") not in ("draft", "default")
        or sorted(preparation.get("cited_ids") or ()) != sorted({spec["revision"], *cited})
        or memberships is None or measure not in declaration["error_metrics"]
        or quality_record.get("study_revision") != spec["revision"]
        or quality_record.get("development_sha256") != development_sha256
        or quality_record.get("membership_sha256") != memberships["sha256"]
    ):
        raise _invalid_prefix()
    decision_id, = _written_ids(
        entries[offset - 1:offset + 1], study_write.DECIDE, preparation["request_id"], study_write.DECISION,
    )
    if decision_id != preparation.get("decision_id"):
        raise _invalid_prefix()
    if not preparation_receipts_match(entries[:offset - 1], evidence):
        raise _invalid_prefix()
    _require_frozen_inputs(study, spec)
    draft = draft_from_verified_evidence(study, spec, declaration, evidence, kept_uncertain)
    declared = Preparation.from_workload(declaration, kept_uncertain=kept_uncertain)
    linear = declared.with_adopted(draft, preparation["option_id"], cited)
    records = _recorded_models(
        study, spec, entries, continuation, development_sha256=development_sha256,
        scorer_id=f"regression_{measure}_v1", linear_preparation=linear.manifest(), owned_handles=owned_handles,
    )
    return ModelsEvidence(
        study.resolve(), spec, declaration, linear, development_sha256, records, dict(continuation), f"regression_{measure}_v1",
        len(entries), canonical.digest(entries),
    )


def _require_fresh_ids(previous: Sequence[Mapping], *identifiers: str) -> None:
    if len(set(identifiers)) != len(identifiers) or any(
        item["id"] in identifiers for entry in previous for item in entry.get("written", ())
    ):
        raise _invalid_prefix()


def _verify_baseline(study: Path, spec: dict, evidence: ModelsEvidence, entries: Sequence[Mapping], start: int) -> None:
    """Verify the completed baseline run and its linked Assessment before the next Models writer."""
    prefix = entries[start:start + 4]
    requests = model_requests(spec, evidence.continuation)
    workload = layout.tabular_workload_ref(spec)
    scorer = scorers.get(evidence.scorer_id)
    baseline, baseline_observations = _written_ids(
        prefix[:2], study_write.RUN_ML, requests[0], study_write.ATTEMPT, "observation_set",
    )
    earlier, = _written_ids(prefix[2:4], study_write.ASSESS, None, study_write.ASSESSMENT)
    _require_fresh_ids(entries[:start], baseline, baseline_observations, earlier)
    _, _, refs, size = _attempt_observation(
        study, spec, workload, _CONFIGURATIONS[0], requests[0], evidence.development_sha256,
        baseline, baseline_observations, None, owned_handles=True,
    )
    _verify_assessment(study, spec, earlier, baseline_observations, refs, scorer, size, owned_handles=True)


def require_model_study(study: Path, evidence: ModelsEvidence) -> None:
    """Refuse a fit for a different Study before entering its ordinary writer."""
    if study.resolve() != evidence.study:
        raise _invalid_prefix()
    _require_owned_path(study, layout.STUDY_FILE)


def _owned_record(study: Path, relative: str) -> dict:
    record = canonical.loads(_owned_bytes(study, relative))
    contracts.validate(record)
    return record


def read_exposure_record(study: Path, relative: str) -> dict:
    """Verify the owned metadata path and the identity the Exposure or freeze record carries."""
    path = Path(relative)
    if path.parent == Path(exposure.JOURNAL_DIR):
        position, _, identifier = path.name.removesuffix(".json").partition("-")
        if not path.name.endswith(".json") or not position.isascii() or not position.isdecimal() or not _ID.fullmatch(identifier):
            raise _invalid_prefix()
        kind, key = "exposure", "entry_id"
    else:
        number = path.parent.name
        if not number.isascii() or not number.isdecimal() or relative != exposure.freeze_path(int(number)):
            raise _invalid_prefix()
        kind, key, identifier = "freeze", "revision_number", int(number)
    record = _owned_record(study, relative)
    if record.get("kind") != kind or record[key] != identifier:
        raise _invalid_prefix()
    return record


def _owned_claim(study: Path, relative: str, kind: str, identifier: str) -> dict:
    if not _ID.fullmatch(identifier):
        raise _invalid_prefix()
    record = _owned_record(study, relative)
    if record.get("kind") != kind or record[f"{kind}_id"] != identifier:
        raise _invalid_prefix()
    return record


def _owned_record_names(study: Path, folder: str) -> list[str]:
    """List record names in one owned journal directory without following a link."""
    if Path(folder).name != folder or folder in ("", ".", ".."):
        raise _invalid_prefix()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as opened:
            root = os.open(study.resolve(), flags)
            opened.callback(os.close, root)
            try:
                directory = os.open(folder, flags, dir_fd=root)
            except FileNotFoundError:
                return []
            opened.callback(os.close, directory)
            return sorted(name for name in os.listdir(directory) if name.endswith(".json") and not name.startswith("."))
    except OSError:
        raise _invalid_prefix() from None


def owned_journal(study: Path) -> list[dict]:
    folder = write_journal.JOURNAL_DIR
    return [_owned_record(study, f"{folder}/{name}") for name in _owned_record_names(study, folder)]


def owned_decisions(study: Path) -> list[dict]:
    records = []
    for name in layout.record_names(study, decisions.DECISIONS_DIR):
        identifier = name.removesuffix(".json").partition("-")[2]
        records.append(_owned_claim(study, f"{decisions.DECISIONS_DIR}/{name}", study_write.DECISION, identifier))
    return records


def owned_request_owner(study, request_id, entries, records):
    for row in records:
        if row["request_id"] == request_id:
            return study_write.DECISION, row
    for identifier in layout.attempt_ids(study):
        row = _owned_claim(study, layout.attempt_manifest_path(identifier), study_write.ATTEMPT, identifier)
        if row["request_id"] == request_id:
            return study_write.ATTEMPT, identifier
    for name in layout.record_names(study, deviations.DEVIATIONS_DIR):
        identifier = name.removesuffix(".json").partition("-")[2]
        row = _owned_claim(study, f"{deviations.DEVIATIONS_DIR}/{name}", study_write.DECLARED_DEVIATION, identifier)
        if row["request_id"] == request_id:
            return study_write.DECLARED_DEVIATION, identifier
    if (identifier := study_write.exploration_in(entries, request_id)) is not None:
        return study_write.EXPLORATION, identifier
    return None


def owned_decision_claim(study, request_id, entries, records):
    """Resolve the exact request before opening proposal evidence."""
    owner = owned_request_owner(study, request_id, entries, records)
    if owner is None:
        return None
    kind, record = owner
    if kind == study_write.ATTEMPT:
        raise requests.conflict_with_an_attempt(request_id, record, study_write.DECIDE)
    if kind == study_write.DECLARED_DEVIATION:
        raise requests.conflict_with_a_declared_deviation(request_id, record)
    if kind == study_write.EXPLORATION:
        raise requests.conflict_with_an_exploration(request_id, record)
    if not decisions.receipt_matches(entries, record):
        raise _invalid_prefix()
    return record


def refuse_claimed_fit(claimed: dict, request_id: str, effective_config: dict, code_environment: dict) -> None:
    """Refuse an Attempt outside the Models prefix without opening its input or output artifacts."""
    differs = requests.differences(
        requests.identity(claimed["effective_config"], claimed["code_environment"]), requests.identity(effective_config, code_environment),
    )
    if differs:
        raise requests.conflict(request_id, claimed["attempt_id"], differs)
    # A pending fit cannot already have an Attempt, even one of identical request identity.
    raise _invalid_prefix()


def _fit_snapshot(
    study: Path, write: study_write.Write, evidence: ModelsEvidence, partition: str, retry_of: str | None,
    read_sequence: int | None,
) -> tuple[dict, list[dict]]:
    if study.resolve() != evidence.study or partition != DEV or retry_of is not None:
        raise _invalid_prefix()
    spec = _owned_record(study, layout.STUDY_FILE)
    evaluator.refuse_protected(spec, stage="study")
    entries = owned_journal(study)
    if read_sequence is not None and read_sequence < len(entries):
        raise write_journal.study_changed(read_sequence, len(entries), entries[read_sequence:])
    write.require_current()
    if (
        spec != evidence.spec or len(entries) != read_sequence or read_sequence < evidence.sequence
        or canonical.digest(entries[:evidence.sequence]) != evidence.journal_digest
    ):
        raise _invalid_prefix()

    return spec, entries


def _fit_workload(study: Path, spec: dict, evidence: ModelsEvidence) -> dict:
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
        raise _invalid_prefix()
    read_owned_verified(study, workload_ref)
    return workload_ref


def pending_fit(
    study: Path, write: study_write.Write, evidence: ModelsEvidence, config_id: str, partition: str, request_id: str,
    retry_of: str | None, read_sequence: int | None,
) -> tuple[dict, dict | None]:
    """Authenticate the next Models fit and check its request namespace under the ordinary writer lock."""
    spec, entries = _fit_snapshot(study, write, evidence, partition, retry_of, read_sequence)
    start = evidence.continuation["write_sequence"] + 1
    decision_id, = _written_ids(
        entries[start - 2:start], study_write.DECIDE, evidence.continuation["request_id"], study_write.DECISION,
    )
    if decision_id != evidence.continuation["decision_id"]:
        raise _invalid_prefix()
    offset = len(entries) - start
    if offset not in (0, 4):
        raise _invalid_prefix()
    index = offset // 4
    if config_id != _CONFIGURATIONS[index] or request_id != model_requests(spec, evidence.continuation)[index]:
        raise _invalid_prefix()

    workload_ref = _fit_workload(study, spec, evidence)
    if index:
        _verify_baseline(study, spec, evidence, entries, start)
    # The request identity includes Development reference bytes. Keep only the metadata
    # here; the fit compares identities after it computes the reference digest.
    claimed = write.replay_attempt(lambda record: None, read_claim=_owned_claim, entries=entries)
    return workload_ref, claimed


def assess_model(
    study: Path, evidence: ModelsEvidence, observation_set_id: str, scorer_id: str, references_id: str,
    *, read_sequence: int,
) -> dict:
    """Score the Observation just minted by the pending Models run, under the ordinary Assessment lock."""
    from hypotrail.ml.assess import assess as score

    if Path(study).resolve() != evidence.study:
        raise _invalid_prefix()
    return score(study, observation_set_id, scorer_id, references_id, read_sequence=read_sequence, _models_evidence=evidence)


def assess_model_locked(
    study: Path, write: study_write.Write, spec: dict, evidence: ModelsEvidence, observation_set_id: str,
    scorer: scorers.Scorer, references_id: str, read_sequence: int | None,
) -> dict:
    """Internal Models path of the Assessment writer after it checks the current sequence under lock."""
    if study.resolve() != evidence.study or scorer.id != evidence.scorer_id or references_id != assess.REFERENCES_ID:
        raise _invalid_prefix()
    evaluator.refuse_protected(spec, stage="study")
    entries = write_journal.entries(study)
    if (
        spec != evidence.spec or len(entries) != read_sequence or read_sequence < evidence.sequence
        or canonical.digest(entries[:evidence.sequence]) != evidence.journal_digest
    ):
        raise _invalid_prefix()
    start = evidence.continuation["write_sequence"] + 1
    decision_id, = _written_ids(
        entries[start - 2:start], study_write.DECIDE, evidence.continuation["request_id"], study_write.DECISION,
    )
    if decision_id != evidence.continuation["decision_id"]:
        raise _invalid_prefix()
    prefix = entries[start:]
    if len(prefix) not in (2, 6):
        raise _invalid_prefix()
    requests = model_requests(spec, evidence.continuation)
    index = len(prefix) // 4
    workload = layout.tabular_workload_ref(spec)
    attempt_id, minted = _written_ids(prefix[-2:], study_write.RUN_ML, requests[index], study_write.ATTEMPT, "observation_set")
    if minted != observation_set_id:
        raise _invalid_prefix()
    _require_fresh_ids(entries[:-2], attempt_id, minted)
    if index:
        _verify_baseline(study, spec, evidence, entries, start)
    observation, manifest, references, size = _attempt_observation(
        study, spec, workload, _CONFIGURATIONS[index], requests[index], evidence.development_sha256,
        attempt_id, minted, evidence.preparation.manifest() if index else None, owned_handles=True,
    )
    for ref in (observation["population_ref"], *observation["raw_refs"], observation["normalized_ref"], references):
        _require_owned_path(study, ref["path"])
    return assess.publish_development_assessment(
        study, write, spec, observation, manifest, references, scorer, first_count=size, read_verified=read_owned_verified,
        read_exposure=read_exposure_record,
    )


def models_diagnostics(evidence: ModelsEvidence) -> dict:
    """Calculate Development diagnostics of a verified and complete Models prefix."""
    from hypotrail.ml.tabular import diagnostics

    evaluator.refuse_protected(evidence.spec, stage=_STAGE)
    baseline, linear = evidence.records
    if baseline is None or linear is None or baseline.ids.assessment_id is None or linear.ids.assessment_id is None:
        raise _invalid_prefix()
    _require_frozen_inputs(evidence.study, evidence.spec)
    for model in (baseline, linear):
        for ref in (*model.observation["raw_refs"], model.observation["normalized_ref"], model.references):
            _require_owned_path(evidence.study, ref["path"])
    return diagnostics.read_verified_development(
        evidence.study, evidence.spec, evidence.declaration, evidence.preparation,
        digest=evidence.development_sha256, linear=(linear.observation, linear.references),
        baseline=(baseline.observation, baseline.references), read_verified=read_owned_verified,
    )


class VariantFit(NamedTuple):
    attempt_id: str
    observation_set_id: str


class _RecordedVariant(NamedTuple):
    ids: VariantFit
    observation: dict
    manifest: dict
    references: dict


class VariantEvidence(NamedTuple):
    """A pending fit selected by the current applying Step 11 Decision."""

    models: ModelsEvidence
    decision: dict
    chosen: tuple[str, ...]
    fits: tuple[VariantFit, ...]


class ChoiceEvidence(NamedTuple):
    """The verified Variants evidence authorizing the pending Model choice Comparisons."""

    variant: VariantEvidence
    commands: list[dict]


def pending_choice(evidence: ModelsEvidence, selection: Mapping) -> ChoiceEvidence | None:
    """Schedule Comparisons only immediately after the selected Assessment and Comparison prefix."""
    chosen = selection["adopted"]
    fits = selection.get("fits", ())
    assessments = selection.get("assessments", ())
    if not chosen or len(assessments) != len(fits) or len(fits) != len(chosen):
        return None
    decision = selection["decision"]
    completed = len(selection.get("comparisons", ()))
    if completed > len(fits) or evidence.sequence != decision["write_sequence"] + 1 + 4 * len(fits) + 2 * completed:
        return None
    baseline, linear = (item.assessment_id for item in evidence.progress)
    commands = [
        {"command": "compare", "arguments": [f"--control={baseline}", f"--candidate={candidate}"]}
        for candidate in (linear, *assessments)[completed:]
    ]
    return ChoiceEvidence(VariantEvidence(evidence, decision, chosen, fits), commands)


def pending_variant(evidence: ModelsEvidence, selection: Mapping) -> VariantEvidence | None:
    chosen = selection.get("adopted", ())
    fits = selection.get("fits", ())
    if len(fits) >= len(chosen):
        return None
    decision = selection["decision"]
    if evidence.sequence != decision["write_sequence"] + 1 + 2 * len(fits):
        return None
    return VariantEvidence(evidence, decision, chosen, fits)


def variant_commands(evidence: VariantEvidence) -> list[dict]:
    requests = variant_requests(evidence.models.spec, evidence.decision, evidence.chosen)
    start = len(evidence.fits)
    return [_run_command(configuration, request) for configuration, request in zip(evidence.chosen[start:], requests[start:], strict=True)]


def pending_variant_assessment(
    evidence: ModelsEvidence, selection: Mapping,
) -> tuple[VariantEvidence, list[dict]] | None:
    """Schedule Assessments only while the selected fits and Assessment prefix end at this cursor."""
    chosen = selection["adopted"]
    fits = selection.get("fits", ())
    assessments = selection.get("assessments", ())
    if len(fits) != len(chosen) or len(assessments) >= len(fits):
        return None
    decision = selection["decision"]
    if evidence.sequence != decision["write_sequence"] + 1 + 2 * (len(fits) + len(assessments)):
        return None
    commands = [
        {"command": "assess", "arguments": [
            f"--observations={fit.observation_set_id}", f"--scorer={evidence.scorer_id}", f"--references={assess.REFERENCES_ID}",
        ]}
        for fit in fits[len(assessments):]
    ]
    return VariantEvidence(evidence, decision, chosen, fits), commands


def variant_requests(spec: Mapping, decision: Mapping, chosen: Sequence[str]) -> tuple[str, ...]:
    """Derive a request for each ordered slot of the recorded Variants selection."""
    return tuple(
        "journey-variant-" + canonical.digest([spec["revision"], decision["decision_id"], decision["option_id"], slot, configuration])
        for slot, configuration in enumerate(chosen, 1)
    )


def _variant_preparation(evidence: ModelsEvidence, variant: Mapping) -> "Preparation":
    preparation = evidence.preparation
    if variant["kind"] != "drop_group":
        return preparation
    inputs = {*preparation.numeric, *preparation.categorical}
    removed = {name for name in inputs if evidence.declaration["columns"][name].get("group") == variant["group"]}
    if not removed or removed == inputs:
        raise _invalid_prefix()
    # T15a removes these predictors from the design; the adopted fold plan stays
    # tied to the same Development evidence used to construct the linear model.
    return replace(preparation, **{
        field: tuple(name for name in getattr(preparation, field) if name not in removed)
        for field in ("numeric", "categorical", "log_transform", "missing_indicators")
    })


def variant_fit_receipts(
    evidence: ModelsEvidence, entries: Sequence[Mapping], decision: Mapping, chosen: Sequence[str],
) -> tuple[VariantFit, ...]:
    """Read the exact fit prefix after the caller's authenticated applying Variants Decision."""
    return tuple(record.ids for record in _variant_fit_records(evidence, entries, decision, chosen))


def _variant_fit_records(
    evidence: ModelsEvidence, entries: Sequence[Mapping], decision: Mapping, chosen: Sequence[str],
) -> tuple[_RecordedVariant, ...]:
    from hypotrail.ml.tabular import variants

    evaluator.refuse_protected(evidence.spec, stage=_STAGE)
    if (
        decision["revision"] != evidence.spec["revision"] or decision["question_id"] != "journey:model_variant"
        or decision["option_id"] != variants.variant_choice_id(evidence.declaration, chosen)
        or not decisions.receipt_matches(entries, decision)
    ):
        raise _invalid_prefix()
    fits = []
    start = decision["write_sequence"] + 1
    for slot, (configuration, request) in enumerate(zip(chosen, variant_requests(evidence.spec, decision, chosen), strict=True)):
        offset = start + 2 * slot
        positions = [i for i, entry in enumerate(entries) if entry.get("request_id") == request]
        if not positions:
            continue
        if slot != len(fits) or positions not in ([offset], [offset, offset + 1]):
            raise _invalid_prefix()
        begin = entries[offset]
        if begin["phase"] != write_journal.BEGIN or begin["command"] != study_write.RUN_ML:
            raise _invalid_prefix()
        if len(positions) == 1:
            continue
        end = entries[offset + 1]
        if end["phase"] == write_journal.END and end["command"] == study_write.RUN_ML and end.get("outcome") in (
            write_journal.FAILED, write_journal.REFUSED,
        ):
            continue
        attempt_id, observation_id = _written_ids(entries[offset:offset + 2], study_write.RUN_ML, request, study_write.ATTEMPT, "observation_set")
        _require_fresh_ids(entries[:offset], attempt_id, observation_id)
        _require_fresh_ids(entries[offset + 2:], attempt_id, observation_id)
        variant = variants.declared_variant(evidence.declaration, configuration)
        observation, manifest, references, size = _attempt_observation(
            evidence.study, evidence.spec, layout.tabular_workload_ref(evidence.spec), configuration, request,
            evidence.development_sha256, attempt_id, observation_id, _variant_preparation(evidence, variant).manifest(),
            owned_handles=True, variant=variant,
        )
        expected = evidence.records[1].references
        if size != evidence.declaration["memberships"][DEV] or any(
            references[field] != expected[field] for field in ("sha256", "size_bytes", "media_type", "role")
        ):
            raise _invalid_prefix()
        for ref in (*observation["raw_refs"], observation["normalized_ref"], references):
            _require_owned_path(evidence.study, ref["path"])
        fits.append(_RecordedVariant(VariantFit(attempt_id, observation_id), observation, manifest, references))
    return tuple(fits)


def _next_receipt(entries: Sequence[Mapping], offset: int, command: str, kind: str) -> str | None:
    pair = entries[offset:offset + 2]
    if not pair or pair[0]["command"] != command:
        return None
    if pair[0]["phase"] != write_journal.BEGIN or pair[0].get("request_id") is not None:
        raise _invalid_prefix()
    if len(pair) == 1:
        return None
    if (
        pair[1]["phase"] == write_journal.END and pair[1]["command"] == command
        and pair[1].get("request_id") is None and pair[1].get("outcome") in (write_journal.FAILED, write_journal.REFUSED)
        and not pair[1].get("written")
    ):
        return None
    identifier, = _written_ids(pair, command, None, kind)
    _require_fresh_ids(entries[:offset], identifier)
    _require_fresh_ids(entries[offset + 2:], identifier)
    return identifier


def variant_assessment_receipts(
    evidence: ModelsEvidence, entries: Sequence[Mapping], decision: Mapping, fits: Sequence[VariantFit],
) -> tuple[str, ...]:
    """Read ordered Assessments immediately after all authenticated selected fits."""
    evaluator.refuse_protected(evidence.spec, stage=_STAGE)
    results = []
    start = decision["write_sequence"] + 1 + 2 * len(fits)
    for slot, fit in enumerate(fits):
        offset = start + 2 * slot
        assessment_id = _next_receipt(entries, offset, study_write.ASSESS, study_write.ASSESSMENT)
        if assessment_id is None:
            break
        # Step 11 authenticated these shared Reference metadata and each fit's owned path.
        references = {**evidence.records[1].references, "path": f"{layout.ATTEMPTS_DIR}/{fit.attempt_id}/references.csv"}
        _verify_assessment(
            evidence.study, evidence.spec, assessment_id, fit.observation_set_id, references,
            scorers.get(evidence.scorer_id), evidence.declaration["memberships"][DEV], owned_handles=True,
        )
        _require_owned_path(evidence.study, f"{layout.ASSESSMENTS_DIR}/{assessment_id}/per_item.csv")
        results.append(assessment_id)
    return tuple(results)


def choice_comparison_receipts(
    evidence: ModelsEvidence, entries: Sequence[Mapping], decision: Mapping, chosen: Sequence[str], assessments: Sequence[str],
) -> tuple[str, ...]:
    """Read only the Comparison manifests linked to the verified current-revision Assessments."""
    return tuple(record["comparison_id"] for record in _choice_comparison_records(evidence, entries, decision, chosen, assessments))


def _choice_comparison_records(
    evidence: ModelsEvidence, entries: Sequence[Mapping], decision: Mapping, chosen: Sequence[str], assessments: Sequence[str],
) -> tuple[dict, ...]:
    evaluator.refuse_protected(evidence.spec, stage=_STAGE)
    if not chosen or len(chosen) != len(assessments) or decision["revision"] != evidence.spec["revision"]:
        raise _invalid_prefix()
    control, linear = (record.ids.assessment_id for record in evidence.records)
    start = decision["write_sequence"] + 1 + 4 * len(chosen)
    results = []
    size = evidence.declaration["memberships"][DEV]
    for slot, (name, candidate) in enumerate(zip(("linear", *chosen), (linear, *assessments), strict=True)):
        identifier = _next_receipt(entries, start + 2 * slot, study_write.COMPARE, study_write.COMPARISON)
        if identifier is None:
            break
        folder = f"{layout.COMPARISONS_DIR}/{identifier}"
        record = _owned_record(evidence.study, f"{folder}/comparison.json")
        models = record.get("tabular", {}).get("models", {})
        if (
            record.get("comparison_id") != identifier
            or record.get("left_assessment_id") != control or record.get("right_assessment_id") != candidate
            or record.get("roles") != {"control_assessment_id": control, "candidate_assessment_id": candidate}
            or models.get("control", {}).get("configuration") != "mean_baseline"
            or models.get("candidate", {}).get("configuration") != name
            or record["comparability"]["status"] != "compatible"
            or record["comparability"]["checks"] != [
                {"check": check, "passed": True, "reason": None}
                for check in ("population", "references", "scorer", "unit", "items", "mode", "coverage")
            ]
            or (record.get("delta") or {}).get("metric") != scorers.get(evidence.scorer_id).metric_id
            or record["delta"].get("unit") != evidence.spec["primary_metric"]["unit"]
            or record["coverage"] != dict.fromkeys(("paired", "expected", "control_scored", "candidate_scored"), size)
        ):
            raise _invalid_prefix()
        for key, filename, role, media_type in (
            ("population_ref", "population.json", "comparison_population", "application/json"),
            ("paired_deltas_ref", "paired_deltas.csv", "paired_deltas", "text/csv"),
        ):
            ref = record.get(key) or {}
            relative = f"{folder}/{filename}"
            if ref.get("path") != relative or ref.get("role") != role or ref.get("media_type") != media_type:
                raise _invalid_prefix()
            _require_owned_path(evidence.study, relative)
        results.append(record)
    return tuple(results)


def _variant_manifests(study: Path, *, owned_handles=False) -> list[dict]:
    manifests = []
    # The writer counts an Attempt once its manifest exists, even without an end receipt.
    for identifier in layout.attempt_ids(study):
        if not _ID.fullmatch(identifier):
            raise _invalid_prefix()
        relative = layout.attempt_manifest_path(identifier)
        if owned_handles:
            manifest = _owned_record(study, relative)
        else:
            _require_owned_path(study, relative)
            manifest = layout.read_manifest(study, identifier)
        if manifest["attempt_id"] != identifier:
            raise _invalid_prefix()
        manifests.append(manifest)
    return manifests


def _verify_variant_choice(
    study: Path, spec: dict, entries: Sequence[Mapping], token: VariantEvidence, *, pending_config: str | None = None,
) -> tuple[dict, tuple[_RecordedVariant, ...]]:
    """Recheck the stored Decision, its Models pair, selected fits and current revision budget under lock."""
    from hypotrail.ml.tabular import variants

    evidence, decision, chosen, fits = token
    identifier = decision["decision_id"]
    names = [name for name in layout.record_names(study, decisions.DECISIONS_DIR) if name.endswith(f"-{identifier}.json")]
    if not _ID.fullmatch(identifier) or len(names) != 1:
        raise _invalid_prefix()
    stored = _owned_record(study, f"{decisions.DECISIONS_DIR}/{names[0]}")
    if any(decision.get(key) != value for key, value in stored.items()) or stored["decision_id"] != identifier:
        raise _invalid_prefix()

    workload = _fit_workload(study, spec, evidence)
    records = _recorded_models(
        study, spec, entries, evidence.continuation, development_sha256=evidence.development_sha256,
        scorer_id=evidence.scorer_id, linear_preparation=evidence.preparation.manifest(), owned_handles=True,
    )
    if records != evidence.records or any(item is None or item.ids.assessment_id is None for item in records):
        raise _invalid_prefix()
    citations = {spec["revision"], *(item.ids.assessment_id for item in records)}
    history = decisions.history_in_scope([stored], "journey:model_variant", spec["revision"], verified_ids=citations)
    if (
        stored["write_sequence"] <= evidence.continuation["write_sequence"] + 9
        or stored["read_sequence"] not in (None, stored["write_sequence"] - 1)
        or len(citations) != 3 or set(stored["cited_ids"]) != citations or len(stored["cited_ids"]) != len(citations)
        or not history or not history[0]["applies"]
    ):
        raise _invalid_prefix()
    verified = _variant_fit_records(evidence, entries, stored, chosen)
    if tuple(record.ids for record in verified) != fits:
        raise _invalid_prefix()
    manifests = _variant_manifests(study, owned_handles=True)
    if pending_config is not None:
        variants.require_variant_slot(spec, manifests, pending_config)
    if len(variants.used_variants(spec, manifests).union(chosen)) > variants.MAX_VARIANTS:
        raise _invalid_prefix()
    return workload, verified


def pending_variant_fit(
    study: Path, write: study_write.Write, token: VariantEvidence, config_id: str, partition: str, request_id: str,
    retry_of: str | None, read_sequence: int | None,
) -> tuple[dict, dict | None, dict, "Preparation"]:
    """Authenticate the exact next selected fit under the RUN_ML lock."""
    from hypotrail.ml.tabular import variants

    evidence, decision, chosen, fits = token
    spec, entries = _fit_snapshot(study, write, evidence, partition, retry_of, read_sequence)
    index = len(fits)
    if (
        read_sequence != evidence.sequence or index >= len(chosen)
        or len(entries) != decision["write_sequence"] + 1 + 2 * index
        or chosen[index] != config_id or variant_requests(spec, decision, chosen)[index] != request_id
    ):
        raise _invalid_prefix()
    workload, _ = _verify_variant_choice(study, spec, entries, token, pending_config=config_id)
    variant = variants.declared_variant(evidence.declaration, config_id)
    claimed = write.replay_attempt(lambda record: None, read_claim=_owned_claim, entries=entries)
    return workload, claimed, variant, _variant_preparation(evidence, variant)


def assess_variant(
    study: Path, token: VariantEvidence, observation_set_id: str, scorer_id: str, references_id: str,
    *, read_sequence: int,
) -> dict:
    """Score exactly the next selected Development fit under the ordinary ASSESS lock."""
    from hypotrail.ml.assess import assess as score

    require_model_study(study, token.models)
    return score(study, observation_set_id, scorer_id, references_id, read_sequence=read_sequence, _models_evidence=token)


def assess_variant_locked(
    study: Path, write: study_write.Write, token: VariantEvidence, observation_set_id: str, scorer_id: str,
    references_id: str, read_sequence: int | None,
) -> dict:
    """Recheck the pending Observation before opening the selected fit's Development points."""
    evidence, decision, chosen, fits = token
    spec, entries = _fit_snapshot(study, write, evidence, DEV, None, read_sequence)
    if (
        evidence.sequence != read_sequence or not fits or len(fits) != len(chosen)
        or scorer_id != evidence.scorer_id or references_id != assess.REFERENCES_ID
    ):
        raise _invalid_prefix()
    _, verified = _verify_variant_choice(study, spec, entries, token)
    earlier = variant_assessment_receipts(evidence, entries, decision, fits)
    slot = len(earlier)
    if (
        slot >= len(fits) or len(entries) != decision["write_sequence"] + 1 + 2 * (len(fits) + slot)
        or observation_set_id != fits[slot].observation_set_id
    ):
        raise _invalid_prefix()
    pending = verified[slot]
    return assess.publish_development_assessment(
        study, write, spec, pending.observation, pending.manifest, pending.references, scorers.get(scorer_id),
        first_count=evidence.declaration["memberships"][DEV], read_verified=read_owned_verified, read_exposure=read_exposure_record,
    )


def choice_sides_locked(
    study: Path, write: study_write.Write, token: VariantEvidence, control_id: str, candidate_id: str, read_sequence: int,
) -> tuple[dict, dict]:
    """Authenticate both sides of the next Comparison before the writer reads Development points."""
    from hypotrail.ml.tabular.comparison import check_side

    evidence, decision, chosen, fits = token
    spec, entries = _fit_snapshot(study, write, evidence, DEV, None, read_sequence)
    if evidence.sequence != read_sequence or not chosen or len(chosen) != len(fits):
        raise _invalid_prefix()
    _, selected = _verify_variant_choice(study, spec, entries, token)
    assessments = variant_assessment_receipts(evidence, entries, decision, fits)
    if len(assessments) != len(fits):
        raise _invalid_prefix()
    previous = choice_comparison_receipts(evidence, entries, decision, chosen, assessments)
    slot = len(previous)
    baseline, linear = evidence.records
    candidates = (linear.ids.assessment_id, *assessments)
    if (
        slot >= len(candidates) or control_id != baseline.ids.assessment_id or candidate_id != candidates[slot]
        or len(entries) != decision["write_sequence"] + 1 + 4 * len(fits) + 2 * slot
    ):
        raise _invalid_prefix()

    def checked(identifier, side):
        assessment = _verify_assessment(
            study, spec, identifier, side.observation["observation_set_id"], side.references,
            scorers.get(evidence.scorer_id), evidence.declaration["memberships"][DEV], owned_handles=True,
        )
        return check_side(study, spec, identifier, assessment, side.observation, side.manifest)

    return checked(control_id, baseline), checked(candidate_id, selected[slot - 1] if slot else linear)


def verified_decision_index(study: Path, entries: Sequence[Mapping]) -> dict:
    """Read the owned Decisions in mint order and authenticate every completed journal receipt."""
    minted = [item["id"] for entry in entries for item in entry.get("written", ()) if item["kind"] == study_write.DECISION]
    names = [f"{position:06d}-{identifier}.json" for position, identifier in enumerate(minted, 1)]
    if (
        len(set(minted)) != len(minted) or any(not _ID.fullmatch(identifier) for identifier in minted)
        or _owned_record_names(study, decisions.DECISIONS_DIR) != names
    ):
        raise _invalid_prefix()
    recorded = {}
    for name, identifier in zip(names, minted, strict=True):
        row = _owned_record(study, f"{decisions.DECISIONS_DIR}/{name}")
        if row.get("decision_id") != identifier or not decisions.receipt_matches(entries, row):
            raise _invalid_prefix()
        recorded[identifier] = row
    return recorded


def _owned_opening_exposures(study: Path, counts: tuple[int, ...]) -> list[dict] | None:
    names = _owned_record_names(study, exposure.JOURNAL_DIR)
    if len(names) not in counts or any(not name.startswith(f"{i:06d}-") for i, name in enumerate(names, 1)):
        return None
    return [read_exposure_record(study, f"{exposure.JOURNAL_DIR}/{name}") for name in names]


def _opening_freeze_matches(study: Path, spec: Mapping, freeze_id: str) -> bool:
    frozen = read_exposure_record(study, exposure.freeze_path(spec.get("revision_number", 1)))
    return (
        frozen["study_id"] == spec["study_id"] and frozen["freeze_id"] == freeze_id
        and frozen["protocol_digest"] == spec["protocol_digest"]
    )


def _opening_freeze_absent(study: Path, spec: Mapping) -> bool:
    relative = Path(exposure.freeze_path(spec.get("revision_number", 1)))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as opened:
            directory = os.open(study.resolve(), flags)
            opened.callback(os.close, directory)
            for component in relative.parts[:-1]:
                directory = os.open(component, flags, dir_fd=directory)
                opened.callback(os.close, directory)
            os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return True
    except OSError:
        raise _invalid_prefix() from None
    return False


def _confirmed_opening_journal(
    study: Path, spec: Mapping, confirmed_opening: dict, read_sequence: int, preview_digest: str,
) -> list[dict] | None:
    if not isinstance(confirmed_opening, dict) or type(read_sequence) is not int:
        return None
    observed = confirmed_opening.get("read_sequence")
    if type(observed) is not int or not 0 <= observed < read_sequence:
        return None
    folder = write_journal.JOURNAL_DIR
    names = _owned_record_names(study, folder)
    if len(names) != read_sequence or any(name != f"{index:06d}.json" for index, name in enumerate(names, 1)):
        return None
    journal = [_owned_record(study, f"{folder}/{name}") for name in names]
    if canonical.digest([spec["study_id"], journal[:observed]]) != preview_digest:
        return None
    return journal


def opening_step_under_lock(
    study: Path, *, choice: "OpeningChoice", confirmed_opening: dict, read_sequence: int, preview_digest: str,
) -> "OpeningStep | None":
    """Describe the next operation from owned metadata under the caller's writer lock.

    The caller supplies an independently confirmed Decision and its verified preview digest.
    This read supplies no authorization and opens no linked payloads.
    """
    from hypotrail.ml.tabular.final_opening import OpeningChoice, next_opening_step

    spec = layout.read_owned_spec(study)
    evaluator.refuse_protected(spec, stage=_STAGE)
    if spec["domain"] != "regression" or not isinstance(choice, OpeningChoice) or choice.revision != spec["revision"]:
        return None
    journal = _confirmed_opening_journal(study, spec, confirmed_opening, read_sequence, preview_digest)
    if journal is None:
        return None
    exposures = _owned_opening_exposures(study, (0, 1, 2))
    if exposures is None:
        return None
    records = verified_decision_index(study, journal)
    step = next_opening_step(
        choice=choice, confirmed_opening=confirmed_opening, records=list(records.values()),
        journal=journal, exposures=exposures, read_sequence=read_sequence,
    )
    if step is None:
        return None
    if exposures:
        freeze_matches = _opening_freeze_matches(study, spec, exposures[0]["freeze_id"])
    else:
        freeze_matches = _opening_freeze_absent(study, spec)
    return step if freeze_matches else None


class CompletedFinal(NamedTuple):
    """The verified opening Decision and its recorded final evidence."""

    decision_id: str
    citations: tuple[str, str, str]
    write_sequence: int
    snapshot_digest: str


class FinalSummary(NamedTuple):
    """The completed opening and the digest-verified MAE summary for Conclusion."""

    opening: CompletedFinal
    choice: "OpeningChoice"
    comparison: dict


def completed_final_citations_under_lock(
    study: Path, *, choice: "OpeningChoice", confirmed_opening: dict, read_sequence: int, preview_digest: str,
) -> CompletedFinal | None:
    """Bind consumed citations to the confirmed preview while holding the Study lock."""
    result = _completed_final_record_under_lock(
        study, choice=choice, confirmed_opening=confirmed_opening, read_sequence=read_sequence,
        preview_digest=preview_digest,
    )
    return result[0] if result is not None else None


def completed_final_summary_under_lock(
    study: Path, *, choice: "OpeningChoice", confirmed_opening: dict, read_sequence: int, preview_digest: str,
    comparison_sha256: str,
) -> FinalSummary | None:
    """Read only Conclusion's MAE fields, using the trusted publisher's manifest digest."""
    if not isinstance(comparison_sha256, str):
        return None
    result = _completed_final_record_under_lock(
        study, choice=choice, confirmed_opening=confirmed_opening, read_sequence=read_sequence,
        preview_digest=preview_digest, comparison_sha256=comparison_sha256,
    )
    if result is None:
        return None
    opening, record = result
    tabular = record.get("tabular")
    if tabular is None:
        return None
    control = tabular["models"]["control"]
    candidate = tabular["models"]["candidate"]
    if (
        control["configuration"] != "mean_baseline" or candidate["configuration"] != choice.configuration
        or candidate["mae"] < 0
    ):
        return None
    return FinalSummary(opening, choice, {
        "comparison_id": record["comparison_id"],
        "tabular": {
            "models": {
                "control": {"configuration": "mean_baseline"},
                "candidate": {"configuration": choice.configuration, "mae": candidate["mae"]},
            },
            "relative_reductions": {"mae": tabular["relative_reductions"]["mae"]},
        },
    })


def _completed_final_record_under_lock(
    study: Path, *, choice: "OpeningChoice", confirmed_opening: dict, read_sequence: int, preview_digest: str,
    comparison_sha256: str | None = None,
) -> tuple[CompletedFinal, dict] | None:
    from hypotrail.ml.tabular.final_opening import OpeningChoice, completed_opening_citations

    spec = layout.read_owned_spec(study)
    evaluator.refuse_protected(spec, stage=_STAGE)
    if spec["domain"] != "regression" or not isinstance(choice, OpeningChoice) or choice.revision != spec["revision"]:
        return None
    journal = _confirmed_opening_journal(study, spec, confirmed_opening, read_sequence, preview_digest)
    if journal is None:
        return None
    exposures = _owned_opening_exposures(study, (3,))
    if exposures is None:
        return None
    records = verified_decision_index(study, journal)
    citations = completed_opening_citations(
        choice=choice, confirmed_opening=confirmed_opening, records=list(records.values()),
        journal=journal, exposures=exposures, read_sequence=read_sequence,
    )
    if citations is None:
        return None
    if not _opening_freeze_matches(study, spec, exposures[0]["freeze_id"]):
        return None
    candidate, control, identifier = citations
    data = _owned_bytes(study, f"{layout.COMPARISONS_DIR}/{identifier}/comparison.json")
    if comparison_sha256 is not None and canonical.sha256_hex(data) != comparison_sha256:
        return None
    comparison = canonical.loads(data)
    contracts.validate(comparison)
    if comparison.get("kind") != study_write.COMPARISON or comparison["comparison_id"] != identifier:
        raise _invalid_prefix()
    if (
        comparison["left_assessment_id"] != control or comparison["right_assessment_id"] != candidate
        or comparison.get("roles") != {"control_assessment_id": control, "candidate_assessment_id": candidate}
        or comparison["comparability"]["status"] != "compatible"
    ):
        return None
    return CompletedFinal(
        confirmed_opening["decision_id"], citations, confirmed_opening["write_sequence"],
        canonical.digest([spec["study_id"], journal]),
    ), comparison


def _choice_state(
    evidence: ModelsEvidence, entries: Sequence[Mapping], metric: str, comparison_end: int, comparisons: Sequence[str],
    *, completed_final: CompletedFinal | None = None,
) -> tuple[dict, dict | None, bool, dict | None]:
    """Authenticate the criterion and the latest model adoption against the same Development comparisons."""
    from hypotrail.ml.tabular.final_opening import OPENING_JOURNAL_ENTRIES
    from hypotrail.ml.tabular.journey import criterion_id, criterion_options

    revision = evidence.spec["revision"]
    recorded = verified_decision_index(evidence.study, entries)
    original = [row for row in recorded.values() if row["write_sequence"] < comparison_end]

    def latest(step):
        rows = decisions.history_in_scope(original, f"journey:{step}", revision)
        if not rows:
            raise _invalid_prefix()
        row = max(rows, key=lambda item: item["write_sequence"])
        if not row["applies"] or row["cited_ids"] != [revision] or row["read_sequence"] not in (None, row["write_sequence"] - 1):
            raise _invalid_prefix()
        return row

    measure = latest("error_metric")
    criterion = latest("success_criterion")
    options = {criterion_id(choice["value"]): choice["value"] for choice in criterion_options(evidence.declaration, metric)}
    if (
        measure["option_id"] != metric or criterion["option_id"] not in options
        or not measure["write_sequence"] < criterion["write_sequence"] < evidence.continuation["write_sequence"]
    ):
        raise _invalid_prefix()
    if any(row.get("question_id") == "journey:model_choice" and row["revision"] == revision for row in original):
        raise _invalid_prefix()
    variant_ids = ("fit.variant", "fit.variant:2", "fit.variant:3")[:len(comparisons) - 1]
    offered = {"fit.linear", "fit.baseline", *variant_ids}
    last_selection = None
    selection_active = False
    opening_offset = None
    opened_model = None
    conclusion = None
    opening_commands = range(0)
    if completed_final is not None:
        opening_offset = completed_final.write_sequence - 1
        opening_end = opening_offset + OPENING_JOURNAL_ENTRIES
        if (
            not comparison_end <= opening_offset < opening_end <= len(entries)
            or (opening_offset - comparison_end) % 2
            or canonical.digest([evidence.spec["study_id"], entries]) != completed_final.snapshot_digest
        ):
            raise _invalid_prefix()
        opening_commands = range(opening_offset + 2, opening_end, 2)
    for offset in range(comparison_end, len(entries), 2):
        if offset in opening_commands:
            continue
        pair = entries[offset:offset + 2]
        identifier, = _written_ids(pair, study_write.DECIDE, pair[0]["request_id"], study_write.DECISION)
        changed = recorded[identifier]
        if changed["revision"] != revision or changed["write_sequence"] != offset + 1:
            raise _invalid_prefix()
        if offset == opening_offset:
            if (
                identifier != completed_final.decision_id or not selection_active or last_selection is None
                or changed["question_id"] != "journey:final_test" or changed["author"] != "human"
                or changed["read_sequence"] != offset
                or changed["cited_ids"] != sorted([revision, criterion["decision_id"], last_selection["decision_id"]])
                or changed["option_id"] != canonical.dumps({"model": last_selection["option_id"], "rule": None}).decode("utf-8")
            ):
                raise _invalid_prefix()
            opened_model = last_selection["option_id"]
        elif changed["question_id"] == "journey:success_criterion":
            if (
                changed["read_sequence"] not in (None, offset) or changed["cited_ids"] != [revision]
                or changed["option_id"] not in options
            ):
                raise _invalid_prefix()
            criterion = changed
            selection_active = False
        elif changed["question_id"] == "journey:model_choice":
            if (
                selection_active or changed["read_sequence"] != offset or changed["option_id"] not in offered
                or changed["cited_ids"] != sorted([revision, *comparisons])
            ):
                raise _invalid_prefix()
            last_selection, = decisions.history_in_scope([changed], "journey:model_choice", revision, verified_ids=comparisons)
            if not last_selection["applies"]:
                raise _invalid_prefix()
            selection_active = True
        elif changed["question_id"] == "journey:conclusion" and opened_model is not None:
            verdict = changed["option_id"]
            if (
                not selection_active or last_selection is None or changed["read_sequence"] != offset
                or changed["author"] != "human" or changed["source"] == "delegated: journey default"
                or changed["cited_ids"] != sorted([revision, *completed_final.citations])
                or verdict not in ("adopt_model", "keep_baseline", "inconclusive")
                or (verdict == "adopt_model" and last_selection["option_id"] != opened_model)
            ):
                raise _invalid_prefix()
            conclusion, = decisions.history_in_scope(
                [changed], "journey:conclusion", revision, verified_ids=completed_final.citations,
            )
            if not conclusion["applies"]:
                raise _invalid_prefix()
        else:
            raise _invalid_prefix()
    return {
        "decision_id": criterion["decision_id"], "measure_decision_id": measure["decision_id"], "value": options[criterion["option_id"]],
    }, last_selection, selection_active, conclusion


def choice_selection_evidence(
    token: VariantEvidence, *, criterion_for: str | None = None, include_diagnostics: bool = False,
) -> dict | None:
    """Derive the fold selection and, when requested, authenticate one candidate's paired criterion outcome."""
    study = token.models.study
    with lock.reader_lock(study):
        return choice_selection_under_lock(token, criterion_for=criterion_for, include_diagnostics=include_diagnostics)


def choice_selection_under_lock(token: VariantEvidence, *, criterion_for: str | None, include_diagnostics: bool = False) -> dict | None:
    """Authenticate the selected evidence by reading the Study while its lock is held."""
    from hypotrail.ml.tabular import comparison, diagnostics, journey

    evidence, decision, chosen, fits = token
    study = evidence.study
    spec = layout.read_owned_spec(study)
    evaluator.refuse_protected(spec, stage=_STAGE)
    entries = owned_journal(study)
    if spec != evidence.spec or len(entries) != evidence.sequence or canonical.digest(entries) != evidence.journal_digest:
        raise _invalid_prefix()
    if not chosen or len(fits) != len(chosen):
        return None
    _, variants = _verify_variant_choice(study, spec, entries, token)
    assessments = variant_assessment_receipts(evidence, entries, decision, fits)
    if len(assessments) != len(fits):
        return None
    comparisons = _choice_comparison_records(evidence, entries, decision, chosen, assessments)
    if len(comparisons) != 1 + len(fits):
        return None
    comparison_end = decision["write_sequence"] + 1 + 4 * len(fits) + 2 * len(comparisons)

    baseline, linear = evidence.records
    scorer = scorers.get(evidence.scorer_id)

    def side(model, identifier):
        scored = _verify_assessment(
            study, spec, identifier, model.observation["observation_set_id"], model.references,
            scorer, evidence.declaration["memberships"][DEV], owned_handles=True,
        )
        return comparison.check_side(study, spec, identifier, scored, model.observation, model.manifest)

    control = side(baseline, baseline.ids.assessment_id)
    candidates = {"linear": side(linear, linear.ids.assessment_id)}
    for name, variant, identifier in zip(chosen, variants, assessments, strict=True):
        candidates[name] = side(variant, identifier)
    criterion = None
    if criterion_for is not None or len(entries) != comparison_end:
        criterion, _, selection_active, _ = _choice_state(
            evidence, entries, scorer.metric_id, comparison_end, [row["comparison_id"] for row in comparisons],
        )
        if selection_active:
            return None
    numeric_check = None
    if criterion_for is not None:
        if criterion_for not in candidates:
            raise _invalid_prefix()
        record = comparisons[("linear", *chosen).index(criterion_for)]
        numeric_check = (record, evidence.declaration["resampling"])
    points = comparison.read_selection_points(study, control, candidates, read_verified=read_owned_verified)
    derived = comparison.fold_selection(control, candidates, points, metric=scorer.metric_id, verify_summary=numeric_check)
    result = {"comparison_ids": tuple(row["comparison_id"] for row in comparisons), "metric": scorer.metric_id, **derived}
    if criterion_for is not None:
        result["verified_comparison"] = {"comparison_id": record["comparison_id"], "tabular": record["tabular"]}
        result["criterion"] = {
            **criterion, "assessment": journey.criterion_assessment(criterion["value"], record, configuration=criterion_for),
        }
    if include_diagnostics:
        result["diagnostics"] = diagnostics.choice_diagnostics(
            study, spec, evidence.declaration, evidence.preparation, evidence.development_sha256,
            points.targets, points.predictions["linear"], points.reference, read_verified=read_owned_verified,
        )
    return result


def _recorded_model_choice(evidence, entries, recorded, selection, *, completed_final: CompletedFinal | None = None):
    """Keep the last verified selection on the path when a later criterion reopens the step."""
    revision = evidence.spec["revision"]
    if not any(row.get("question_id") == "journey:model_choice" and row["revision"] == revision for row in recorded):
        if completed_final is not None:
            raise _invalid_prefix()
        return None, False, None
    comparisons = selection["comparisons"]
    chosen = selection["adopted"]
    if len(comparisons) != len(chosen) + 1:
        raise _invalid_prefix()
    comparison_end = selection["decision"]["write_sequence"] + 1 + 4 * len(chosen) + 2 * len(comparisons)
    _, latest, active, conclusion = _choice_state(
        evidence, entries, scorers.get(evidence.scorer_id).metric_id, comparison_end, comparisons,
        completed_final=completed_final,
    )
    return latest, active, conclusion


def variant_selection(
    evidence: ModelsEvidence, entries: Sequence[Mapping], *, recorded_decisions: Sequence[dict] = (), owned_handles=False,
    completed_final: CompletedFinal | None = None,
) -> dict | None:
    """Draft Variants and replay Model choice from the recorded Models evidence.

    A completed opening must come from the locked verifier for this snapshot.
    """
    from hypotrail.ml.tabular import variants

    running = bool(entries and entries[-1]["phase"] == write_journal.BEGIN and entries[-1]["command"] == study_write.RUN_ML)
    if running and not any(row.get("question_id") == "journey:model_variant" for row in recorded_decisions):
        if completed_final is not None:
            raise _invalid_prefix()
        # A started Attempt can consume a place before its ID reaches an end receipt.
        return None
    evaluator.refuse_protected(evidence.spec, stage=_STAGE)
    baseline, linear = evidence.records
    if baseline is None or linear is None or baseline.ids.assessment_id is None or linear.ids.assessment_id is None:
        raise _invalid_prefix()
    pair = (baseline.ids.assessment_id, linear.ids.assessment_id)
    manifests = _variant_manifests(evidence.study, owned_handles=owned_handles)
    revision = evidence.spec["revision"]
    history = decisions.history_in_scope(recorded_decisions, "journey:model_variant", revision, verified_ids=pair)
    if not history:
        if completed_final is not None:
            raise _invalid_prefix()
        return variants.selection_from_diagnostics(
            evidence.declaration, evidence.spec, manifests, models_diagnostics(evidence), pair, include_flags=True,
        )

    # The eight Models entries follow the Continue Decision's end entry.
    completed = evidence.continuation["write_sequence"] + 9
    citations = {revision, *pair}
    selection = {"adopted": (), "cited_ids": pair, "draft": (), "nonlinear_features": (), "diagnostic_flags": ()}
    used = variants.used_variants(evidence.spec, manifests)
    latest = max(history, key=lambda row: row["write_sequence"])
    for row in history:
        if (
            row["read_sequence"] not in (None, row["write_sequence"] - 1)
            or not decisions.receipt_matches(entries, row)
        ):
            raise _invalid_prefix()
        row["applies"] = (
            row["applies"] and row["write_sequence"] > completed
            and len(row["cited_ids"]) == len(citations) and set(row["cited_ids"]) == citations
        )
        if row["applies"]:
            try:
                chosen = variants.applied_variants(evidence.declaration, [row])
            except ValueError:
                raise _invalid_prefix() from None
            row["applies"] = len(used.union(chosen)) <= variants.MAX_VARIANTS
            if row is latest and row["applies"]:
                fits = variant_fit_receipts(evidence, entries, row, chosen)
                selection.update(adopted=chosen, decision=row, fits=fits)
                if len(fits) == len(chosen):
                    selection["assessments"] = variant_assessment_receipts(evidence, entries, row, fits)
                    if len(selection["assessments"]) == len(chosen):
                        selection["comparisons"] = choice_comparison_receipts(evidence, entries, row, chosen, selection["assessments"])

    if "comparisons" in selection:
        latest_choice, choice_active, conclusion = _recorded_model_choice(
            evidence, entries, recorded_decisions, selection, completed_final=completed_final,
        )
        selection.update(model_choice=latest_choice, model_choice_active=choice_active)
        if conclusion is not None:
            selection["conclusion"] = conclusion
    elif completed_final is not None:
        raise _invalid_prefix()

    # The path keeps an earlier applicable value even when the newer record
    # reopens this step. Only the current applicable record can authorize work.
    if not running and not selection["adopted"]:
        selection = variants.selection_from_diagnostics(
            evidence.declaration, evidence.spec, manifests, models_diagnostics(evidence), pair, include_flags=True,
        )
    selection["decision_history"] = history
    return selection
