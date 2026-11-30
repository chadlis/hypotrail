"""Journal identities shared by the native Models producer and the Variants Decision writer."""

import re
from collections.abc import Mapping, Sequence

from hypotrail.core import canonical, study_write, write_journal
from hypotrail.core.errors import IntegrityError

CONFIGURATIONS = ("mean_baseline", "linear")
RECORD_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def model_requests(spec: Mapping, continuation: Mapping) -> tuple[str, ...]:
    """Derive one request per Configuration from the keeping revision and Decision."""
    identity = canonical.digest([spec["revision"], continuation["decision_id"]])
    return tuple(f"journey-models-{identity}-{configuration}" for configuration in CONFIGURATIONS)


def invalid_prefix() -> IntegrityError:
    return IntegrityError(
        "ARTIFACT_INTEGRITY", "The recorded development Models prefix could not be verified.", stage="journey",
    )


def written_ids(entries: Sequence[Mapping], command: str, request: str | None, *kinds: str) -> tuple[str, ...]:
    if len(entries) != 2:
        raise invalid_prefix()
    begin, end = entries
    written = end.get("written") or ()
    if (
        begin["phase"] != write_journal.BEGIN or end["phase"] != write_journal.END
        or begin["command"] != command or end["command"] != command
        or begin["request_id"] != request or end["request_id"] != request
        or end.get("outcome") != write_journal.COMPLETED
        or tuple(item["kind"] for item in written) != kinds
        or any(not RECORD_ID.fullmatch(item["id"]) for item in written)
    ):
        raise invalid_prefix()
    return tuple(item["id"] for item in written)


def assessment_pair(entries: Sequence[Mapping], spec: Mapping, continuation: Mapping) -> tuple[str, str]:
    """Resolve both Assessments from the four completed Writes following this Continue."""
    start = continuation["write_sequence"] + 1
    pair = []
    seen = {continuation["decision_id"]}
    for request in model_requests(spec, continuation):
        attempt, observations = written_ids(
            entries[start:start + 2], study_write.RUN_ML, request, study_write.ATTEMPT, "observation_set",
        )
        assessment, = written_ids(entries[start + 2:start + 4], study_write.ASSESS, None, study_write.ASSESSMENT)
        ids = {attempt, observations, assessment}
        if len(ids) != 3 or not seen.isdisjoint(ids):
            raise invalid_prefix()
        seen.update(ids)
        pair.append(assessment)
        start += 4
    return tuple(pair)
