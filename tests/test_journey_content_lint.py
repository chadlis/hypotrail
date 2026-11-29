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
_OPEN_CARD_OPTIONS = re.compile(r"\b(?:MAE|RMSE|EBM|ridge|Explainable Boosting)\b", re.IGNORECASE)
_DIRECTIVE = re.compile(
    r"\b(?:recommend|recommends|recommended|recommending)\b"
    r"|(?:^\s*|[.!?,:]\s+|\b(?:we|you)\s+(?:should|could|must)\s+)"
    r"(?:try|choose|keep|retain|select|adopt)\b", re.IGNORECASE,
)


def _strings(value, path=()):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for name, child in value.items():
            yield from _strings(child, (*path, name))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _strings(child, (*path, str(index)))


@pytest.mark.parametrize("kind", _CATALOGS)
def test_journey_content_conforms_to_its_schema_without_authored_digits(kind):
    schema = json.loads((_ROOT / "core" / "journey.schema.json").read_bytes())
    content = json.loads((_CONTENT / f"{kind}.json").read_bytes())
    Draft202012Validator(schema).validate(content)
    assert content["kind"] == kind
    violations = [
        ".".join(location)
        for location, text in _strings(content["data"])
        if not (location[:2] in (("yaml", "activities"), ("yaml", "drafts"))
                and location[-1] in {"fmt", "path"})
        if _DIGIT.search(_SLOT.sub("", text))
    ]
    assert violations == []


def test_conclusions_do_not_direct_a_choice():
    cards = json.loads((_CONTENT / "step_cards.json").read_bytes())["data"]
    readings = (
        (question_id, mode, reading["conclude"]["en"])
        for question_id, question in cards["questions"].items()
        for mode, reading in question["reading"].items()
    )
    assert [
        (question_id, mode) for question_id, mode, conclusion in readings
        if _OPEN_CARD_OPTIONS.search(conclusion) or _DIRECTIVE.search(conclusion)
    ] == []


@pytest.mark.parametrize("wording", [
    "We recommend the current configuration.",
    "On this evidence, retain the current configuration.",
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
