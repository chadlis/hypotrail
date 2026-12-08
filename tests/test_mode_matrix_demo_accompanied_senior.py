"""The live chat demo's journey under the decision authority `accompanied` and the guidance depth `senior`, walked past the final test with
scripted models (`_live_demo_journey`)."""

from _live_demo_journey import walk
from test_live_chat_demo import priced, spec  # noqa: F401 (the fixtures)


def test_the_demo_walks_the_accompanied_senior_journey_past_the_final_test_to_its_conclusion(tmp_path, monkeypatch, priced, spec):  # noqa: F811
    walk(tmp_path, monkeypatch, priced, spec, "accompanied", "senior")
