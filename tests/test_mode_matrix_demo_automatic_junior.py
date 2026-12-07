"""The live chat demo's journey under the decision authority `automatic` and the guidance depth `junior`, walked past the final test with
scripted models (`_live_demo_journey`)."""

import pytest
from _live_demo_journey import check_advances, walk
from test_live_chat_demo import priced, spec  # noqa: F401 (the fixtures)


def test_the_demo_walks_the_automatic_junior_journey_past_the_final_test_to_its_conclusion(tmp_path, monkeypatch, priced, spec):  # noqa: F811
    walk(tmp_path, monkeypatch, priced, spec, "automatic", "junior")


def test_a_later_automatic_advance_must_follow_one_that_stopped_before_the_end_for_a_given_reason():
    stopped = '{"ok": true, "stopped": {"reason": "attempt_not_finished"}}'
    ended = '{"ok": true, "stopped": {"reason": "end"}}'
    timed_out = "The CLI gave no usable answer (timeout): the write may have happened. Read the Study again."
    advances = [{"tool": "hypotrail_advance", "result": result} for result in (timed_out, stopped, ended)]
    with pytest.warns(UserWarning, match=r"took 3 advances; the earlier ones stopped for \['no_answer:timeout', 'attempt_not_finished'\]"):
        check_advances(advances)
    with pytest.raises(AssertionError):
        check_advances([{"tool": "hypotrail_advance", "result": ended}, {"tool": "hypotrail_advance", "result": ended}])
