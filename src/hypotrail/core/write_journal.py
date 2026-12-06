"""The write journal of a Study, and the write sequence it gives (chadlis/hypotrail#107, slice #104).

A Study keeps a write sequence: a value that every write to the Study advances and that nothing else changes. It is the number of
entries of an append-only journal, `write_journal/<n>.json` (`n` is the entry's position, from 1, `%06d`). An entry is never
rewritten. `status --json` shows the value as the top-level key `write_sequence` (it takes no lock and writes nothing), and
`status --since N --json` also the entries after position N, as `writes_since` (`since(...)`).

Every command that writes appends two entries (D-033 on chadlis/hypotrail#75, amended by D-034 on chadlis/hypotrail#75):

- a `begin` entry just before its first write: `phase`, `command` and `request_id` (null for a command without one). The first authorized
  tabular final-test source access is itself a write and records `final_test_opening` on its `begin` entry;
- an `end` entry after its last write: `phase`, `command`, `request_id`, `outcome` and `written`, the ids written as
  `[{"kind", "id"}]`. `outcome` is `completed` (the command wrote what it set out to write), `refused` (a coded refusal stopped
  it after its first write) or `failed` (D-035 on chadlis/hypotrail#75, amended by D-036 on chadlis/hypotrail#75 and D-037 on chadlis/hypotrail#75). A reader does not treat that list as closed.

Each entry also carries `recorded_at`, the UTC time its writer declares when it appends the entry, as an ISO 8601 string from
`hypotrail.core.attempts.now`, the one clock of the records (owner decision D7 of D-981 on chadlis/hypotrail#75: "the write journal carries a declared
time, outside the identity of the records"). It is declared, not proven: nothing checks it against another clock. It is outside the identity of
every record: no digest, request identity, replay comparison or order reads it, and the order of the writes stays the entries' positions. An entry
written before the key existed has none, and a reader takes its time as unknown (null).

A command refused before its first write appends nothing: a replay, `STUDY_LOCKED`, `REQUEST_CONFLICT`, `PROTOCOL_CHANGED`, a
refusal of its arguments or of the ids a `decide` cites, and a `report` whose page shows `dev` Items only. A writer killed between its two entries leaves the
`begin` entry only: a killed writer has still written. A Study written before this slice holds no journal and shows 0.

A command that is given the write sequence its author read (`--read-sequence`, chadlis/hypotrail#108, D-033 on chadlis/hypotrail#75,
amended by D-034 on chadlis/hypotrail#75) compares it with the Study's under the writer lock, by `require_current(...)`: a value below the Study's is
`STUDY_CHANGED` (exit 6, stage `sequence`, `details` `read_sequence`, `write_sequence` and `writes_since`, the journal entries after
the value read), a value above it `WRITE_SEQUENCE_AHEAD` (exit 2, stage `sequence`, `details` `read_sequence` and `write_sequence`).
Either refusal comes before the command's first write, so it appends nothing.

One rule in one place: a writer reaches this module through `hypotrail.core.study_write`, whose `locked(...)` takes the Study's writer lock and
opens `writing(...)`, and whose `Write` calls `begin()` just before the command's first write and names what it wrote (`wrote(...)`, or `attempt(...)`
for an Attempt and its Observation set). `writing` appends the `end` entry once the block ends, however it ends. The caller holds the Study's writer
lock, so the position of an entry is the count of entries plus one.
"""

import contextlib
from pathlib import Path

from hypotrail.core import artifacts, attempts, contracts
from hypotrail.core import study as layout
from hypotrail.core.errors import EXIT_INFRASTRUCTURE, EXIT_LOCK_OR_CONFLICT, HypotrailError, InvalidInputError, coded_error

JOURNAL_DIR = "write_journal"
BEGIN, END = "begin", "end"
COMPLETED, REFUSED, FAILED = "completed", "refused", "failed"
SEQUENCE_STAGE = "sequence"
RECORDED_AT = "recorded_at"

def write_sequence(study) -> int:
    """The write sequence of the Study: the number of entries of its journal (0 for a Study written before the journal)."""
    return len(layout.record_names(study, JOURNAL_DIR))


def entries(study) -> list:
    """The journal's entries, in the order they were appended."""
    return layout.read_records(study, JOURNAL_DIR)


def _positions(study, kind: str) -> dict:
    """{id: the position, from 1, of the first entry whose `written` list names it} for the records of one kind."""
    positions: dict = {}
    for position, entry in enumerate(entries(study), 1):
        for item in entry.get("written", []):
            if item["kind"] == kind:
                positions.setdefault(item["id"], position)
    return positions


def assessment_order(study):
    """The key that orders the Assessments of the Study, the later one the greater: the write-journal position first, then `(recorded_at, id)`.

    The position is that of the first `end` entry whose `written` list names the Assessment, from 1; an Assessment that no entry names is at position 0, before every
    journaled one. It is read once, here: `status`, `assess` and `report` all order the Assessments with the key this returns.
    """
    positions = _positions(study, "assessment")

    def order(assessment: dict) -> tuple:
        return positions.get(assessment["assessment_id"], 0), assessment.get("recorded_at", ""), assessment["assessment_id"]

    return order


def comparison_order(study):
    """The key that orders the Comparisons of the Study as `status` lists them: the write-journal position, then the id.

    "A Comparison that no journal entry names is at position 0, before every journaled one, and ties break by `comparison_id`." (chadlis/hypotrail#160)
    """
    positions = _positions(study, "comparison")

    def order(comparison: dict) -> tuple:
        return positions.get(comparison["comparison_id"], 0), comparison["comparison_id"]

    return order


def read_sequence_fault(read_sequence) -> str | None:
    """Why `read_sequence` is not a value of `--read-sequence`, or None: the one rule, and its one message, of the command line and of the library.

    A value is a non-negative integer (a boolean is not one). `None` (not given) is not a fault.
    """
    if read_sequence is None:
        return None
    if isinstance(read_sequence, bool) or not isinstance(read_sequence, int) or read_sequence < 0:
        return f"--read-sequence takes a non-negative integer, not {read_sequence!r}"
    return None


def _ahead(read_sequence: int, current: int) -> InvalidInputError:
    return InvalidInputError(
        "WRITE_SEQUENCE_AHEAD",
        f"the write sequence read ({read_sequence}) is above the Study's ({current}); nothing was written",
        stage=SEQUENCE_STAGE,
        details={"read_sequence": read_sequence, "write_sequence": current},
    )


def since(study, read_sequence: int, *, include_previous: bool = False) -> tuple[int, list]:
    """The write sequence of the Study and the journal's entries after `read_sequence`, both from one listing of the journal.

    It takes no lock: a writer may append while it reads, and the one listing keeps the entries and the sequence in agreement.
    With `include_previous`, return the captured prefix in full, while still checking the requested sequence.
    A value above the Study's is `WRITE_SEQUENCE_AHEAD`, as for a write.
    """
    names = layout.record_names(study, JOURNAL_DIR)
    if read_sequence > len(names):
        raise _ahead(read_sequence, len(names))
    start = 0 if include_previous else read_sequence
    return len(names), [layout.read_record(study, f"{JOURNAL_DIR}/{name}") for name in names[start:]]


def study_changed(read_sequence: int, current: int, writes_since: list) -> HypotrailError:
    """Report a stale sequence and the journal entries after it from the same snapshot."""
    return HypotrailError(
        "STUDY_CHANGED",
        f"the Study was written to after the write sequence read ({read_sequence}): it is at {current}; nothing was written (read it again)",
        stage=SEQUENCE_STAGE,
        details={"read_sequence": read_sequence, "write_sequence": current, "writes_since": writes_since},
        exit_code=EXIT_LOCK_OR_CONFLICT,
    )


def require_current(study, read_sequence) -> None:
    """Refuse a write made on a write sequence that is not the Study's: the caller holds the writer lock. `None` (not given) is never refused."""
    if read_sequence is None:
        return
    current = write_sequence(study)
    if read_sequence > current:
        raise _ahead(read_sequence, current)
    if read_sequence < current:
        raise study_changed(read_sequence, current, entries(study)[read_sequence:])


def recorded_at(entry: dict) -> str | None:
    """The time the entry's writer declared, or None for an entry written before entries carried one."""
    return entry.get(RECORDED_AT)


def _append(study, entry: dict) -> None:
    entry = {**entry, RECORDED_AT: attempts.now()}  # read through the module, so that a test that freezes `attempts.now` freezes it here too
    contracts.validate(entry)
    position = write_sequence(study) + 1
    artifacts.publish_record(study, f"{JOURNAL_DIR}/{position:06d}.json", entry, role="write_journal")


class _Session:
    """What one writing command has done so far, for its `end` entry."""

    def __init__(self, study, command: str, request_id):
        self.study, self.command, self.request_id = Path(study), command, request_id
        self.begun = False
        self.written: list = []
        self.attempt_id = None

    def begin(self, *, final_test_opening: dict | None = None) -> None:
        """Append the `begin` entry, once: call it just before the command's first write."""
        if not self.begun:
            entry = {"phase": BEGIN, "command": self.command, "request_id": self.request_id}
            if final_test_opening is not None:
                entry["final_test_opening"] = final_test_opening
            _append(self.study, entry)
            self.begun = True

    def wrote(self, kind: str, identifier: str) -> None:
        item = {"kind": kind, "id": identifier}
        if item not in self.written:
            self.written.append(item)

    def _written(self) -> list:
        """The ids written: an Attempt, and its Observation set once the Attempt published one."""
        found = list(self.written)
        if self.attempt_id is not None:
            try:
                manifest = layout.read_manifest(self.study, self.attempt_id)
            except Exception:
                return found  # the Attempt's manifest was never written: nothing is named
            found.insert(0, {"kind": "attempt", "id": self.attempt_id})
            for ref in layout.observation_set_refs(manifest):
                found.append({"kind": "observation_set", "id": layout.read_record(self.study, ref["path"])["observation_set_id"]})
        return found

    def end(self, outcome: str) -> None:
        _append(
            self.study,
            {"phase": END, "command": self.command, "request_id": self.request_id, "outcome": outcome, "written": self._written()},
        )


def _outcome_of(error: Exception, has_attempt: bool) -> str:
    """`failed` for any error of a command that leaves an Attempt, and for a technical error (exit 4); else `refused` (D-037 on chadlis/hypotrail#75)."""
    if has_attempt or coded_error(error).exit_code == EXIT_INFRASTRUCTURE:
        return FAILED
    return REFUSED


@contextlib.contextmanager
def writing(study, command: str, request_id=None, *, has_attempt: bool = False):
    """Journal the command's writes: the caller holds the writer lock. Nothing is appended unless `begin()` is called.

    `has_attempt` is true for a command that records an Attempt (`run`, `import`): any error after its `begin` leaves a `failed`
    Attempt, so its outcome is `failed` whatever the exit code.
    """
    session = _Session(study, command, request_id)
    try:
        yield session
    except Exception as error:
        if session.begun:
            with contextlib.suppress(Exception):  # the error that stopped the command is the one that is raised
                session.end(_outcome_of(error, has_attempt))
        raise
    else:
        if session.begun:
            session.end(COMPLETED)
