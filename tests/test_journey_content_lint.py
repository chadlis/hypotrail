"""Enforce Parity v1's citation and teaching rules for the Track's journey copy."""

import json
from pathlib import Path
import re

import pytest
from jsonschema import Draft202012Validator


_ROOT = Path(__file__).resolve().parents[1] / "src" / "hypotrail"
_CONTENT = _ROOT / "ml" / "tabular" / "journey"
_CATALOGS = tuple(sorted(_CONTENT.glob("*.json")))
_SLOT = re.compile(
    r"\{\{(?:(?:fact|slot|r):[^{}]+|[a-zA-Z_]\w*)\}\}"
    r"|(?<!\{)\{[a-zA-Z_]\w*(?:![ars])?(?::[^{}]+)?\}(?!\})"
)
_DIGIT = re.compile(r"[0-9]")
_OPEN_CARD_OPTIONS = re.compile(r"\b(?:MAE|RMSE|EBM|ridge|Explainable Boosting)\b", re.IGNORECASE)
_DIRECTIVE = re.compile(
    r"(?:^\s*|[.!?]\s+|\b(?:we|you)\s+(?:should|could|must)\s+)"
    r"(?:try|choose|keep|retain|select|recommend|adopt)\b", re.IGNORECASE,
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


@pytest.mark.parametrize("path", _CATALOGS, ids=lambda path: path.stem)
def test_journey_content_conforms_to_its_schema_without_authored_digits(path):
    schema = json.loads((_ROOT / "core" / "journey.schema.json").read_bytes())
    content = json.loads(path.read_bytes())
    Draft202012Validator(schema).validate(content)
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
