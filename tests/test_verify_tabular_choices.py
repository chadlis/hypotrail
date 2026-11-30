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
    assert set(expected) == {"features", "measure", "criterion-default", "criterion-20-percent", "preparation", "variants"}
    assert all(set(pause) == {"step", "kind", "question", "restatement", "options"} for pause in expected.values())
    assert "20%" in expected["criterion-20-percent"]["question"]


@pytest.mark.parametrize("fault", (None, "question", "description", "label", "order", "recommended", "citation", "value", "sequence"))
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
    response["pause"]["options"][0]["description"] = expected["question"].split("\n\n", 1)[0]
    if fault == "question":
        response["pause"]["question"] += " "
    elif fault == "description":
        response["pause"]["options"][0]["description"] += " "
    elif fault == "label":
        response["pause"]["options"][0]["label"] += " "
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


@pytest.mark.parametrize("changed_status", (False, True))
def test_replay_runs_only_development_writers_and_keeps_preview_state(monkeypatch, changed_status):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    program = runpy.run_path(str(SCRIPT))
    expected = program["load_expected"](REFERENCE)
    sequence = 2
    status_reads = 0
    read_keys = {
        ("feature_availability", None): ("features", "keep:[]", []),
        ("error_metric", None): ("measure", "mae", []),
        ("success_criterion", "0.1"): ("criterion-default", "mae_reduction:0.1", []),
        ("success_criterion", "0.2"): ("criterion-20-percent", "mae_reduction:0.2", []),
        ("preprocessing", None): ("preparation", "draft", ["synthetic-quality", "synthetic-distribution"]),
        ("model_variant", None): ("variants", 'variants:["ridge_nested_cv","ebm"]',
                                  ["synthetic-assessment-mean_baseline", "synthetic-assessment-linear"]),
    }

    def command(*args):
        nonlocal sequence, status_reads
        assert "public_check" not in args and "held_out" not in args

        def option(name):
            return args[args.index(name) + 1] if name in args else None

        if args[0] == "status":
            status_reads += 1
            return {"study": {"revision": "synthetic-revision"},
                    "write_sequence": sequence + (2 if changed_status and status_reads == 2 else 0),
                    "exposures": {"recorded_in_this_study": 0}, "decisions": []}
        if args[0] == "journey":
            name, value, citations = read_keys.pop((option("--step"), option("--value")))
            options = copy.deepcopy(expected[name]["options"])
            options[0]["description"] = expected[name]["question"].split("\n\n", 1)[0]
            return {"write_sequence": sequence, "pause": {
                "id": expected[name]["step"], "kind": expected[name]["kind"], "question": expected[name]["question"],
                "options": options, "value": {"id": value}, "cited_ids": ["synthetic-revision", *citations],
            }}
        assert option("--read-sequence") == str(sequence)
        sequence += 2
        if args[0] == "run":
            name = option("--config")
            assert option("--partition") == "dev"
            return {"ok": True, "replayed": False, "observation_set_id": name, "attempt": {
                "effective_config": {"partition": "dev", "configuration": {"id": name}},
                "item_counts": {"produced": 9, "failed": 0, "missing": 0},
            }}
        if args[0] == "assess":
            name = option("--observations")
            return {"ok": True, "assessment": {
                "assessment_id": f"synthetic-assessment-{name}", "observation_set_id": name, "counts": {"scored": 9},
                "metrics": [{"id": metric, "unit": "mpg", "status": "scored", "denominator": 9, "value": 1.0}
                            for metric in ("mae", "rmse", "mean_residual")],
            }}
        assert args[0] == "explore"
        purpose = option("--analysis")
        column = option("--column")
        assert (purpose, column) in {("quality", None), ("distribution", "horsepower")}
        return {"ok": True, "exploration": {
            "analysis": purpose, "column": column, "exploration_id": f"synthetic-{purpose}",
            "rows_read": 9, "reads_target": False,
        }}

    if changed_status:
        with pytest.raises(ValueError, match="Protected choice preview verification failed"):
            program["replay_previews"](command, "synthetic-study", rows=9, unit="mpg", expected=expected)
    else:
        assert program["replay_previews"](command, "synthetic-study", rows=9, unit="mpg",
                                           expected=expected) == "T17_PREVIEWS_PASS"
    assert not read_keys and sequence == 14


def test_stage_writes_the_public_projection_with_no_stdout(tmp_path, capsys):
    import json

    program = runpy.run_path(str(SCRIPT))
    output = tmp_path / "previews.json"
    assert program["main"]([str(REFERENCE), str(output)]) == 0
    expected = program["load_expected"](REFERENCE)
    assert json.loads(output.read_bytes()) == expected
    assert capsys.readouterr() == ("", "")
    assert program["main"]([str(REFERENCE), str(output)]) == 1
    assert json.loads(output.read_bytes()) == expected
    assert capsys.readouterr() == ("", "TABULAR_PREVIEW_PROJECTION_REFUSED\n")
