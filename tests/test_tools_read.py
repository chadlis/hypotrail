"""The chat read tool on the real CLI (T20 of Parity v1, spec v2 §4.4 a and B3, B6 of §4.5).

The registered `hypotrail_read_study` is started as Copilot starts it, through `clients/vscode/test/run-tool-e2e.ts`, at every state
`_chat_walk.walk` reaches on a synthetic Auto MPG Study. Each answer is at most 8,000 UTF-8 bytes, holds the CLI's pause whole, and offers
no key path as a place to look; the cards answer holds no `chart_data`. A lesson read without a station lists the stations only.
"""

import json

from _chat_walk import answer_text_paths, walk
from test_run_tool_end_to_end import ROOT, cli, ok, study_bytes, the_tool
from test_tabular_init import initialize, inputs  # noqa: F401  (the `inputs` fixture)

LIMIT = 8_000
PACK = ROOT / "tests" / "fixtures" / "lesson_packs" / "minimal"


def without(value, keys):
    """The value with each of `keys` removed at every depth, as the tool removes them."""
    if isinstance(value, dict):
        return {key: without(each, keys) for key, each in value.items() if key not in keys}
    if isinstance(value, list):
        return [without(each, keys) for each in value]
    return value


def chat_cards(cards):
    """The cards as the read tool gives them: each question without its other charts, citations and source (D-634)."""
    return {**cards, "steps": [
        {**step, "questions": [{key: value for key, value in question.items() if key not in ("other_charts", "cites", "source")}
                               for question in step["questions"]]}
        for step in cards["steps"]
    ]}


def test_each_reachable_state_reads_within_the_bound_with_its_pause_and_no_key_path(tmp_path, inputs):
    study = tmp_path / "auto-mpg"
    initialize(inputs, study)
    states = 0
    for expected in walk(study):
        before = study_bytes(study)
        pause = the_tool(tmp_path, {"study": str(study)}, tool="hypotrail_read_study")
        cards = the_tool(tmp_path, {"study": str(study), "part": "cards"}, tool="hypotrail_read_study")
        assert study_bytes(study) == before
        assert pause["calls"] == [["journey", f"--study={study}", "--part=pause", "--step=current", "--json"]]
        for answer in (pause, cards):
            assert len(answer["text"].encode("utf-8")) <= LIMIT
            assert answer_text_paths(answer["text"]) == []
        line, encoded = pause["text"].split("\n", 1)
        assert line == f"Write sequence {expected['write_sequence']}. {len(expected['todo'])} to handle."
        assert json.loads(encoded) == {key: expected[key] for key in ("write_sequence", "steps", "pause")}
        assert "key_paths" not in encoded
        assert "chart_data" not in cards["text"]
        code, cards_read = cli("journey", f"--study={study}", "--part=cards", "--step=current", "--json")
        assert code == 0
        assert json.loads(cards["text"].split("\n", 1)[1]) == {
            "write_sequence": cards_read["write_sequence"], "cards": chat_cards(without(cards_read["cards"], ("chart_data", "key_paths"))),
        }
        states += 1
    # Main serves step 1 and the finished journey; the wired journey (T19, T19b) adds the other states to this same walk, which ends at
    # the first terminal pause.
    assert states >= 2 and expected["pause"]["kind"] in ("complete", "blocked")


def test_a_lesson_read_without_a_station_lists_the_stations_only(tmp_path, monkeypatch):
    monkeypatch.setenv("HYPOTRAIL_LESSON_PACKS", str(PACK))
    pack = ok("lesson", "--track=temporal_regression", "--json")
    assert len(pack["stations"]) == 8
    listed = the_tool(tmp_path, {"track": "temporal_regression"}, tool="hypotrail_read_study")
    assert listed["calls"] == [["lesson", "--track=temporal_regression", "--json"]]
    line, encoded = listed["text"].split("\n", 1)
    assert line == "Available stations."
    assert json.loads(encoded) == {"stations": [{"id": row["id"], "title": row["title"]} for row in pack["stations"]]}
    station = pack["lessons"][0]["station"]
    one = the_tool(tmp_path, {"track": "temporal_regression", "station": station}, tool="hypotrail_read_study")
    lessons = json.loads(one["text"].split("\n", 1)[1])["lessons"]
    assert lessons and {row["station"] for row in lessons} == {station}
    assert len(one["text"].encode("utf-8")) <= LIMIT and answer_text_paths(one["text"]) == []


def test_the_scan_finds_a_key_path_offered_as_a_place_and_allows_a_cited_segments_source():
    offered = 'Line.\n{"pause": {"evidence": [{"label": "look at comparisons[].delta.value"}], "digest": "see partitions.train.n_rows"}}'
    assert answer_text_paths(offered) == ["comparisons[].delta.value", "partitions.train.n_rows"]
    ids = '{"choice_options": [{"id": "fit.linear"}], "then": {"commands": [{"command": "run", "arguments": ["--config=fit.linear"]}]}}'
    assert answer_text_paths("Line.\n" + ids) == []
    cited = '{"digest": [{"text": "318", "value": 318, "path": "partitions.train.n_rows", "record_id": "r"}], "note": "auto-mpg.data, e.g. here"}'
    assert answer_text_paths("Line.\n" + cited) == []
