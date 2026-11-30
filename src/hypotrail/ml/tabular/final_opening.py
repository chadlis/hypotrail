"""Metadata-only validation of Write and Exposure receipts for one tabular final opening."""

from dataclasses import dataclass
from uuid import UUID

from hypotrail.core import canonical, contracts, decisions, study_write as write, write_journal
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.partitions import PUBLIC_CHECK
from hypotrail.ml.tabular.variants import variant_choice_id


_SLOTS = (
    (write.RUN_ML, (write.ATTEMPT, "observation_set")),
    (write.RUN_ML, (write.ATTEMPT, "observation_set")),
    (write.ASSESS, (write.FREEZE, write.EXPOSURE, write.ASSESSMENT)),
    (write.ASSESS, (write.EXPOSURE, write.ASSESSMENT)),
    (write.COMPARE, (write.EXPOSURE, write.COMPARISON)),
)
OPENING_JOURNAL_ENTRIES = 2 * (1 + len(_SLOTS))


def opening_receipts_match(journal, exposures, *, decision, read_sequence, fit_requests):
    """Validate a prefix using complete, owned metadata snapshots from the same writer lock.

    The caller supplies the applicable authenticated Decision and its selected and baseline
    fit request IDs, in order. This checks receipt structure and Exposure linkage only. It
    does not authenticate Decisions, fit arguments, or the contents of minted records.
    """
    if (
        not isinstance(journal, (tuple, list)) or not isinstance(exposures, (tuple, list))
        or not isinstance(decision, dict) or decision.get("question_id") != "journey:final_test"
        or decision.get("author") != "human"
    ):
        return False
    position = decision.get("write_sequence")
    if type(position) is not int or position <= 0 or position % 2 != 1:
        return False
    after_decision = position + 1
    if (
        type(read_sequence) is not int
        or not 0 <= after_decision <= read_sequence or read_sequence != len(journal)
        or not isinstance(fit_requests, (tuple, list)) or len(fit_requests) != 2
        or not all(isinstance(request, str) and request for request in fit_requests)
        or fit_requests[0] == fit_requests[1]
    ):
        return False
    size = read_sequence - after_decision
    if size % 2 or size > 2 * len(_SLOTS) or len(exposures) != max(0, size // 2 - 2):
        return False

    seen = set()
    minted = []
    try:
        if not decisions.receipt_matches(journal, decision):
            return False
        for index, row in enumerate(journal[:after_decision]):
            contracts.validate(row)
            if index % 2 == 0:
                if row["phase"] != write_journal.BEGIN:
                    return False
            else:
                begin = journal[index - 1]
                if (row["phase"] != write_journal.END or row["command"] != begin["command"]
                        or row["request_id"] != begin["request_id"]):
                    return False
            if row["request_id"] in fit_requests:
                return False
            for item in row.get("written", ()):
                if item["kind"] in (write.FREEZE, write.EXPOSURE):
                    return False
                seen.add(item["id"])
        for slot, (command, kinds) in enumerate(_SLOTS[:size // 2]):
            offset = after_decision + 2 * slot
            begin, end = journal[offset:offset + 2]
            request = fit_requests[slot] if slot < 2 else None
            if begin != dict(phase=write_journal.BEGIN, command=command, request_id=request):
                return False
            contracts.validate(end)
            if (end["phase"] != write_journal.END or end["command"] != command
                    or end["request_id"] != request or end["outcome"] != write_journal.COMPLETED):
                return False
            if tuple(item["kind"] for item in end["written"]) != kinds:
                return False
            claims = {}
            for item in end["written"]:
                identifier = item["id"]
                if str(UUID(identifier)) != identifier or identifier in seen:
                    return False
                seen.add(identifier)
                claims[item["kind"]] = identifier
            minted.append(claims)
        for slot, exposure in enumerate(exposures, 2):
            contracts.validate(exposure)
            sides = (0, 1) if slot == 4 else (slot - 2,)
            if (
                exposure["entry_id"] != minted[slot][write.EXPOSURE]
                or exposure["freeze_id"] != minted[2][write.FREEZE]
                or exposure["attempt_ids"] != sorted(minted[i][write.ATTEMPT] for i in sides)
                or exposure["assessment_ids"] != sorted(minted[i + 2][write.ASSESSMENT] for i in sides)
                or exposure["comparison_ids"] != ([minted[4][write.COMPARISON]] if slot == 4 else [])
            ):
                return False
    except (IntegrityError, KeyError, ValueError, TypeError):
        return False
    return True


@dataclass(frozen=True)
class OpeningChoice:
    option_id: str
    configuration: str
    revision: str
    choice_id: str
    criterion_id: str


def bind_opening_choice(*, revision, declaration, selection, criterion, value) -> OpeningChoice | None:
    """Bind an old-format regression opening value to verified native selection metadata.

    selection is the completed variant_selection snapshot, including its model_choice.
    The caller supplies the latest verified criterion row from the same revision and snapshot.
    This pure value conversion cannot establish the provenance of those inputs.
    """
    if not isinstance(value, dict) or set(value) != {"model", "rule"} or value["rule"] is not None:
        return None
    if not isinstance(revision, str) or not revision or not isinstance(selection, dict):
        return None
    if not isinstance(declaration, dict):
        return None
    final_test = declaration.get("final_test")
    memberships = declaration.get("memberships")
    sealed_size = memberships.get(PUBLIC_CHECK) if isinstance(memberships, dict) else None
    integral_size = type(sealed_size) is int or (type(sealed_size) is float and sealed_size.is_integer())
    if (
        not isinstance(final_test, dict) or final_test.get("opened_in_walk") is not True
        or not integral_size or sealed_size <= 0
    ):
        return None
    choice = selection.get("model_choice")
    variants = selection.get("decision")
    for row, step in ((criterion, "success_criterion"), (variants, "model_variant"), (choice, "model_choice")):
        if (
            not isinstance(row, dict) or row.get("question_id") != f"journey:{step}"
            or row.get("revision") != revision or row.get("applies") is not True
            or not isinstance(row.get("decision_id"), str) or not row["decision_id"]
            or type(row.get("write_sequence")) is not int or row["write_sequence"] < 1
        ):
            return None
    if max(criterion["write_sequence"], variants["write_sequence"]) >= choice["write_sequence"]:
        return None
    adopted = selection.get("adopted")
    try:
        if variants.get("option_id") != variant_choice_id(declaration, adopted):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    comparisons = selection.get("comparisons")
    if (
        not isinstance(comparisons, (list, tuple)) or len(comparisons) != len(adopted) + 1
        or not all(isinstance(identifier, str) and identifier for identifier in comparisons)
        or len({revision, *comparisons}) != len(comparisons) + 1
        or choice.get("cited_ids") != sorted([revision, *comparisons])
    ):
        return None
    slot = choice.get("option_id")
    if not isinstance(slot, str) or value["model"] != slot:
        return None
    configurations = {"fit.linear": "linear", "fit.baseline": "mean_baseline"}
    configurations.update(zip(("fit.variant", "fit.variant:2", "fit.variant:3"), adopted))
    if slot not in configurations:
        return None
    return OpeningChoice(
        canonical.dumps(value).decode("utf-8"), configurations[slot], revision, choice["decision_id"], criterion["decision_id"],
    )


def _decision_snapshot_matches(journal, records) -> bool:
    minted = [item["id"] for row in journal for item in row.get("written", ()) if item["kind"] == write.DECISION]
    identifiers = [record["decision_id"] for record in records]
    requests_started = [
        row["request_id"] for row in journal if row["phase"] == write_journal.BEGIN and row["request_id"] is not None
    ]
    if minted != identifiers or len(set(minted)) != len(minted) or len(set(requests_started)) != len(requests_started):
        return False
    for record in records:
        contracts.validate(record)
        if record["kind"] != write.DECISION or not decisions.receipt_matches(journal, record):
            return False
    return True


def opening_fit_requests(*, choice, confirmed_opening, records, journal, exposures, read_sequence) -> tuple[str, str] | None:
    """Return the selected and reference request identities for a verified opening prefix.

    A locked caller must supply the bound OpeningChoice, complete owned snapshot, and
    independently confirmed human Decision. A human author field is not confirmation.
    The returned identities include consumed slots and confer no permission to run them.
    """
    if (
        not isinstance(choice, OpeningChoice) or not isinstance(confirmed_opening, dict)
        or not isinstance(records, (list, tuple)) or not isinstance(journal, (list, tuple))
    ):
        return None
    try:
        if not _decision_snapshot_matches(journal, records):
            return None
        openings = [record for record in records if record.get("question_id") == "journey:final_test"]
        if len(openings) != 1 or openings[0] != confirmed_opening:
            return None
        opening = openings[0]
        citations = [choice.revision, choice.choice_id, choice.criterion_id]
        if (
            len(set(citations)) != 3 or opening["cited_ids"] != sorted(citations)
            or opening["option_id"] != choice.option_id or opening["revision"] != choice.revision
            or opening["author"] != "human" or opening["read_sequence"] != opening["write_sequence"] - 1
        ):
            return None
        # Each dependency must still be its revision's latest record for its own question.
        latest = {row.get("question_id"): row for row in records if row["revision"] == choice.revision}
        model = latest["journey:model_choice"]
        criterion = latest["journey:success_criterion"]
        if (
            model["decision_id"] != choice.choice_id or criterion["decision_id"] != choice.criterion_id
            or criterion["write_sequence"] >= model["write_sequence"]
            or model["write_sequence"] >= opening["write_sequence"]
            or canonical.dumps({"model": model["option_id"], "rule": None}).decode("utf-8") != choice.option_id
        ):
            return None
        identity = [*citations, opening["decision_id"], choice.option_id]
        requests = tuple(
            "journey-final-" + canonical.digest([*identity, role, configuration])
            for role, configuration in (("selected", choice.configuration), ("reference", "mean_baseline"))
        )
        if opening_receipts_match(journal, exposures, decision=opening, read_sequence=read_sequence, fit_requests=requests):
            return requests
    except (AttributeError, IntegrityError, KeyError, TypeError, ValueError):
        return None
    return None



@dataclass(frozen=True)
class OpeningStep:
    """The next operation and its verified inputs at one Write sequence."""

    command: str
    # Configuration for a fit, Observation set ID for an Assessment, left and right IDs for a Comparison.
    inputs: tuple[str, ...]
    read_sequence: int
    request_id: str | None = None


def next_opening_step(*, choice, confirmed_opening, records, journal, exposures, read_sequence) -> OpeningStep | None:
    """Describe one operation from the verified prefix under the caller's writer lock.

    The confirmation must come from an independent trusted caller. This describes
    the next operation and does not authorize it or validate the minted payloads.
    """
    requests = opening_fit_requests(
        choice=choice, confirmed_opening=confirmed_opening, records=records, journal=journal,
        exposures=exposures, read_sequence=read_sequence,
    )
    if requests is None:
        return None
    first = confirmed_opening["write_sequence"] + 1
    receipts = journal[first + 1:read_sequence:2]
    slot = len(receipts)
    if slot == len(_SLOTS):
        return None
    command, _ = _SLOTS[slot]
    if slot < 2:
        configuration = (choice.configuration, "mean_baseline")[slot]
        return OpeningStep(command, (configuration,), read_sequence, requests[slot])
    if slot < 4:
        observation_set = receipts[slot - 2]["written"][-1]["id"]
        return OpeningStep(command, (observation_set,), read_sequence)
    control, candidate = (receipts[i]["written"][-1]["id"] for i in (3, 2))
    return OpeningStep(command, (control, candidate), read_sequence)


def completed_opening_citations(*, choice, confirmed_opening, records, journal, exposures, read_sequence) -> tuple[str, str, str] | None:
    """Project the original final Assessment and Comparison IDs from an owned completed snapshot.

    The independently confirmed Decision and its choice come from the opening's own history.
    The locked caller must supply the full owned journal, Decisions and Exposure metadata.
    These IDs describe past evidence and do not authorize or resume any opening.
    """
    if (
        not isinstance(confirmed_opening, dict) or not isinstance(journal, (list, tuple))
        or not isinstance(records, (list, tuple)) or type(read_sequence) is not int
        or read_sequence != len(journal) or read_sequence % 2
    ):
        return None
    position = confirmed_opening.get("write_sequence")
    if type(position) is not int or position <= 0 or position % 2 != 1:
        return None
    end = position - 1 + OPENING_JOURNAL_ENTRIES
    if end > read_sequence:
        return None
    try:
        if not _decision_snapshot_matches(journal, records):
            return None
        later_records = [record for record in records if record["write_sequence"] > end]
        if any(record["question_id"] == "journey:final_test" for record in later_records):
            return None
        initial_records = [record for record in records if record["write_sequence"] <= end]
        if opening_fit_requests(
            choice=choice, confirmed_opening=confirmed_opening, records=initial_records,
            journal=journal[:end], exposures=exposures, read_sequence=end,
        ) is None:
            return None
        opening_ids = {
            item["id"] for row in journal[position + 2:end:2] for item in row["written"]
        }
        for i in range(end, read_sequence, 2):
            begin, receipt = journal[i:i + 2]
            contracts.validate(begin)
            contracts.validate(receipt)
            if (
                begin["phase"] != write_journal.BEGIN or receipt["phase"] != write_journal.END
                or (begin["command"], begin["request_id"]) != (receipt["command"], receipt["request_id"])
                or any(item["kind"] in (write.EXPOSURE, write.FREEZE) or item["id"] in opening_ids
                       for item in receipt["written"])
            ):
                return None
        return (
            exposures[0]["assessment_ids"][0], exposures[1]["assessment_ids"][0],
            exposures[2]["comparison_ids"][0],
        )
    except (AttributeError, IntegrityError, KeyError, TypeError, ValueError):
        return None
