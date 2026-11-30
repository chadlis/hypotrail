from copy import deepcopy
from uuid import UUID

import pytest

from hypotrail.ml.tabular.final_opening import opening_receipts_match


def uid(n):
    return str(UUID(int=n))


def metadata():
    writes, exposures = [], []
    for i, (command, request, written) in enumerate((
        ("run ml", "selected-fit", [("attempt", 1), ("observation_set", 2)]),
        ("run ml", "reference-fit", [("attempt", 3), ("observation_set", 4)]),
        ("assess", None, [("freeze", 5), ("exposure", 6), ("assessment", 7)]),
        ("assess", None, [("exposure", 8), ("assessment", 9)]),
        ("compare", None, [("exposure", 10), ("comparison", 11)]),
    )):
        shared = {"command": command, "request_id": request}
        writes.extend([dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                      written=[{"kind": k, "id": uid(n)} for k, n in written])])
        if i >= 2:
            exposures.append(dict(kind="exposure", schema_version="exposure/1",
                                  recorded_at="2026-01-01T00:00:00Z", freeze_id=uid(5),
                                  entry_id=uid((6, 8, 10)[i-2]),
                                  attempt_ids=[[uid(1)], [uid(3)], [uid(1), uid(3)]][i-2],
                                  assessment_ids=[[uid(7)], [uid(9)], [uid(7), uid(9)]][i-2],
                                  comparison_ids=[uid(11)] if i == 4 else []))
    return writes, exposures


def decision_receipt(offset=0):
    decision = dict(question_id="journey:final_test", author="human", write_sequence=offset+1,
                    request_id="invented-final-mark", decision_id=uid(99))
    shared = dict(command="decide", request_id=decision["request_id"])
    return decision, [dict(shared, phase="begin"), dict(shared, phase="end", outcome="completed",
                      written=[{"kind": "decision", "id": uid(99)}])]


def matches(writes, exposures):
    decision, anchor = decision_receipt()
    writes = anchor + writes
    return opening_receipts_match(writes, exposures, decision=decision, read_sequence=len(writes),
                                  fit_requests=("selected-fit", "reference-fit"))


@pytest.mark.parametrize("count", range(6))
def test_ordered_prefix(count):
    writes, exposures = metadata()
    assert matches(writes[:2*count], exposures[:max(0, count-2)])


def test_interrupted_foreign_retry_and_extra_writes():
    writes, exposures = metadata()
    for i in range(5):
        assert not matches(writes[:2*i+1], exposures[:max(0, i-2)])
        damaged = deepcopy(writes)
        damaged[2*i+1]["outcome"] = "failed"
        assert not matches(damaged, exposures)
    assert not matches(writes + writes[:2], exposures)
    assert not matches(writes[2:4] + writes[:2] + writes[4:], exposures)
    assert not matches(writes, exposures + exposures[:1])


def test_foreign_exposure_and_reused_ids():
    writes, exposures = metadata()
    for field in ("freeze_id", "entry_id", "attempt_ids", "assessment_ids", "comparison_ids"):
        damaged = deepcopy(exposures)
        damaged[-1][field] = exposures[0][field] if field != "freeze_id" else uid(12)
        assert not matches(writes, damaged)
    writes[3]["written"][0]["id"] = uid(1)
    assert not matches(writes[:4], [])


def test_stale_cursor_prior_exposure_and_prior_claim():
    writes, exposures = metadata()
    def check(history, offset, cursor):
        decision, anchor = decision_receipt(offset)
        history = history[:offset] + anchor + history[offset:]
        return opening_receipts_match(history, [], decision=decision, read_sequence=cursor + 2,
                                      fit_requests=("selected-fit", "reference-fit"))
    assert not check(writes[:2], 0, 0)
    assert not check(writes[:2] + writes[:2], 2, 4)
    assert not check(writes[:6], 6, 6)


@pytest.mark.parametrize("field,value", [("author", "proxy"), ("question_id", "journey:model_choice"),
                                         ("write_sequence", True), ("decision_id", uid(20))])
def test_wrong_decision_anchor(field, value):
    decision, anchor = decision_receipt()
    decision[field] = value
    assert not opening_receipts_match(anchor, [], decision=decision, read_sequence=2,
                                      fit_requests=("selected-fit", "reference-fit"))


@pytest.mark.parametrize("replacement", [None, {}, {"phase": "end"}, {"outcome": "unknown"}])
def test_malformed_receipts(replacement):
    writes, exposures = metadata()
    writes[5] = replacement
    assert not matches(writes, exposures)
