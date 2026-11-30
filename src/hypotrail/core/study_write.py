"""The write protocol that every Study writer shares (ADR 0004).

A writer calls `check_arguments` (a writer with a `request_id`) or `check_read_sequence` before anything else, does its own checks that come before
the lock, then works inside `locked(...)`, which takes the writer lock, enforces the Study scope, and opens the write journal.
A writer with a `request_id` checks replay, the Study's request ID namespace and the write sequence in that order. Other writers call
`require_current()`. Creating a Study takes neither check. A report takes the lock when it records an Exposure or enforces a guarded scope.
A writer supplies its command, request identity, replay check and writes. It calls `begin()` just before the first write. `exposure.record`
calls `begin()` for `assess`, `compare` and `report` when the command records an Exposure.
"""

import contextlib
from pathlib import Path

from hypotrail.core import decisions, deviations, evaluator, lock, requests, write_journal  # `decisions` and `deviations` import this module too: each uses the other only when called
from hypotrail.core import study as layout
from hypotrail.core.errors import InvalidInputError

RUN_ML = "run ml"
RUN_AGENT = "run agent"
IMPORT_ML = "import ml"
IMPORT_AGENT = "import agent"
DECIDE = "decide"
DEVIATION = "deviation"
INIT = "init"
INIT_NEW_REVISION = "init --new-revision"
ASSESS = "assess"
COMPARE = "compare"
RECOVER = "recover"
REPORT = "report"
REVIEW_IMPORT = "review import"
EXPLORE = "explore"
JOURNEY = "journey"

DECISION = "decision"
DECLARED_DEVIATION = "declared_deviation"
REVISION = "revision"
ASSESSMENT = "assessment"
COMPARISON = "comparison"
ATTEMPT = "attempt"
FREEZE = "freeze"
EXPOSURE = "exposure"
RANKING_REVIEW = "ranking_review"
EXPLORATION = "exploration"
TARGET_LOOK = "target_look"
EXPLORATION_WITHOUT_TARGET = "exploration_without_target"
EXPLORATIONS_DIR = "explorations"


def invalid_arguments(message: str, command: str) -> InvalidInputError:
    """An `INVALID_ARGUMENTS` refusal whose `details` are `{"command": "hypotrail <command>"}`, the form the parser gives."""
    return InvalidInputError("INVALID_ARGUMENTS", message, stage="config", details={"command": f"hypotrail {command}"})


def check_read_sequence(command: str, read_sequence) -> None:
    """The first argument check of a writer, before any lock: the value of `--read-sequence`.

    `command` is the command's name as the command line shows it, which `init --new-revision` gives as `init`.
    """
    fault = write_journal.read_sequence_fault(read_sequence)
    if fault is not None:
        raise invalid_arguments(fault, command)


def check_arguments(command: str, read_sequence, request_id) -> None:
    """The first two argument checks of a writer that has a `request_id`, before any lock: the value of `--read-sequence`, then that `--request-id` is not empty."""
    check_read_sequence(command, read_sequence)
    if not request_id:
        raise InvalidInputError("REQUEST_ID_EMPTY", "--request-id must not be empty", stage="request", details={})


def _has_recorded_request(study, request_id: str) -> bool:
    """Check the request namespace before the lock. Resolve replay or conflict under the lock."""
    return (
        decisions.find_by_request(study, request_id) is not None
        or layout.find_by_request(study, request_id) is not None
        or deviations.find_by_request(study, request_id) is not None
        or _find_exploration(study, request_id) is not None
    )


def _find_exploration(study, request_id: str) -> str | None:
    spec = layout.available_spec(study)
    if spec is None or layout.tabular_workload_ref(spec) is None:
        return None
    return _exploration_in(write_journal.entries(study), request_id)


def _exploration_in(entries, request_id: str) -> str | None:
    return next((
        item["id"]
        for entry in reversed(entries)
        if entry["command"] == EXPLORE and entry["request_id"] == request_id and entry.get("outcome") == write_journal.COMPLETED
        for item in entry["written"]
        if item["kind"] == EXPLORATION
    ), None)


class Write:
    """What a writer holds while it works under the writer lock."""

    def __init__(self, study, request_id: str, read_sequence, journal):
        self.study, self.request_id, self.read_sequence, self._journal = Path(study), request_id, read_sequence, journal

    def begin(self) -> None:
        """Append the `begin` entry, once: call it just before the command's first write."""
        self._journal.begin()

    def require_current(self) -> None:
        """Refuse a write made on a write sequence that is not the Study's: the writer has no replay to run first."""
        write_journal.require_current(self.study, self.read_sequence)

    def attempt(self, attempt_id: str) -> None:
        """Name the Attempt the command writes: its `end` entry names the Attempt and, once it exists, its Observation set."""
        self._journal.attempt_id = attempt_id

    def wrote(self, kind: str, identifier: str) -> None:
        """Name an id the command wrote, for its `end` entry."""
        self._journal.wrote(kind, identifier)

    def replay_attempt(self, check_recorded, *, read_claim=None, entries=()):
        """The Attempt recorded under the `request_id`, after `check_recorded(recorded)`, or None for a new request.

        For a new request, a `request_id` that names a decision or a Declared deviation is refused, then the write sequence is checked.
        `check_recorded` is the writer's own check of a recorded Attempt: it raises, or returns.
        """
        if read_claim is not None:
            recorded = self._owned_attempt_claim(read_claim, entries)
            if recorded is not None:
                check_recorded(recorded)
            else:
                self.require_current()
            return recorded
        recorded = layout.find_by_request(self.study, self.request_id)
        if recorded is not None:
            check_recorded(recorded)
            return recorded
        decision = decisions.find_by_request(self.study, self.request_id)
        if decision is not None:
            raise requests.conflict_with_a_decision(self.request_id, decision["decision_id"])
        self._refuse_a_declared_deviation()
        self._refuse_an_exploration()
        write_journal.require_current(self.study, self.read_sequence)
        return None

    def _owned_attempt_claim(self, read_claim, entries):
        """Check the Attempt request namespace using the caller's owned metadata reader and journal snapshot."""
        for identifier in layout.attempt_ids(self.study):
            record = read_claim(self.study, layout.attempt_manifest_path(identifier), ATTEMPT, identifier)
            if record["request_id"] == self.request_id:
                return record
        for folder, kind, conflict in (
            (decisions.DECISIONS_DIR, DECISION, requests.conflict_with_a_decision),
            (deviations.DEVIATIONS_DIR, DECLARED_DEVIATION, requests.conflict_with_a_declared_deviation),
        ):
            for name in layout.record_names(self.study, folder):
                identifier = name.removesuffix(".json").partition("-")[2]
                record = read_claim(self.study, f"{folder}/{name}", kind, identifier)
                if record["request_id"] == self.request_id:
                    raise conflict(self.request_id, identifier)
        if (identifier := _exploration_in(entries, self.request_id)) is not None:
            raise requests.conflict_with_an_exploration(self.request_id, identifier)
        return None

    def _refuse_a_declared_deviation(self) -> None:
        declared = deviations.find_by_request(self.study, self.request_id)
        if declared is not None:
            raise requests.conflict_with_a_declared_deviation(self.request_id, declared["declared_deviation_id"])

    def _refuse_an_exploration(self) -> None:
        if (identifier := _find_exploration(self.study, self.request_id)) is not None:
            raise requests.conflict_with_an_exploration(self.request_id, identifier)

    def replay_record(self, read_recorded, *, read_claim=None, entries=()):
        """Read a recorded Decision or exploration, or check a new request's namespace and Write sequence."""
        command = self._journal.command
        if command == DECIDE:
            find_recorded = decisions.find_by_request
        elif command == EXPLORE:
            find_recorded = _find_exploration
        else:
            raise ValueError("This writer does not replay a Decision or an exploration.")
        if read_claim is not None:
            if command != DECIDE:
                raise ValueError("Only a Decision writer uses the owned Decision request check.")
            for name in layout.record_names(self.study, decisions.DECISIONS_DIR):
                identifier = name.removesuffix(".json").partition("-")[2]
                record = read_claim(self.study, f"{decisions.DECISIONS_DIR}/{name}", DECISION, identifier)
                if record["request_id"] == self.request_id:
                    return read_recorded(record)
            for identifier in layout.attempt_ids(self.study):
                record = read_claim(self.study, layout.attempt_manifest_path(identifier), ATTEMPT, identifier)
                if record["request_id"] == self.request_id:
                    raise requests.conflict_with_an_attempt(self.request_id, identifier, DECIDE)
            for name in layout.record_names(self.study, deviations.DEVIATIONS_DIR):
                identifier = name.removesuffix(".json").partition("-")[2]
                record = read_claim(self.study, f"{deviations.DEVIATIONS_DIR}/{name}", DECLARED_DEVIATION, identifier)
                if record["request_id"] == self.request_id:
                    raise requests.conflict_with_a_declared_deviation(self.request_id, identifier)
            if (identifier := _exploration_in(entries, self.request_id)) is not None:
                raise requests.conflict_with_an_exploration(self.request_id, identifier)
            self.require_current()
            return None
        recorded = find_recorded(self.study, self.request_id)
        if recorded is not None:
            return read_recorded(recorded)
        attempt = layout.find_by_request(self.study, self.request_id)
        if attempt is not None:
            raise requests.conflict_with_an_attempt(self.request_id, attempt["attempt_id"], command)
        if command == EXPLORE:
            decision = decisions.find_by_request(self.study, self.request_id)
            if decision is not None:
                raise requests.conflict_with_a_decision(self.request_id, decision["decision_id"])
        self._refuse_a_declared_deviation()
        if command == DECIDE:
            self._refuse_an_exploration()
        self.require_current()
        return None

    def replay_deviation(self, check_recorded):
        """The Declared deviation recorded under the `request_id`, after `check_recorded(recorded)`, or None for a new request.

        For a new request, a `request_id` that names an Attempt or a decision is refused, then the write sequence is checked.
        """
        recorded = deviations.find_by_request(self.study, self.request_id)
        if recorded is not None:
            check_recorded(recorded)
            return recorded
        attempt = layout.find_by_request(self.study, self.request_id)
        if attempt is not None:
            raise requests.conflict_with_an_attempt(self.request_id, attempt["attempt_id"], DEVIATION)
        decision = decisions.find_by_request(self.study, self.request_id)
        if decision is not None:
            raise requests.conflict_with_a_decision(self.request_id, decision["decision_id"])
        self._refuse_an_exploration()
        write_journal.require_current(self.study, self.read_sequence)
        return None


@contextlib.contextmanager
def locked(
    study, command: str, request_id: str | None = None, *, read_sequence=None, has_attempt: bool = False,
    evaluator_stage: str | None = None, run_tool: bool = False, check_new_request=None, owned_spec=False,
):
    """Take the Study's writer lock and journal the command's writes; yield the `Write` of the command.

    `request_id` is None for a command that has none. `has_attempt` is true for a command that records an Attempt (`run`, `import`).
    Only evaluator commands supply `evaluator_stage`. A new Study binds its scope in `init` before reading any build payload.
    `check_new_request` validates a new request before locking. A claimed ID proceeds to the writer's locked replay check.
    """
    if check_new_request is not None and not _has_recorded_request(study, request_id):
        try:
            check_new_request()
        except InvalidInputError:
            # The request can have been recorded while the caller was validating it.
            if not _has_recorded_request(study, request_id):
                raise
    with lock.writer_lock(study):
        if command != INIT:
            spec = layout.read_owned_spec(study) if owned_spec else layout.read_spec(study)
            if evaluator_stage is None:
                evaluator.refuse_protected(spec, stage="study")
            else:
                evaluator.require_study(spec, stage=evaluator_stage, run_tool=run_tool)
        with write_journal.writing(study, command, request_id, has_attempt=has_attempt) as journal:
            yield Write(study, request_id, read_sequence, journal)
