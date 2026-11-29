"""Check the bounded protected preview comparator without opening a development export."""

import copy
from pathlib import Path
import runpy

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity" / "verify_tabular_choices.py"
REFERENCE = ROOT / "tests" / "fixtures" / "parity" / "reference-en"


def test_approved_preview_projection_keeps_only_the_required_pause_fields():
    load = runpy.run_path(str(SCRIPT))["load_expected"]
    expected = load(REFERENCE)
    assert set(expected) == {"criterion-default", "criterion-20-percent", "preparation", "variants"}
    assert all(set(pause) == {"step", "kind", "question", "options"} for pause in expected.values())
    assert "20%" in expected["criterion-20-percent"]["question"]


@pytest.mark.parametrize("fault", (None, "question", "order", "recommended", "citation", "value", "sequence"))
def test_selected_preview_checks_exact_text_options_identity_and_kept_sequence(fault):
    program = runpy.run_path(str(SCRIPT))
    expected = program["load_expected"](REFERENCE)["preparation"]
    response = {
        "write_sequence": 10,
        "pause": {
            "id": "preprocessing", "kind": "decision", "question": expected["question"],
            "options": copy.deepcopy(expected["options"]), "value": {"id": "draft"},
            "cited_ids": ["synthetic-revision", "synthetic-quality", "synthetic-distribution"],
        },
    }
    if fault == "question":
        response["pause"]["question"] += " "
    elif fault == "order":
        response["pause"]["options"].reverse()
    elif fault == "recommended":
        response["pause"]["options"][0]["recommended"] = False
    elif fault == "citation":
        response["pause"]["cited_ids"].pop()
    elif fault == "value":
        response["pause"]["value"]["id"] = "default"
    elif fault == "sequence":
        response["write_sequence"] += 2
    arguments = {
        "value_id": "draft", "cited_ids": ["synthetic-revision", "synthetic-quality", "synthetic-distribution"],
        "sequence": 10,
    }
    if fault is None:
        program["check_preview"](response, expected, **arguments)
    else:
        with pytest.raises(ValueError, match="Protected choice preview verification failed"):
            program["check_preview"](response, expected, **arguments)
