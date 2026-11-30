"""Metadata-only validation of Write and Exposure receipts for one tabular final opening."""

from uuid import UUID

from hypotrail.core import contracts, decisions, study_write as write, write_journal
from hypotrail.core.errors import IntegrityError


_SLOTS = (
    (write.RUN_ML, (write.ATTEMPT, "observation_set")),
    (write.RUN_ML, (write.ATTEMPT, "observation_set")),
    (write.ASSESS, (write.FREEZE, write.EXPOSURE, write.ASSESSMENT)),
    (write.ASSESS, (write.EXPOSURE, write.ASSESSMENT)),
    (write.COMPARE, (write.EXPOSURE, write.COMPARISON)),
)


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
