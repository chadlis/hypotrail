"""A late success criterion is an exploratory Decision, on journal metadata alone."""

import pytest
from test_final_test_gate import _development_study, command, develop, fit, open_final_test, sequence

from hypotrail.core import decisions, study_write
from hypotrail.core import study as layout
from hypotrail.ml.tabular import claims, final_test


def _record(study, step, option, request_id, citation):
    return decisions.decide(
        study, author="human", request_id=request_id, read_sequence=sequence(study),
        prepare_answer=lambda _: {
            "question": step, "option": option, "author": "human", "source": None, "cited_ids": [citation],
            "question_id": f"journey:{step}", "option_id": option,
            "words": {"texts": [option], "channel": "chat_relayed", "by": None, "authenticated": False},
        },
    )[0]


@pytest.fixture(params=["event", "legacy", "interrupted"])
def opened_study(tmp_path, monkeypatch, request):
    study, _ = _development_study(tmp_path, monkeypatch)
    attempt = develop(study)["linear"]
    if request.param != "event":
        with pytest.raises(RuntimeError, match="before there is an Attempt"):
            with study_write.locked(study, study_write.RUN_ML, "legacy-final-metadata", has_attempt=True) as write:
                write.begin()
                raise RuntimeError("before there is an Attempt")
    _record(study, "error_metric", "mae", "criterion-metric", attempt)
    _record(study, "success_criterion", "mae_reduction:0.1", "criterion-before", attempt)
    opening, _ = open_final_test(study, [attempt])
    opened_at = "2026-02-01T10:12:34+00:00"
    if request.param != "event":
        code, result, _ = fit(study, "linear", request_id="legacy-final-metadata")
        assert code == 0
        # The real journal contains the Attempt's begin/end positions. Substitute just its manifest's partition.
        recorded = layout.read_manifest(study, result["attempt"]["attempt_id"])
        recorded["effective_config"]["partition"] = "public_check"
        if request.param == "interrupted":
            recorded["technical_status"] = "interrupted"
        monkeypatch.setattr(final_test, "_manifests", lambda _: [recorded])
        opened_at = None
    else:
        with study_write.locked(study, study_write.RUN_ML, "opening-probe", has_attempt=True) as write:
            write.begin(final_test_opening={"decision_id": opening["decision_id"], "opened_at": opened_at})
    return study, opened_at, attempt


def test_the_person_can_adopt_a_different_threshold_after_opening(opened_study):
    study, opened_at, _ = opened_study
    current = command("journey", "--study", study, "--part", "pause", "--step", "current")
    assert "revisable_criterion" not in current
    named = command("journey", "--study", study, "--part", "pause", "--step", "success_criterion")
    assert named["revisable_criterion"] == "mae_reduction:0.1"
    arguments = (
        "journey", "answer", "--study", study, "--pause", "success_criterion", "--option", "adopt",
        "--value", "0.2", "--channel", "chat_relayed", "--words", "I want a twenty percent reduction.",
        "--read-sequence", str(sequence(study)), "--request-id", "criterion-revised",
    )
    command(*arguments)
    committed = sequence(study)
    command(*arguments)
    assert sequence(study) == committed
    latest = decisions.history(study, question_id="journey:success_criterion")[-1]
    assert latest["option_id"] == "mae_reduction:0.2"
    assert latest["words"]["texts"] == ["I want a twenty percent reduction."]
    seal = command("journey", "--study", study, "--part", "all", "--opening-history")["pills"]["final_test"]
    assert seal.get("opened_at") == opened_at
    if opened_at is not None:
        assert seal["changed_after"] == ["success_criterion"]


def test_late_criterion_marks_the_claim_and_labels_the_recorded_conclusion(opened_study, monkeypatch):
    study, _, attempt = opened_study
    original = {"conclusion": {"text": "The original conclusion."}}
    monkeypatch.setattr(claims, "claims", lambda *args: original)
    before = command("journey", "--study", study, "--part", "path")
    assert before["claims"] == original
    assert "criterion_revision" not in before

    _record(study, "success_criterion", "mae_reduction:0.2", "criterion-revised", attempt)
    after = command("journey", "--study", study, "--part", "path")
    revision = after["criterion_revision"]
    assert revision["note"] == "criterion revised after the final test was opened"
    assert revision["status"] == "exploratory"
    assert revision["criterion"].startswith("20% less error:")
    assert after["claims"]["conclusion"] == {**original["conclusion"], "status": "exploratory"}
