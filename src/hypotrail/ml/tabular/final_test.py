"""The final test of a tabular Study, opened once in the walk (Parity v1 T18, OD-2 option A).

A Workload that declares `final_test.opened_in_walk` lets a Study that is not protected open its `public_check`
rows once a Decision `journey:final_test` that opens it applies: a `human` one, or the `proxy` one the automation records with the
engine's reason under the automatic decision authority (`opens`). That opening permits exactly these writes, each checked here under
the Study's writer lock:

- `run ml --partition public_check` for the Configuration the Decision names and for `mean_baseline`, each fitted
  on every development row and predicting the final-test rows;
- one `assess` of each of those two Observation sets, an Exposure each;
- one `compare` of the two Assessments, the reference as Control and the named Configuration as Candidate, an
  Exposure.

Everything else on `public_check` stays `PUBLIC_CHECK_REFUSED`. "Once" counts openings: the first recorded
opening Decision is the opening; a later one opens nothing more (G-7). The Decision names its Configuration by
citing the one development `run ml` Attempt of that Configuration, other than `mean_baseline`.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from hypotrail.core import canonical, decisions, evaluator, exposure, study_write, write_journal
from hypotrail.core import study as layout
from hypotrail.core.journey import AUTOMATION_SOURCE
from hypotrail.core.errors import InvalidInputError
from hypotrail.ml.partitions import DEV, PUBLIC_CHECK

QUESTION_ID = "journey:final_test"
BASELINE = "mean_baseline"
VALIDATION = "final_test"
BOUNDS = {"fit_partition": DEV, "validation": VALIDATION}
STAGE = "final_test"


@dataclass(frozen=True)
class Opening:
    decision_id: str
    configuration: str
    write_sequence: int


def refusal(reason: str, **details) -> InvalidInputError:
    """The one refusal of anything the opening does not permit on `public_check`."""
    return InvalidInputError(
        "PUBLIC_CHECK_REFUSED",
        f"public_check is the sealed final test: {reason}",
        stage=STAGE,
        details={"partition": PUBLIC_CHECK, "reason": reason, **details},
    )


def declared(declaration: Mapping) -> bool:
    """True when the Workload declares that its final test is opened in the walk."""
    final_test = declaration.get("final_test")
    return isinstance(final_test, Mapping) and final_test.get("opened_in_walk") is True


def _configuration(manifest: Mapping) -> str | None:
    configuration = manifest["effective_config"].get("configuration")
    name = configuration.get("id") if isinstance(configuration, Mapping) else None
    return name if isinstance(name, str) and name else None


def _completed_run(manifest: Mapping, partition: str) -> bool:
    config = manifest["effective_config"]
    return (
        manifest["operation"] == "execute" and manifest["technical_status"] == "completed"
        and config.get("command") == study_write.RUN_ML and config.get("partition") == partition
    )


def _manifests(study: Path) -> list[dict]:
    return [layout.read_manifest(study, attempt_id) for attempt_id in layout.attempt_ids(study)]


def opening(study: Path, spec: dict, declaration: Mapping) -> Opening | None:
    """The Study's opening of its final test, or None while it is sealed.

    Sealed for a protected Study, a Workload that does not declare the opening, no Decision `journey:final_test` that
    `opens`, a first such Decision that no longer applies, or one that does not name exactly one development Configuration
    other than the reference.
    """
    if evaluator.is_protected(spec) or not declared(declaration):
        return None
    first = next((row for row in decisions.history(study) if row.get("question_id") == QUESTION_ID and opens(row)), None)
    if first is None or first["applies"] is not True or first["revision"] != spec["revision"]:
        return None
    cited = set(first["cited_ids"])
    named = {
        _configuration(manifest) for manifest in _manifests(study)
        if manifest["attempt_id"] in cited and _completed_run(manifest, DEV)
    } - {BASELINE, None}
    if len(named) != 1:
        return None
    return Opening(first["decision_id"], named.pop(), first["write_sequence"])


def opens(record: Mapping) -> bool:
    """Whether a Decision `journey:final_test` can open the final test: the person's, or a default the automation recorded with the
    engine's reason while the decision authority in force was automatic. `decide` refuses any other `proxy` Decision of this question."""
    if record["author"] == "human":
        return True
    return (
        record.get("source") == AUTOMATION_SOURCE and record.get("decision_authority") == decisions.AUTOMATIC
        and (record.get("rationale") or {}).get("origin") == decisions.ENGINE
    )


def recorded_opening(journal: Sequence[Mapping]) -> tuple[int, Mapping] | None:
    """The first final-test access event and its one-based journal position."""
    return next(
        ((position, entry["final_test_opening"]) for position, entry in enumerate(journal, 1)
         if "final_test_opening" in entry), None,
    )


def legacy_opening_position(study: Path, journal: Sequence[Mapping]) -> int | None:
    """Locate a legacy final Attempt by its own journal entries, with no opening time."""
    final_runs = {
        row["attempt_id"]: row["request_id"] for row in _manifests(study)
        if row["operation"] == "execute"
        and row["effective_config"].get("command") == study_write.RUN_ML
        and row["effective_config"].get("partition") == PUBLIC_CHECK
    }
    if not final_runs:
        return None
    begins = {}
    finished = set()
    opened = []
    for position, row in enumerate(journal, 1):
        if row["command"] != study_write.RUN_ML:
            continue
        request = row["request_id"]
        if row["phase"] == write_journal.BEGIN:
            begins[request] = position
            continue
        start = begins.pop(request, None)
        if start is not None and any(
            item["kind"] == study_write.ATTEMPT and item["id"] in final_runs and final_runs[item["id"]] == request
            for item in row["written"]
        ):
            finished.add(request)
            opened.append(start)
    # A legacy Attempt only starts after source access. A killed writer may have left only its begin entry.
    opened.extend(begins[request] for request in set(final_runs.values()) - finished if request in begins)
    return min(opened, default=None)


def has_opened_before(study: Path) -> bool:
    """Legacy final Attempts establish prior access without supplying a time for it."""
    return recorded_opening(write_journal.entries(study)) is not None or opened_rows(_manifests(study)) > 0


def require_open(study: Path, spec: dict, declaration: Mapping) -> Opening:
    """The opening, or the refusal of a sealed final test, before any final-test record is opened."""
    return _required(study, spec, declaration)


def _required(study: Path, spec: dict, declaration: Mapping) -> Opening:
    if evaluator.is_protected(spec):
        raise refusal("a protected Study's final test runs at the evaluator")
    if not declared(declaration):
        raise refusal("this Workload does not open its final test in the walk")
    found = opening(study, spec, declaration)
    if found is None:
        raise refusal(
            "it opens only once a Decision journey:final_test of the person, or of the automatic decision authority, applies and names one "
            "development Configuration"
        )
    return found


def require_fit(study: Path, spec: dict, declaration: Mapping, config_id: str, request_id: str) -> Opening:
    """Permit one final fit of the named Configuration or of the reference, once each.

    A fit that failed technically does not count: the opening may run that Configuration again.
    """
    found = _required(study, spec, declaration)
    allowed = (found.configuration, BASELINE)
    if config_id not in allowed:
        raise refusal("the opening runs only the Configuration its Decision names and the reference", allowed=list(allowed))
    for manifest in _manifests(study):
        effective = manifest["effective_config"]
        if (
            effective.get("partition") == PUBLIC_CHECK and _configuration(manifest) == config_id
            and manifest.get("request_id") != request_id and manifest["technical_status"] != "failed"
        ):
            raise refusal("this Configuration was already run on the final test", attempt_id=manifest["attempt_id"])
    return found


def final_side(study: Path, observation_set_id: str) -> tuple[dict, dict] | None:
    """The Observation set and manifest of a final-test Attempt, or None for any other Observation set."""
    found = layout.find_observation_set(study, observation_set_id)
    if found is None:
        return None
    observation, manifest = found
    partitions = (observation["provenance"].get("partition"), manifest["effective_config"].get("partition"))
    return (observation, manifest) if PUBLIC_CHECK in partitions else None


def require_assessment(study: Path, spec: dict, declaration: Mapping, observation: dict, manifest: dict) -> Opening:
    """Permit one Assessment of each of the two final fits."""
    found = _required(study, spec, declaration)
    if (
        observation["provenance"].get("partition") != PUBLIC_CHECK
        or manifest["effective_config"].get("partition") != PUBLIC_CHECK
        or manifest["effective_config"].get("bounds") != BOUNDS
        or not _completed_run(manifest, PUBLIC_CHECK)
        or _configuration(manifest) not in (found.configuration, BASELINE)
    ):
        raise refusal("the opening assesses only its two final fits")
    if any(record["observation_set_id"] == observation["observation_set_id"] for record in layout.assessment_records(study)):
        raise refusal("this final fit was already assessed")
    return found


def require_comparison(study: Path, spec: dict, declaration: Mapping, control: Mapping, candidate: Mapping) -> Opening:
    """Permit the one Comparison: the reference's final Assessment as Control, the named Configuration's as Candidate."""
    found = _required(study, spec, declaration)
    if (control["configuration"], candidate["configuration"]) != (BASELINE, found.configuration):
        raise refusal("the opening compares the reference as Control with the Configuration its Decision names as Candidate")
    final_assessments = {control["assessment"]["assessment_id"], candidate["assessment"]["assessment_id"]}
    for record in layout.comparison_records(study):
        if {record["left_assessment_id"], record["right_assessment_id"]} & final_assessments:
            raise refusal("the final test was already compared", comparison_id=record["comparison_id"])
    return found


def freeze_basis(study: Path, declaration: Mapping):
    """What `exposure.record` freezes for a tabular Study: its own Workload copy and the Configurations it has run.

    The Protocol digest is the one `init` computed from the declaration the Study keeps (`dataset_source`
    `study_copy`). A Configuration's digest is the one of the declared content its Attempts record, so an Attempt of
    a Configuration run before the first Exposure is not `check_informed` and any other later one is.
    """

    def basis(spec: dict) -> dict:
        digests: dict[str, str] = {}
        for manifest in _manifests(study):
            name = _configuration(manifest)
            if name is None or manifest["technical_status"] != "completed":
                continue
            digest = exposure.configuration_digest_of(manifest)
            key = name if digests.get(name, digest) == digest else f"{name}@{manifest['attempt_id']}"
            digests[key] = digest
        return {"protocol_digest": canonical.digest(declaration), "dataset_source": "study_copy", "configuration_digests": digests}

    return basis


def opened_rows(manifests: Iterable[Mapping]) -> int:
    """The number of final-test Attempts among `manifests` (read only, for counts)."""
    return sum(1 for manifest in manifests if manifest["effective_config"].get("partition") == PUBLIC_CHECK)
