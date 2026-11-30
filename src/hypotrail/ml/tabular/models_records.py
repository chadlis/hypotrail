"""Verify the recorded development prefix of the Models step."""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hypotrail.core import artifacts, canonical, contracts, evaluator, explorations, exposure, revisions, scorers, study_write, write_journal
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK
from hypotrail.ml.study import MODE
from hypotrail.ml.tabular import assess
from hypotrail.ml.tabular.study import SAMPLING_ROLE

if TYPE_CHECKING:
    from hypotrail.ml.tabular.configuration import Preparation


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
    references: dict


class ModelsEvidence(NamedTuple):
    """Verified Models records and the framing inputs that authenticated them."""

    study: Path
    spec: dict
    declaration: Mapping
    preparation: "Preparation"
    development_sha256: str
    records: tuple[_RecordedModel | None, ...]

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


def pending_commands(evidence: ModelsEvidence, continuation: Mapping, measure: str) -> list[dict]:
    """Resume the four Models Writes from their verified prefix."""
    commands = []
    requests = model_requests(evidence.spec, continuation)
    for configuration, request, recorded in zip(_CONFIGURATIONS, requests, evidence.progress, strict=True):
        if recorded is None:
            commands.append({"command": "run", "arguments": [
                "ml", f"--config={configuration}", f"--partition={DEV}", f"--request-id={request}",
            ]})
        if recorded is None or recorded.assessment_id is None:
            arguments = [f"--scorer=regression_{measure}_v1", f"--references={assess.REFERENCES_ID}"]
            if recorded is not None:
                arguments.append(f"--observations={recorded.observation_set_id}")
            commands.append({"command": "assess", "arguments": arguments})
    return commands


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
    path = artifacts.resolve(study, relative)
    if path.resolve() != path or not path.is_file():
        raise _invalid_prefix()
    return path


def _require_frozen_inputs(study: Path, spec: Mapping) -> None:
    for entry in spec["artifacts"]:
        ref = entry["ref"]
        if ref["role"] in ("memberships", SAMPLING_ROLE):
            _require_owned_path(study, ref["path"])


def _attempt_observation(
    study: Path, spec: dict, workload: dict, configuration: str, request: str,
    development_sha256: str, attempt_id: str, observation_set_id: str, preparation: Mapping | None,
) -> tuple[dict, dict, int]:
    _require_owned_path(study, layout.attempt_manifest_path(attempt_id))
    manifest = layout.read_manifest(study, attempt_id)
    effective = manifest["effective_config"]
    exposure.refuse_public_check(PUBLIC_CHECK, effective.get("partition"), (effective.get("bounds") or {}).get("fit_partition"))
    declared = {"kind": configuration}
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
    observation = canonical.loads(artifacts.read_verified(study, refs[0]))
    contracts.validate(observation)
    if (
        observation["observation_set_id"] != observation_set_id or observation["mode"] != MODE
        or observation["origin"] != "generated"
        or observation["provenance"] != {"produced_by": "hypotrail", "configuration": configuration, "partition": DEV}
    ):
        raise _invalid_prefix()
    references, _ = assess.development_sources(spec, observation, manifest, stage=_STAGE)
    return observation, references, size


def _read_assessment(path: Path, assessment_id: str, observation_set_id: str, summary: dict) -> dict:
    # The DEV link is near the front of this canonical record, before any rescoring entries.
    # Use one unbuffered file so neither preflight nor reopening can consume an unrelated body.
    head = bytearray()
    with path.open("rb", buffering=0) as source:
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
    size: int,
) -> None:
    folder = f"{layout.ASSESSMENTS_DIR}/{assessment_id}"
    path = _require_owned_path(study, f"{folder}/assessment.json")
    shape = assess.development_summary(
        scorer, size, spec["primary_metric"]["unit"], {"mae": None, "rmse": None, "mean_residual": None},
    )
    record = _read_assessment(path, assessment_id, observation_set_id, shape)
    if (
        record["assessment_id"] != assessment_id or record["observation_set_id"] != observation_set_id
        or record["study_revision"] != revisions.identity(spec) or record["references_ref"] != references
        or record["scorer"] != {"id": scorer.id, "version": scorer.version, "config_digest": scorer.config_digest}
        or record["per_item_ref"]["path"] != f"{folder}/per_item.csv"
    ):
        raise _invalid_prefix()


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
    *, development_sha256: str, scorer_id: str, linear_preparation: Mapping,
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
        observation, references, size = _attempt_observation(
            study, spec, workload, configuration, request, development_sha256, attempt_id, observation_set_id, preparation,
        )
        assessment_id = None
        if len(recorded) > 2:
            assessment_id, = _written_ids(recorded[2:], study_write.ASSESS, None, study_write.ASSESSMENT)
            if assessment_id in seen:
                raise _invalid_prefix()
            seen.add(assessment_id)
            _verify_assessment(study, spec, assessment_id, observation_set_id, references, scorer, size)
        models[index] = _RecordedModel(ModelEvidence(attempt_id, observation_set_id, assessment_id), observation, references)
    return tuple(models)


def models_evidence(
    study: Path, spec: dict, declaration: Mapping, entries: Sequence[Mapping], continuation: Mapping,
    *, preparation: Mapping, evidence: tuple[tuple[str, Mapping], Mapping[str, tuple[str, Mapping]]],
    kept_uncertain: Sequence[str], measure: str, development_sha256: str,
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
    requests = {record["request_id"] for _, record in selected}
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
        or len(cited) != len(selected) or len(requests) != len(selected)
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
    expected = {
        explorations.ExplorationWrite(identifier, record["request_id"], False) for identifier, record in selected
    }
    recorded = [
        write for write in explorations.completed_writes(entries[:offset - 1], require_exact_marks=True)
        if write.identifier in cited or write.request in requests
    ]
    if len(recorded) != len(expected) or set(recorded) != expected:
        raise _invalid_prefix()
    _require_frozen_inputs(study, spec)
    draft = draft_from_verified_evidence(study, spec, declaration, evidence, kept_uncertain)
    declared = Preparation.from_workload(declaration, kept_uncertain=kept_uncertain)
    linear = declared.with_adopted(draft, preparation["option_id"], cited)
    records = _recorded_models(
        study, spec, entries, continuation, development_sha256=development_sha256,
        scorer_id=f"regression_{measure}_v1", linear_preparation=linear.manifest(),
    )
    return ModelsEvidence(study, spec, declaration, linear, development_sha256, records)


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
        baseline=(baseline.observation, baseline.references),
    )


def variant_selection(evidence: ModelsEvidence, entries: Sequence[Mapping]) -> dict | None:
    """Draft Variants from the Models evidence and recorded run metadata."""
    from hypotrail.ml.tabular.variants import selection_from_diagnostics

    if entries and entries[-1]["phase"] == write_journal.BEGIN and entries[-1]["command"] == study_write.RUN_ML:
        # A started Attempt can consume a place before its ID reaches an end receipt.
        return None
    values = models_diagnostics(evidence)
    identifiers = {
        record["id"]
        for entry in entries
        if entry["phase"] == write_journal.END and entry["command"] == study_write.RUN_ML
        for record in entry.get("written", ())
        if record["kind"] == study_write.ATTEMPT
    }
    manifests = []
    for identifier in sorted(identifiers):
        if not _ID.fullmatch(identifier):
            raise _invalid_prefix()
        _require_owned_path(evidence.study, layout.attempt_manifest_path(identifier))
        manifests.append(layout.read_manifest(evidence.study, identifier))
    baseline, linear = evidence.records
    return selection_from_diagnostics(
        evidence.declaration, evidence.spec, manifests, values,
        (baseline.ids.assessment_id, linear.ids.assessment_id),
    )
