"""The binding text check of T19b on the panel parts (spec v2 §6.3 T19b, D-627): at each of the 18 kept states, the
step cards, the path's value words, the screen's glossary, the predictions and the brief of the `journey` read against
the approved English twin of T01 (`tests/fixtures/parity/reference-en/`).

The kept reads come from a synthetic Study (`tests/_parity_late_walk.py`), so figures are compared masked (§1.2 item 4).
Where the synthetic rows lead the old engine's rule to another reading variant than the reference's rows did, the
served reading must still be the twin's content for that variant, with the same question, frame, status and source:
the protected replay on the real Development export checks the reference's own variant. The questions listed in
`GAPS` cannot be filled from the records of this Track yet; each is pinned to what the read serves now, and listed as
Debt of #450.
"""

import json
import re
from pathlib import Path

import pytest

from _parity_late_walk import KEPT, KEPT_STATES

ROOT = Path(__file__).resolve().parent.parent
TWIN = ROOT / "tests" / "fixtures" / "parity" / "reference-en"
CONTENT = ROOT / "src" / "hypotrail" / "ml" / "tabular" / "journey"
NUMBER = re.compile(r"[-\u2212]?\d+(?:,\d{3})*(?:\.\d+)?%?")

# The questions whose old reading needs a value no record of this Track holds, and what the read serves instead.
GAPS = {
    # The old data card read the rows' repeated groups at step 1; no exploration records them.
    "data.structure": ("pending", None),
    # The Workload declares no timeline of milestones (the old case display file): the availability reading is served.
    "moment.when": ("answered", "no_timeline"),
    # The Workload records the draw's counts, not its bands of the target.
    "split.sealed": ("answered", "recorded"),
    # The largest absolute error on the final rows is not recorded (the final diagnostics read of T18).
    "conclusion.where": ("pending", None),
}
# The questions whose reading variant follows the Study's rows (the old rule applied to the synthetic rows).
DATA_DEPENDENT = {
    "quality.missing", "explore.features", "explore.redundant", "models.where", "variants.shape", "conclusion.criterion",
}
# The twin's screens (T01) and the kept state each shows, current then review (wave-4 contract note, section 5).
SCREENS = {
    "01-discover_data": ("01-discover_data", "02-prediction_time-pause"),
    "02-prediction_time": ("02-prediction_time-pause", "03-feature_availability-pause"),
    "03-feature_availability": ("03-feature_availability-pause", "04-split-pause"),
    "04-split": ("04-split-pause", "05-error_metric-pause"),
    "05-error_metric": ("05-error_metric-pause", "06-success_criterion-pause"),
    "06-success_criterion": ("06-success_criterion-pause", "07-structural_eda-run"),
    "07-structural_eda": ("07-structural_eda-run", "08-preprocessing-pause"),
    "08-preprocessing": ("08-preprocessing-pause", "09-train_eda-run"),
    "09-train_eda": ("10-train_eda-read", "12-model_variant-pause"),
    "11-model_variant": ("12-model_variant-pause", "13-model_choice-run"),
    "12-model_choice": ("14-model_choice-pause", "15-final_test-run"),
    "13-final_test": ("16-final_test-pause", "17-conclusion-pause"),
    "14-conclusion": ("17-conclusion-pause", "18-done"),
    "15-done": ("18-done", "18-done"),
}


def _text(value):
    if value is None or isinstance(value, str):
        return value
    return "".join(segment["text"] for segment in value)


def _masked(value):
    text = _text(value)
    return None if text is None else NUMBER.sub("#", text)


def _catalog(name):
    return json.loads((CONTENT / f"{name}.json").read_bytes())["data"]


def _read(state):
    return json.loads((KEPT / f"{state}.journey.out").read_text(encoding="utf-8"))


def _twin_cards(state):
    return json.loads((TWIN / f"{state}.json").read_bytes())["digest"]["texts"]["en"]["step_cards"]


def _variant_pattern(template):
    """A reading template of the content as a pattern of its masked rendering: each placeholder stands for any text."""
    parts = re.split(r"\{\w+\}", template)
    return re.compile(".*?".join(re.escape(NUMBER.sub("#", part)) for part in parts), re.DOTALL)


def _renders(qid, variant, key, text):
    """Whether a reading part is the content's template of that variant, filled; the criterion's conclusion may end with
    the business bar's sentence (step_cards.py:868-870)."""
    template = _catalog("step_cards")["questions"][qid]["reading"][variant][key]["en"]
    endings = [""] + [" " + item["en"] for item in _catalog("step_cards")["business"].values()] if key == "conclude" else [""]
    return any(_variant_pattern(template + end).fullmatch(_masked(text)) for end in endings)


def _variant(qid, reading):
    """The content variant a served or twin reading renders, or None."""
    variants = _catalog("step_cards")["questions"][qid]["reading"]
    found = [name for name in variants if all(_renders(qid, name, key, reading[key]) for key in ("see", "conclude", "cannot"))]
    return found[0] if found else None


@pytest.mark.parametrize("state", KEPT_STATES)
def test_every_card_text_equals_the_english_twin(state):
    read, twin = _read(state), _twin_cards(state)
    cards, twin_cards = read["cards"]["steps"], {card["step"]: card for card in twin["steps"]}
    assert [card["step"] for card in cards] == list(twin_cards)
    now = next((card["n"] for card in twin["steps"] if card["step"] == twin["current"]), None)
    assert read["cards"]["current"] == now
    for card in cards:
        old = twin_cards[card["step"]]
        where = (state, card["step"])
        assert card["state"] == old["state"], where
        for key in ("prepares", "limit", "next", "no_chart"):
            assert card[key] == old[key], (where, key)
        for key in ("caption", "more"):
            assert _masked(card["picture"][key]) == _masked(old["picture"][key]), (where, key)
        assert (card["picture"]["kind"], card["picture"]["illustrative"]) == (old["picture"]["kind"], old["picture"]["illustrative"])
        if old["decision"] is None:
            assert card["decision"] is None, where
        else:
            assert {key: card["decision"][key] for key in ("words", "basis", "who")} == {
                key: old["decision"][key] for key in ("words", "basis", "who")
            }, where
        assert [question["id"] for question in card["questions"]] == [question["id"] for question in old["questions"]], where
        for question, past in zip(card["questions"], old["questions"]):
            _check_question(state, question, past)


def _check_question(state, question, past):
    where = (state, question["id"])
    assert (question["n"], question["text"], question["chart"], question["source"], question["folds"]) == (
        past["n"], past["text"], past["chart"], past["source"], past["folds"],
    ), where
    assert question["frame"]["evidence"] == past["frame"]["evidence"], where
    assert _masked(question["frame"]["rows"]) == _masked(past["frame"]["rows"]), where
    if question["id"] in GAPS and past["reading"] is not None:
        status, variant = GAPS[question["id"]]
        assert question["status"] == status, where
        assert (question["reading"] and _variant(question["id"], question["reading"])) == variant, where
        assert variant != _variant(question["id"], past["reading"]), where
        return
    assert question["status"] == past["status"], where
    assert (question["reading"] is None) == (past["reading"] is None), where
    if past["reading"] is None:
        return
    mine, theirs = _variant(question["id"], question["reading"]), _variant(question["id"], past["reading"])
    assert mine is not None and theirs is not None, where
    if question["id"] in DATA_DEPENDENT and mine != theirs:
        return
    for key in ("see", "conclude", "cannot"):
        if question["id"] in DATA_DEPENDENT:
            # The same variant on other rows may name another column; its template is what the twin renders.
            assert _renders(question["id"], mine, key, question["reading"][key]), (where, key)
        else:
            assert _masked(question["reading"][key]) == _masked(past["reading"][key]), (where, key)
    assert (question["verdict"] or {}).get("label") == (past["verdict"] or {}).get("label"), where
    assert {cite["name"] for cite in question["cites"]} == {cite["name"] for cite in past["cites"]}, where


def _path_lines(elements):
    """The twin's path: each step's line, from its `path:<step>` row to the row's chevron."""
    lines, step, line = {}, None, None
    for element in elements:
        anchor = element["values"].get("data-anchor", "")
        if anchor.startswith("path:"):
            step, line = anchor.removeprefix("path:"), None
        elif step and element["classes"] == ["sc-chev"]:
            lines[step], step = line, None
        elif step and element["tag"] == "span" and not element["classes"] and element["text"]:
            line = element["text"]
    return lines


@pytest.mark.parametrize("screen", SCREENS)
def test_the_path_value_words_equal_the_twins_lines(screen):
    dom = json.loads((TWIN / f"{screen}.dom.json").read_bytes())
    for view, state in zip(("current", "review"), SCREENS[screen]):
        rows = {row["step"]: row for row in _read(state)["steps"]["list"]}
        for step, line in _path_lines(dom[view]).items():
            assert _masked(rows[step]["value_words"]) == _masked(line), (screen, view, step)


def test_value_words_cite_every_number():
    for state in KEPT_STATES:
        for row in _read(state)["steps"]["list"]:
            words = row["value_words"]
            if isinstance(words, str):
                assert not re.search(r"\d", words), (state, row["step"])
            elif words is not None:
                assert all("record_id" in segment for segment in words if re.search(r"\d", segment["text"])), (state, row["step"])


def _glossary_terms():
    text = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\*\*([^*]+)\*\*:", text, re.MULTILINE))


@pytest.mark.parametrize("state", KEPT_STATES)
def test_the_glossary_holds_the_screens_terms_with_their_filled_examples(state):
    read = _read(state)
    terms = _catalog("glossary")["terms"]
    defined = _glossary_terms()
    glossary = read["glossary"]
    assert glossary, state
    for term, entry in glossary.items():
        source = terms[term]
        assert (entry["term"], entry["definition"]) == (source["term"], source["definition"]), (state, term)
        if entry["hypotrail_term"] is not None:
            assert entry["hypotrail_term"] in defined, (state, term)
        example = entry["cited_example"]
        if example is not None:
            template = source["cited_example"].replace("<unit>", "mpg")
            parts = re.split(r"\{\{[^}]*\}\}", template)
            pattern = re.compile(".*?".join(re.escape(NUMBER.sub("#", part)) for part in parts))
            assert pattern.fullmatch(_masked(example)), (state, term)
            assert all("record_id" in segment for segment in example if re.search(r"\d", segment["text"])), (state, term)
    now = next((card["step"] for card in read["cards"]["steps"] if card["n"] == read["cards"]["current"]), None)
    concept = _catalog("steps")["steps"].get(now or "", {}).get("concept")
    assert concept is None or concept in glossary, state


@pytest.mark.parametrize("state", KEPT_STATES)
def test_the_predictions_are_those_of_the_twins_now(state):
    read = _read(state)
    now = next((card["step"] for card in read["cards"]["steps"] if card["n"] == read["cards"]["current"]), None)
    if now != "model_choice":
        assert read["predictions"] == [], state
        return
    if state != "14-model_choice-pause":
        # The comparisons are still running: the question is asked, its reveal waits for their values.
        assert [(item["id"], item["available"]) for item in read["predictions"]] == [("regression.model_choice.beats_mean", False)]
        return
    shown = "12-model_choice"
    dom = json.loads((TWIN / f"{shown}.dom.json").read_bytes())["current"]
    start = next(i for i, element in enumerate(dom) if element["text"] == "Optional · before you look")
    after = dom[start + 1:]
    question = next(element["text"] for element in after if "ht-question" in element["classes"])
    labels = [element["text"] for element in after if element["tag"] == "button" and "secondary" in element["classes"]][:3]
    prediction, = read["predictions"]
    assert prediction["question"] == question
    assert [choice["label"] for choice in prediction["choices"]] == labels
    assert prediction["available"] and all(
        "record_id" in segment for segment in prediction["reveal"] if re.search(r"\d", segment["text"])
    )


def test_the_brief_is_the_twins_block_zero_at_step_one():
    read = _read("01-discover_data")
    brief = read["brief"]
    dom = json.loads((TWIN / "01-discover_data.dom.json").read_bytes())["current"]
    shown = [element["text"] for element in dom if element["tag"] == "dd"]
    assert [_masked(brief[key]) for key in ("problem", "decision", "objective", "production")] == [_masked(text) for text in shown]
    assert _text(brief["source"]["text"]) in [element["text"] for element in dom]
    assert [_text(brief["links"][key]) for key in ("conclusion", "error_measure", "prediction_moment")] == [
        element["text"] for element in dom if element["tag"] == "p" and element["text"].startswith("The ") and "will" in element["text"]
    ]
    for state in KEPT_STATES[1:]:
        assert _read(state)["brief"] is None, state


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_no_chart_data_holds_a_row_and_the_variants_follow_their_decision():
    for state in KEPT_STATES:
        read = _read(state)
        for card in read["cards"]["steps"]:
            for question in card["questions"]:
                keys = set(_keys(question["chart_data"]))
                assert not keys & {"row_id", "rows", "items", "points", "cells"}, (state, question["id"])
        variants = read["ledger"]["variants"]
        assert variants["max"] == 3
        expected = [] if state < "13" else [("fit.variant", "tuned"), ("fit.variant:2", "family")]
        assert [(item["slot"], item["kind"]) for item in variants["items"]] == expected, state
