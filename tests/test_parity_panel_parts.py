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
    # The synthetic walk's assignment is not the pinned Case's recorded draw, whose bands of the target the strata
    # reading needs.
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
    if mine != theirs:
        # Only the listed questions take another variant on the synthetic rows; their twin readings are rendered below.
        assert SYNTHETIC_VARIANTS.get(question["id"]) == (mine, theirs), where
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
    """The twin's screens were captured with the learning layer off, so they mark no term: the set of terms rests on the
    companion's map of marked places (step_cards._MARKED), and this test checks each served entry against the content."""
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


def _keys(value, path=()):
    """Each key with its path, but the structure question's `duplicates.rows`, the twin's count of duplicate rows."""
    if isinstance(value, dict):
        for key, item in value.items():
            if (*path, key) != ("data.structure", "duplicates", "rows") or type(item) is not int:
                yield key
            yield from _keys(item, (*path, key))
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item, path)


def test_no_chart_data_holds_a_row_and_the_variants_follow_their_decision():
    for state in KEPT_STATES:
        read = _read(state)
        for card in read["cards"]["steps"]:
            for question in card["questions"]:
                keys = set(_keys(question["chart_data"], (question["id"],)))
                assert not keys & {"row_id", "rows", "items", "points", "cells"}, (state, question["id"])
        variants = read["ledger"]["variants"]
        assert variants["max"] == 3
        expected = [] if state < "13" else [("fit.variant", "tuned"), ("fit.variant:2", "family")]
        assert [(item["slot"], item["kind"]) for item in variants["items"]] == expected, state


# The variants the synthetic rows lead to where the reference rows led to another, by question: (served, twin). The
# synthetic rows have no missing cell and an even error, so the twin's `some` and `grows` readings are rendered below
# from planted aggregates instead.
SYNTHETIC_VARIANTS = {
    "quality.missing": ("none", "some"), "models.where": ("even", "grows"),
}


def test_the_synthetic_rows_take_only_the_listed_other_variants():
    read, twin = _read("18-done"), _twin_cards("18-done")
    old = {question["id"]: question for card in twin["steps"] for question in card["questions"]}
    for card in read["cards"]["steps"]:
        for question in card["questions"]:
            if question["id"] in GAPS or question["reading"] is None:
                continue
            pair = (_variant(question["id"], question["reading"]), _variant(question["id"], old[question["id"]]["reading"]))
            if pair[0] != pair[1]:
                assert SYNTHETIC_VARIANTS.get(question["id"]) == pair, question["id"]


class _Planted:
    """The few records two fillers read, planted as aggregates; nothing else of a Study."""

    def __init__(self, quality=None, diagnostics=None):
        from hypotrail.ml.tabular import journey

        self.copy = journey._panel_catalogs()
        self.unit, self.target, self.dev, self.sealed, self.looks = "mpg", "mpg", 318, 80, 8
        self.derived, self._cache, self.rows = {}, {}, {}
        self.workload_id = "workload-0123456789abcdef"
        self.spec = {"revision": "0" * 64}
        self._quality, self._diagnostics = quality, diagnostics

    def explored(self, step, analysis, column=None):
        return ("exploration-" + "0" * 64, self._quality) if analysis == "quality" else None

    def diagnostics(self):
        return self._diagnostics

    def models_assessments(self):
        return {"linear": {"id": "linear-assessment"}, "mean_baseline": {"id": "baseline-assessment"}}

    def revision(self, identifier):
        return None

    def dev_value(self):
        from hypotrail.core.cite import CitedValue
        return CitedValue(self.dev, "memberships.dev", self.workload_id, "int")

    def sealed_value(self):
        from hypotrail.core.cite import CitedValue
        return CitedValue(self.sealed, "memberships.public_check", self.workload_id, "int")

    comparison = {}


def _question_of(planted, qid):
    from hypotrail.ml.tabular import step_cards

    spec = next(spec for spec in step_cards.QUESTIONS if spec["id"] == qid)
    return step_cards._question(planted, spec, 1)


def test_the_twins_missing_cells_reading_and_verdict_render_from_a_quality_record(monkeypatch):
    from hypotrail.ml.tabular import step_cards

    quality = {"n_rows": 318, "missing": [
        {"column": "cylinders", "n_missing": 0, "share": 0.0}, {"column": "horsepower", "n_missing": 6, "share": 6 / 318},
    ]}
    verdicts = {"result_id": "exploration-" + "0" * 64, "columns": [{"column": "horsepower", "kept": True, "changed": False,
               "parameters": [], "text": None, "checks": [{"rule": "missing_indicator", "value": 6 / 318, "threshold": 0.05,
               "exceeds": False, "path": "missing.1.share", "words": "missing"}]}]}
    monkeypatch.setattr(step_cards, "quality_verdicts", lambda x: verdicts)
    served = _question_of(_Planted(quality=quality), "quality.missing")
    old = next(question for card in _twin_cards("18-done")["steps"] for question in card["questions"]
               if question["id"] == "quality.missing")
    assert {key: _masked(served["reading"][key]) for key in ("see", "conclude", "cannot")} == {
        key: _masked(old["reading"][key]) for key in ("see", "conclude", "cannot")
    }
    assert served["verdict"]["label"] == old["verdict"]["label"]
    assert {cite["name"] for cite in served["cites"]} == {cite["name"] for cite in old["cites"]}


def test_the_twins_growing_error_reading_renders_from_the_diagnostics():
    diagnostics = {"scatter": {"n_rows": 318}, "heteroscedasticity": {"abs_residual_prediction_correlation": 0.4, "flag": True}}
    served = _question_of(_Planted(diagnostics=diagnostics), "models.where")
    old = next(question for card in _twin_cards("18-done")["steps"] for question in card["questions"]
               if question["id"] == "models.where")
    assert {key: _masked(served["reading"][key]) for key in ("see", "conclude", "cannot")} == {
        key: _masked(old["reading"][key]) for key in ("see", "conclude", "cannot")
    }


from test_explore import exploration_study, explore_cli  # noqa: E402,F401 - the fixture of a small explored Study


def test_the_data_part_serves_the_sample_only_once_its_look_is_recorded(exploration_study):
    from _study_helpers import run_cli

    study, _ = exploration_study

    def data():
        code, raw, err = run_cli("journey", "--study", study, "--part", "data", "--json")
        assert code == 0 and err == "", raw
        return json.loads(raw)
    before = data()
    assert before["sample"] is None and before["target"] == {"column": "mpg", "unit": "mpg"}
    code, receipt, err = explore_cli(study, "data_card", sequence=2)
    assert code == 0, (receipt, err)
    after = data()
    assert after["sample"]["result_id"] == receipt["exploration"]["exploration_id"] and after["sample"]["n_rows"] == 8
    assert after["write_sequence"] == before["write_sequence"] + 2
    code, raw, _ = run_cli("journey", "--study", study, "--part", "data")
    assert code != 0 and "--json" in raw + _


def test_the_bias_by_period_reads_its_first_and_last_large_bands():
    from hypotrail.ml.tabular import step_cards

    def band(value, residual, small=False):
        return {"value": value, "n_rows": 5 if small else 60, "small_count": small,
                "models": {"linear": {"mean_residual": residual}}}
    diagnostics = {"residuals_by": [{"column": "model_year", "groups": [
        band("70", 9.0, small=True), band("71", -2.5), band("72", 0.3), band("73", 5.3), band("74", -8.0, small=True),
    ]}]}
    planted = _Planted(diagnostics=diagnostics)
    planted.comparison = {"choice": {"comparisons": []}}
    served = _question_of(planted, "variants.period")
    cites = {cite["name"]: cite for cite in served["cites"]}
    assert cites["first_bias"]["path"] == "diagnostics.residuals_by.0.groups.1.models.linear.mean_residual"
    assert cites["last_bias"]["path"] == "diagnostics.residuals_by.0.groups.3.models.linear.mean_residual"
    assert (cites["first_bias"]["value"], cites["last_bias"]["value"], cites["n_bands"]["value"]) == (-2.5, 5.3, 3)
    assert planted.derived["linear-assessment"]["derived"]["period_bands"] == 3
    assert step_cards._large(diagnostics["residuals_by"][0]["groups"][0]) == {"value": "70", "n_rows": 5, "small_count": True}


def test_the_residual_chart_data_carries_the_widest_columns_groups_and_only_the_count_of_a_small_one():
    """The chart of variants.shape draws from its own chart data until the Evidence is read: the column the reading names,
    its unit and each group's mean residual, a group under the small-cell bound keeping its count only."""
    def group(value, residual, small=False):
        return {"value": value, "n": 4 if small else 60, "mean_residual": residual, "mae": 2.0, "small_cell": small}
    diagnostics = {"unit": "mpg", "by_feature": [
        {"column": "weight", "binned": True, "groups": [group("a", -0.5), group("b", 0.4)]},
        {"column": "horsepower", "binned": True, "groups": [group("low", 9.0, small=True), group("mid", -2.4), group("high", 2.0)]},
    ]}
    served = _question_of(_Planted(diagnostics=diagnostics), "variants.shape")
    assert served["chart_data"] == {"column": "horsepower", "unit": "mpg", "result_id": "linear-assessment", "groups": [
        {"value": "low", "n": 4, "small_cell": True},
        {"value": "mid", "n": 60, "mean_residual": -2.4},
        {"value": "high", "n": 60, "mean_residual": 2.0},
    ]}


class _Selected(_Planted):
    """A Model choice planted as the aggregates of its development Comparisons: three Configurations on five folds."""

    measure, criterion = "mae", None

    def __init__(self, fold_rows=60):
        super().__init__()
        means = {"linear": 3.70, "ridge_nested_cv": 3.69, "ebm": 3.40}
        self._comparisons = {name: {"comparison_id": f"comparison-{name}", "tabular": {"models": {
            "candidate": {"configuration": name, "mae": mean, "rmse": mean + 1}, "control": {"mae": 7.2, "rmse": 9.0}}}}
            for name, mean in means.items()}
        folds = {"linear": [3.1, 3.8, 2.4, 2.9, 6.3], "ridge_nested_cv": [3.1, 3.7, 2.4, 2.9, 6.3], "ebm": [2.7, 3.0, 2.4, 3.1, 5.8]}
        self._selection = {
            "configurations": {name: [{"fold": k + 1, "n_rows": fold_rows, "mae": v, "rmse": v + 1} for k, v in enumerate(values)]
                               for name, values in folds.items()},
            "differences": {
                "ridge_nested_cv": {"against": "linear", "mean": -0.01, "sd": 0.07, "se": 0.03, "low": -0.04, "high": 0.02,
                                    "within_fold_noise": True},
                "ebm": {"against": "linear", "mean": -0.29, "sd": 0.39, "se": 0.17, "low": -0.47, "high": -0.12,
                        "within_fold_noise": False},
            },
            "one_se": {"pick": "linear", "best": "ebm", "bound": 4.01, "se_of_best": 0.61},
        }

    def selection(self):
        return self._selection

    def comparisons(self):
        return self._comparisons

    def variants(self):
        return ("ridge_nested_cv", "ebm")


def test_the_model_choice_charts_carry_the_selection_by_the_old_slots_until_the_evidence_is_read():
    """Both Model choice charts draw from their chart data until the Evidence is read (D-661): each Configuration under
    the old slot the panel names it by, the point the one-standard-error rule compares, its fold errors and its paired
    difference with the linear model, and the rule's best, pick and bound."""
    expected = {"measure": "mae", "result_id": "comparison-linear", "configurations": [
        {"slot": "fit.linear", "mean": 3.70, "per_fold": [3.1, 3.8, 2.4, 2.9, 6.3], "difference": None},
        {"slot": "fit.variant", "mean": 3.69, "per_fold": [3.1, 3.7, 2.4, 2.9, 6.3],
         "difference": {"against": "fit.linear", "mean": -0.01, "low": -0.04, "high": 0.02}},
        {"slot": "fit.variant:2", "mean": 3.40, "per_fold": [2.7, 3.0, 2.4, 3.1, 5.8],
         "difference": {"against": "fit.linear", "mean": -0.29, "low": -0.47, "high": -0.12}},
    ], "one_se": {"best": "fit.variant:2", "pick": "fit.linear", "bound": 4.01}}
    for qid in ("choice.best", "choice.simplest"):
        assert _question_of(_Selected(), qid)["chart_data"] == expected, qid
    # A fold under the small-cell bound keeps no error of its own: no fold of any Configuration is drawn.
    small = _question_of(_Selected(fold_rows=29), "choice.best")["chart_data"]
    assert [row["per_fold"] for row in small["configurations"]] == [[], [], []]


class _Concluded(_Selected):
    """The opened final test planted as its Comparison's aggregates, the criterion a 10 % reduction of the mean error."""

    def __init__(self, sealed=80):
        super().__init__()
        self.sealed = sealed
        self.criterion = {"metric": "mae_reduction", "min_share": 0.1}
        self._final = {"comparison_id": "comparison-final", "tabular": {
            "models": {"candidate": {"configuration": "ebm", "mae": 2.88}, "control": {"configuration": "mean_baseline", "mae": 6.64}},
            "relative_reductions": {"mae": {"point": 0.566, "low": 0.436, "high": 0.703}}}}

    def final(self):
        return self._final, "ebm"


def test_the_conclusion_charts_name_the_chosen_model_by_its_old_slot_and_carry_the_criterion():
    """The final charts draw the registered aggregates of the final Comparison: the chosen Configuration by the old slot the
    panel names it by, and the criterion's reduction, its minimum and its interval when the sealed rows are not a small cell."""
    beat = _question_of(_Concluded(), "conclusion.beat")["chart_data"]
    assert beat["slot"] == "fit.variant:2" and beat["final"] == {"model": 2.88, "reference": 6.64, "result_id": "comparison-final"}
    criterion = _question_of(_Concluded(), "conclusion.criterion")["chart_data"]
    assert criterion == {"result_id": "comparison-final", "gain": 0.566, "minimum": 0.1, "status": "met", "low": 0.436, "high": 0.703}
    small = _question_of(_Concluded(sealed=29), "conclusion.criterion")["chart_data"]
    assert small == {"result_id": "comparison-final", "gain": 0.566, "minimum": 0.1, "status": "met"}


def test_the_evidence_keeps_only_the_count_of_a_small_non_linearity_bin():
    from hypotrail.ml.tabular import step_cards

    checks = {"model": "linear", "nonlinearity": [{"feature": "weight", "bins": [
        {"bin": 1, "n": 2, "low": 1500.0, "high": 1501.0, "gap": 4.0, "se": 1.0},
        {"bin": 2, "n": 40, "low": 1502.0, "high": 1550.0, "gap": 0.5, "se": 0.2},
    ]}]}
    kept = step_cards._checks_without_small_bins(checks)
    assert kept["nonlinearity"][0]["bins"] == [{"bin": 1, "n": 2}, checks["nonlinearity"][0]["bins"][1]]
    assert checks["nonlinearity"][0]["bins"][0]["gap"] == 4.0  # the diagnostics themselves are untouched


@pytest.mark.parametrize("damage", ("failed", "other_command"))
def test_the_data_part_ignores_a_write_that_did_not_complete_an_exploration(exploration_study, damage):
    from _study_helpers import run_cli

    study, _ = exploration_study
    code, receipt, err = explore_cli(study, "data_card", sequence=2)
    assert code == 0, (receipt, err)
    # Rewrite the end entry of that write as a failed explore, or as another command's: neither records the look.
    end = sorted((study / "write_journal").iterdir())[-1]
    entry = json.loads(end.read_bytes())
    entry.update({"outcome": "failed"} if damage == "failed" else {"command": "report"})
    end.write_text(json.dumps(entry, separators=(",", ":")), encoding="utf-8")
    code, raw, err = run_cli("journey", "--study", study, "--part", "data", "--json")
    assert code == 0 and err == "", raw
    assert json.loads(raw)["sample"] is None


def test_a_refused_exploration_serves_no_sample(exploration_study):
    from _study_helpers import run_cli

    study, _ = exploration_study
    code, receipt, _ = explore_cli(study, "data_card", sequence=0)
    assert code != 0, receipt
    code, raw, err = run_cli("journey", "--study", study, "--part", "data", "--json")
    assert code == 0 and json.loads(raw)["sample"] is None


def test_a_small_target_group_keeps_its_count_only_in_reading_chart_and_evidence():
    from hypotrail.ml.tabular import step_cards

    def group(value, mean, small=False):
        return {"value": value, "n_rows": 4 if small else 60, "mean": mean, "sd": 1.0, "small_count": small,
                "interval": {"low": mean - 1, "high": mean + 1}}
    values = {"column": "weight", "groups": [group("a", 40.0, small=True), group("b", 33.2), group("c", 20.0),
                                             group("d", 14.3), group("e", 9.0, small=True)],
              "null_band": {"chart": {"observed": 5.0, "outside": True}}}

    class Features(_Planted):
        def explored_all(self, step, analysis):
            return [("exploration-" + "1" * 64, values)] if analysis == "mean_by" else []

        def revision(self, identifier):
            return None
    served = _question_of(Features(), "explore.features")
    cites = {cite["name"]: cite for cite in served["cites"]}
    assert (cites["first_mean"]["path"], cites["last_mean"]["path"]) == ("values.groups.1.mean", "values.groups.3.mean")
    assert [("mean" in item) for item in served["chart_data"]["groups"]] == [False, True, True, True, False]
    kept = step_cards._without_small_groups({"values": values})
    assert kept["values"]["groups"][0] == {"value": "a", "n_rows": 4, "small_count": True}
    assert kept["values"]["groups"][1] == values["groups"][1] and values["groups"][0]["mean"] == 40.0


def test_a_small_special_value_a_small_folded_group_and_a_small_null_band_keep_counts_and_flags_only():
    from hypotrail.ml.tabular import step_cards
    from hypotrail.ml.tabular.target_exploration import MIN_GROUP_ROWS

    # Auto MPG's horsepower "?" marks 6 development rows, under the bound of 30: its mean target is not served.
    assert MIN_GROUP_ROWS == 30
    special = {"analysis": "special_values", "values": {"special_values": [
        {"column": "horsepower", "value": "?", "n_rows": 6, "share": 6 / 318, "mean_target": 26.4},
        {"column": "weight", "value": "0", "n_rows": 40, "share": 40 / 318, "mean_target": 20.0},
    ], "co_occurrence": [{"n_a": 6, "n_b": 40, "n_both": 0}]}}
    served = step_cards._without_small_statistics(special)["values"]["special_values"]
    assert "mean_target" not in served[0] and served[0]["n_rows"] == 6 and served[1]["mean_target"] == 20.0
    assert special["values"]["special_values"][0]["mean_target"] == 26.4  # the record itself is untouched

    def group(value, n_rows, mean):
        return {"value": value, "n_rows": n_rows, "mean": mean, "small_count": n_rows < MIN_GROUP_ROWS}
    chart = {"statistic": "spread", "observed": 9.0, "null_min": 1.0, "null_max": 2.0, "outside": True}
    small = {"analysis": "mean_by", "values": {
        "column": "car_name", "groups": [group("a", 60, 30.0), group("(other values)", 5, 12.0)],
        "other": {"n_values": 40, "n_rows": 5, "mean": 12.0}, "null_band": {"chart": chart, "shuffles": 19},
    }}
    values = step_cards._without_small_statistics(step_cards._without_small_groups(small))["values"]
    assert values["other"] == {"n_values": 40, "n_rows": 5}
    assert values["null_band"]["chart"] == {"statistic": "spread", "outside": True}
    assert values["groups"][1] == {"value": "(other values)", "n_rows": 5, "small_count": True}
    large = {"analysis": "mean_by", "values": {**small["values"], "groups": [group("a", 60, 30.0), group("b", 50, 20.0)]}}
    assert step_cards._without_small_statistics(large)["values"]["null_band"]["chart"] == chart

    class Features(_Planted):
        def explored_all(self, step, analysis):
            return [("exploration-" + "2" * 64, {**small["values"], "groups": [
                group("a", 60, 30.0), group("b", 4, 25.0), group("c", 3, 10.0),
            ]})] if analysis == "mean_by" else []
    served = _question_of(Features(), "explore.features")
    assert served["status"] == "pending" and served["reading"] is None
    assert served["chart_data"] is None or "observed" not in json.dumps(served["chart_data"])


def test_the_evidence_part_serves_no_small_statistic_of_its_recorded_explorations(monkeypatch):
    """Through `evidence()`, as the panel reads it: the planted records of a 6-row special value, a 5-row folded group
    and a null band with one large group among three keep their counts and flags only."""
    from hypotrail.ml.tabular import step_cards

    special_id, mean_by_id = "exploration-" + "3" * 64, "exploration-" + "4" * 64
    records = {
        special_id: {"analysis": "special_values", "column": None, "partition": "dev", "values": {"special_values": [
            {"column": "horsepower", "value": "?", "n_rows": 6, "share": 6 / 318, "mean_target": 26.4},
        ], "co_occurrence": []}},
        mean_by_id: {"analysis": "mean_by", "column": "car_name", "partition": "dev", "values": {
            "column": "car_name", "groups": [
                {"value": "a", "n_rows": 60, "mean": 30.0, "sd": 1.0, "small_count": False},
                {"value": "b", "n_rows": 4, "mean": 25.0, "sd": 1.0, "small_count": True},
                {"value": "(other values)", "n_rows": 5, "mean": 12.0, "sd": 1.0, "small_count": True},
            ],
            "other": {"n_values": 40, "n_rows": 5, "mean": 12.0},
            "null_band": {"chart": {"statistic": "spread", "observed": 18.0, "null_min": 1.0, "null_max": 2.0,
                                    "outside": True}, "shuffles": 19},
        }},
    }

    class Planted(_Planted):
        def __init__(self):
            super().__init__()
            self.rows = {"train_eda": {"results": list(records)}}
            self.declaration = {"memberships": {"dev": 318, "public_check": 80, "folds": 5}}
            self.spec = {"revision": "0" * 64, "artifacts": []}

        def exploration(self, identifier):
            return records.get(identifier)

        def models_assessments(self):
            return None

        def comparisons(self):
            return {}

        def final(self):
            return None
    monkeypatch.setattr(step_cards, "build", lambda x, select=None, data_card=None: None)
    by_id = step_cards.evidence(Planted())["values"]["byId"]
    special = by_id[special_id]["values"]["special_values"][0]
    assert "mean_target" not in special and special["n_rows"] == 6
    values = by_id[mean_by_id]["values"]
    assert values["other"] == {"n_values": 40, "n_rows": 5}
    assert values["null_band"]["chart"] == {"statistic": "spread", "outside": True}
    assert [sorted(group) for group in values["groups"][1:]] == [["n_rows", "small_count", "value"]] * 2
    served = json.dumps(by_id)
    for statistic in ("26.4", "25.0", "12.0", "18.0"):
        assert statistic not in served, statistic
    assert records[mean_by_id]["values"]["other"]["mean"] == 12.0  # the records themselves are untouched


def test_the_quality_verdicts_put_the_changed_columns_first_then_the_kept_ones(monkeypatch):
    """The order of the old digest's verdicts, which the verdicts table keeps: changed, then kept, then the others, each
    group in the quality check's order."""
    from hypotrail.ml.tabular import journey, step_cards

    def missing(column):
        return {"column": column, "n_missing": 0, "share": 0.0}
    quality = {"n_rows": 318, "missing": [missing(name) for name in ("cylinders", "horsepower", "acceleration", "origin")],
               "ranges": [], "cardinality": [], "preparation_rules": {"missing_min_share": 0.05, "skew_log_min": 1.0}}

    class Quality(_Planted):
        declaration = {"uncertain_columns": ["acceleration"]}

        def explored_all(self, step, analysis):
            return []

        def exploration(self, identifier):
            return {"values": quality}

        def cached(self, key, compute):
            return compute()
    monkeypatch.setattr(step_cards, "_availability", lambda x: (["cylinders", "horsepower", "origin"], [], []))
    monkeypatch.setattr(journey, "preprocessing_draft", lambda *args, **kwargs: {
        "reasons": [{"column": "origin", "parameter": "rare_category_min_rows", "text": "Origin."}]})
    columns = step_cards.quality_verdicts(Quality(quality=quality))["columns"]
    assert [(column["column"], column["changed"], column["kept"]) for column in columns] == [
        ("origin", True, True), ("cylinders", False, True), ("horsepower", False, True), ("acceleration", False, False),
    ]


def test_the_exploration_charts_data_carry_what_the_old_charts_draw():
    """The target summary's axis, the trend's intervals, overall mean, bins and target, and the kinds of the correlation's
    columns, as the registered records give them; a small group keeps its count only."""
    def group(value, mean, small=False):
        return {"value": value, "n_rows": 4 if small else 60, "mean": mean, "sd": 1.0, "small_count": small,
                "interval": {"low": mean - 1, "high": mean + 1, "level": 0.95, "method": "t"}}
    summary = {"min": 9.0, "max": 46.6, "median": 23.0, "q25": 17.1, "q75": 29.0, "mean": 23.5, "sd": 7.8, "n": 318,
               "n_rows": 318, "target": "mpg", "unit": "mpg"}
    trend = {"column": "weight", "groups": [group("a", 40.0, small=True), group("b", 33.2), group("c", 20.0)],
             "null_band": {"chart": {"observed": 5.0, "outside": True}}, "overall_mean": 23.5, "binned": True,
             "target": "mpg", "unit": "mpg"}
    columns = [{"name": "weight", "kind": "numeric"}, {"name": "origin", "kind": "categorical"}]
    correlation = {"level": 0.8, "order": ["origin", "weight"], "columns": columns, "flagged": [],
                   "pairs": [{"a": "weight", "b": "origin", "measure": "eta", "value": 0.6, "flag": False}]}

    class Explored(_Planted):
        def explored(self, step, analysis, column=None):
            found = {"target_summary": summary, "correlation": correlation}.get(analysis)
            return ("exploration-" + "3" * 64, found) if found else None

        def explored_all(self, step, analysis):
            return [("exploration-" + "4" * 64, trend)] if analysis == "mean_by" else []

    target = _question_of(Explored(), "explore.target")["chart_data"]
    assert (target.get("target"), target.get("n_rows"), target["unit"]) == ("mpg", 318, "mpg")
    features = _question_of(Explored(), "explore.features")["chart_data"]
    assert [features.get(key) for key in ("overall_mean", "binned", "target", "unit")] == [23.5, True, "mpg", "mpg"]
    assert features["groups"][0] == {"value": "a", "n_rows": 4}
    assert features["groups"][1].get("interval") == {"low": 32.2, "high": 34.2, "level": 0.95, "method": "t"}
    assert _question_of(Explored(), "explore.redundant")["chart_data"].get("columns") == columns
