"""Enforce Parity v1's citation and teaching rules for the Track's journey copy."""

import json
from pathlib import Path
import re

import pytest
from jsonschema import Draft202012Validator, ValidationError


_ROOT = Path(__file__).resolve().parents[1] / "src" / "hypotrail"
_CONTENT = _ROOT / "ml" / "tabular" / "journey"
_CATALOGS = ("glossary", "learn", "lesson", "step_cards", "steps", "texts")
_SLOT = re.compile(
    r"\{\{(?:(?:fact|slot|r):[^{}]+|[a-zA-Z_]\w*)\}\}"
    r"|(?<!\{)\{[a-zA-Z_]\w*(?:![ars])?(?::[^{}]+)?\}(?!\})"
)
_DIGIT = re.compile(r"[0-9]")
_LEGACY_FIXED_COPY = {
    ("python", "legacy_zero_copy", "discover_prefix"):
        "Step 0, discover the data. The development set is the rows the study may explore and use to choose",
    ("python", "legacy_zero_copy", "uncertain"): "uncertain (its confidence interval includes 0)",
    # The replay's translated fold title (docs/parity/translated.md), ported from the approved twin capture.
    ("python", "data_card_text", "fold_title"): "The data card as returned by the engine (the agent summarized it in at most 150 words)",
}
_OPEN_CARD_OPTIONS = re.compile(r"\b(?:MAE|RMSE|EBM|ridge|Explainable Boosting)\b", re.IGNORECASE)
_MODEL_CHOICE_OPTIONS = re.compile(
    r"\b(?:linear model|mean baseline|predict(?:ing)? the mean|"
    r"(?:first|second|third) variant|the variant(?=\s*·)|"
    r"(?:weaker|stronger) regularisation|nested cross-validation|tree boosting)\b",
    re.IGNORECASE,
)
_CONCLUSION_CHOICE_OPTIONS = re.compile(
    r"\b(?:adopt the chosen model|keep the reference \(predict the mean\)|do not conclude \(inconclusive\))",
    re.IGNORECASE,
)
# D-396. Legacy step_cards.yaml at 4ef4925af0568dbf57ec02ed872a1af2b1f00b14,
# lines 828, 838 and 848, respectively.
_MODEL_CHOICE_CONCLUSIONS = {
    ("choice.best", "beyond"): (
        "The gap between the lowest and the linear model is larger than the noise from fold to fold; "
        "their paired interval excludes zero."
    ),
    ("choice.best", "within"): (
        "The gap between the lowest and the linear model stays within the noise from fold to fold; "
        "their paired interval includes zero."
    ),
    ("choice.best", "alone"): "The linear model has the lowest mean error of the configurations compared.",
}
_DIRECTIVE = re.compile(
    r"\b(?:recommend|recommends|recommended|recommending)\b"
    r"|(?:^\s*|[.!?,:]\s+|\b(?:we|you)\s+(?:should|could|must)\s+|\bit is best to\s+)"
    r"(?:try|choose|keep|retain|select|adopt)\b", re.IGNORECASE,
)


def _text_and_numbers(value, path=()):
    if isinstance(value, str):
        yield path, value
    elif type(value) in (int, float):
        yield path, str(value)
    elif isinstance(value, dict):
        if (path[:1] == ("panel",) and path[-2:-1] == ("segments",)
                and value.keys() == {"parameter"} and isinstance(value["parameter"], str)
                and re.fullmatch(r"[A-Za-z_]\w*", value["parameter"])):
            return
        for name, child in value.items():
            if (path[:1] == ("panel",) and name == "parameters"
                    and set(value) in ({"parameters", "template"}, {"parameters", "variants"}, {"parameters", "segments"})
                    and isinstance(child, list)
                    and all(isinstance(item, str) and re.fullmatch(r"[A-Za-z_]\w*", item) for item in child)):
                continue
            yield from _text_and_numbers(child, (*path, name))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _text_and_numbers(child, (*path, str(index)))


def test_numeric_json_scalars_cannot_replace_catalog_prose():
    data = {"panel": {"stepcard": {"nowHeading": 832}}}
    assert _violations("texts", data) == ["panel.stepcard.nowHeading"]


def _violations(kind, data):
    return [
        ".".join(location)
        for location, text in _text_and_numbers(data)
        if not (location[:2] in (("yaml", "activities"), ("yaml", "drafts"))
                and location[-1] in {"fmt", "path"})
        if not (kind == "texts" and _LEGACY_FIXED_COPY.get(location) == text)
        if _DIGIT.search(_SLOT.sub("", text))
    ]


@pytest.mark.parametrize("kind", _CATALOGS)
def test_journey_content_conforms_to_its_schema_without_authored_digits(kind):
    schema = json.loads((_ROOT / "core" / "journey.schema.json").read_bytes())
    content = json.loads((_CONTENT / f"{kind}.json").read_bytes())
    Draft202012Validator(schema).validate(content)
    assert content["kind"] == kind
    assert _violations(kind, content["data"]) == []


def _invalid_conclusion(question_id, mode, text):
    if _DIRECTIVE.search(text) or _OPEN_CARD_OPTIONS.search(text):
        return True
    if question_id.startswith("conclusion."):
        return _CONCLUSION_CHOICE_OPTIONS.search(text) is not None
    return (
        question_id.startswith("choice.")
        and _MODEL_CHOICE_OPTIONS.search(text) is not None
        and _MODEL_CHOICE_CONCLUSIONS.get((question_id, mode)) != text
    )


def test_model_choice_exceptions_require_the_exact_text_and_branch():
    cards = json.loads((_CONTENT / "step_cards.json").read_bytes())["data"]
    readings = cards["questions"]["choice.best"]["reading"]
    assert set(readings) == {"beyond", "within", "alone"}
    for mode, reading in readings.items():
        text = reading["conclude"]["en"]
        assert text == _MODEL_CHOICE_CONCLUSIONS["choice.best", mode]
        assert not _invalid_conclusion("choice.best", mode, text)
        assert _invalid_conclusion("choice.best", mode, text + " ")
        assert _invalid_conclusion("choice.best", "other", text)
        assert _invalid_conclusion("choice.simplest", mode, text)
        assert _invalid_conclusion("choice.best", mode, text + " Choose the model.")
    for wording in ("The first variant has the lowest error.", "The reference (predict the mean) has the lowest error."):
        assert _invalid_conclusion("choice.best", "alone", wording)


def _conclusion_violations(cards):
    readings = [
        (question_id, mode, reading["conclude"]["en"])
        for question_id, question in cards["questions"].items()
        for mode, reading in question["reading"].items()
    ]
    readings.extend(("conclusion.business", mode, copy["en"]) for mode, copy in cards["business"].items())
    return [
        (question_id, mode) for question_id, mode, conclusion in readings
        if _invalid_conclusion(question_id, mode, conclusion)
    ]


def test_conclusions_do_not_direct_a_choice():
    cards = json.loads((_CONTENT / "step_cards.json").read_bytes())["data"]
    assert _conclusion_violations(cards) == []


@pytest.mark.parametrize(("question", "wording"), [
    ("choice.best", "The variant · weaker regularisation has the lowest mean error."),
    ("choice.best", "The variant · stronger regularisation has the lowest mean error."),
    ("choice.best", 'The variant · without the group "weight" has the lowest mean error.'),
    ("conclusion.beat", "Do not conclude (inconclusive)."),
])
def test_conclusions_cannot_name_open_choice_options(question, wording):
    assert _invalid_conclusion(question, "default", wording)


def test_business_suffixes_are_checked_as_part_of_the_conclusion():
    cards = {"questions": {}, "business": {"met": {"en": "We recommend the current configuration."}}}
    assert _conclusion_violations(cards) == [("conclusion.business", "met")]


@pytest.mark.parametrize("wording", [
    "We recommend the current configuration.",
    "On this evidence, retain the current configuration.",
    "It is best to choose the first variant.",
])
def test_conclusion_directives_cover_recommendations_after_a_lead_in(wording):
    assert _DIRECTIVE.search(wording)
    assert not _DIRECTIVE.search("The errors keep about the same size.")


def test_prediction_prose_requires_a_string():
    schema = json.loads((_ROOT / "core" / "journey.schema.json").read_bytes())
    content = json.loads((_CONTENT / "learn.json").read_bytes())
    content["data"]["predictions"][0]["reveal"] = 832
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(content)


def test_legacy_zeros_are_allowed_only_at_the_approved_paths_and_exact_wording():
    prefix = "Step 0, discover the data. The development set is the rows the study may explore and use to choose"
    status = "uncertain (its confidence interval includes 0)"
    location = ("python", "legacy_zero_copy")
    assert not _violations("texts", {"python": {"legacy_zero_copy": {
        "discover_prefix": prefix, "uncertain": status,
    }}})
    assert _violations("lesson", {"python": {"legacy_zero_copy": {
        "discover_prefix": prefix,
    }}})
    assert _violations("texts", {"python": {"legacy_zero_copy": {
        "discover_prefix": prefix + "0", "uncertain": status.replace("0", "1"),
        "other": status,
    }}}) == [
        ".".join((*location, field)) for field in ("discover_prefix", "uncertain", "other")
    ]


def test_legacy_data_card_count_keeps_the_original_english_grouping():
    from hypotrail.ml.tabular.journey import development_row_count

    catalog = json.loads((_CONTENT / "texts.json").read_bytes())["data"]["python"]["legacy_zero_copy"]
    count = development_row_count(1200)
    assert catalog["discover_with_count"].format(development_rows=count) == ": 1,200 rows."
    assert development_row_count(None) is None
    assert catalog["discover_without_count"] == "."


def test_named_parameter_identifiers_are_not_authored_panel_prose():
    data = {"panel": {"decisions": {"evidenceChip": {
        "parameters": ["title", "rid8"],
        "template": "{title} · {rid8}",
    }}}}
    assert _violations("texts", data) == []
    data["panel"]["decisions"]["evidenceChip"]["template"] += " 8"
    assert _violations("texts", data) == ["panel.decisions.evidenceChip.template"]
