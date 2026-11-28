import hashlib
import json
from importlib import resources
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from hypotrail.ml.tabular.memberships import validate_memberships


HEADER = b"row_id,partition,fold\n"
VALID = HEADER + b"mock-a,dev,1\nmock-b,dev,2\nmock-c,dev,1\nmock-d,public_check,\n"
AUTO_MPG = Path(__file__).resolve().parents[1] / "examples" / "auto_mpg"


def pin(raw=VALID, *, dev=3, public_check=1, folds=2):
    return {"sha256": hashlib.sha256(raw).hexdigest(), "dev": dev, "public_check": public_check, "folds": folds}


@pytest.fixture
def schema():
    raw = resources.files("hypotrail.ml.tabular").joinpath("workload.schema.json").read_text(encoding="utf-8")
    parsed = json.loads(raw)
    Draft202012Validator.check_schema(parsed)
    return Draft202012Validator(parsed)


@pytest.fixture
def declaration():
    return {
        "schema_version": "tabular-regression-workload/1",
        "track": "tabular_regression",
        "domain": "regression",
        "data_source": {"dataset_id": "synthetic", "sha256": "1" * 64, "row_id": "source_line"},
        "memberships": pin(),
        "target_column": "response",
        "target_unit": "points",
        "prediction_moment": "Before the response is measured.",
        "columns": {
            "response": {
                "type": "numeric", "role": "target",
                "availability": {"value": "not_available", "status": "scenario_assumption", "source": "Test scenario"},
            },
            "feature": {
                "type": "numeric", "role": "feature",
                "availability": {"value": "unknown", "status": "unknown", "source": "Test scenario"},
            },
        },
        "brief": {
            "source": {"text": "Synthetic brief", "fictitious": True},
            "problem": "Compare estimates.",
            "decision": "Pick an estimate.",
            "objective": "Improve the estimate.",
            "production": "An analyst reads it.",
            "data_provenance": {"real": "No real data.", "scenario": "Synthetic."},
            "users_and_cost_of_error": {"users": "An analyst", "cost": "A poor estimate."},
            "out_of_scope_and_risks": {"out_of_scope": "Causal claims.", "risks": "The context could change."},
            "links": {"prediction_moment": "Frame it.", "error_measure": "Choose an error.", "conclusion": "Compare estimates."},
            "current_method_error": {"value": 2.0, "unit": "points", "measure": "mae"},
            "target_error": {"value": 1.0, "unit": "points", "measure": "mae"},
        },
        "error_metrics": ["mae", "rmse"],
        "uncertain_columns": ["feature"],
        "variant_kinds": ["ridge_nested_cv", "ridge_stronger", "ridge_weaker", "drop_group:measurements", "ebm", "hgb"],
        "resampling": {"method": "paired_bootstrap", "seed": 20261017, "replicates": 2000, "level": 0.95},
        "final_test": {"opened_in_walk": True},
    }


def test_synthetic_declaration_and_its_separate_assignment_validate(schema, declaration):
    schema.validate(declaration)
    assert declaration["data_source"]["sha256"] != declaration["memberships"]["sha256"]
    assert validate_memberships(VALID, declaration["memberships"]) is None


@pytest.fixture
def auto_mpg():
    return json.loads((AUTO_MPG / "workload.json").read_text(encoding="utf-8"))


def test_auto_mpg_public_workload_validates_with_separate_source_and_assignment_pins(schema, auto_mpg):
    schema.validate(auto_mpg)
    lock = json.loads((AUTO_MPG / "uci-data-sources.lock.json").read_text(encoding="utf-8"))
    source, = lock["sources"]
    assert auto_mpg["data_source"] == {
        "dataset_id": source["dataset_id"], "sha256": source["sha256"], "row_id": "source_line",
    }
    assert auto_mpg["memberships"] == {
        "sha256": "ec223971ce4043073db7900e49666d76aa42b2769b5177ad55ab6c07afcf1db9",
        "dev": 318, "public_check": 80, "folds": 5,
    }
    assert auto_mpg["data_source"]["sha256"] != auto_mpg["memberships"]["sha256"]
    assert auto_mpg["final_test"] == {"opened_in_walk": True}


def test_auto_mpg_public_metadata_preserves_the_legacy_case_and_closed_choices(auto_mpg):
    assert auto_mpg["target_column"] == "mpg"
    assert auto_mpg["target_unit"] == "mpg"
    assert auto_mpg["prediction_moment"] == "When technical characteristics are fixed, before measuring fuel efficiency"
    columns = auto_mpg["columns"]
    assert {name: (field["type"], field["role"]) for name, field in columns.items()} == {
        "mpg": ("numeric", "target"),
        "cylinders": ("integer", "feature"),
        "displacement": ("numeric", "feature"),
        "horsepower": ("numeric", "feature"),
        "weight": ("numeric", "feature"),
        "acceleration": ("numeric", "feature"),
        "model_year": ("integer", "time"),
        "origin": ("category", "feature"),
        "car_name": ("string", "group_id"),
    }
    assert columns["mpg"]["availability"] == {
        "value": "not_available", "status": "scenario_assumption",
        "source": "Teaching scenario assumption; not established by the dataset documentation",
    }
    assert columns["acceleration"]["availability"] == {
        "value": "unknown", "status": "unknown", "source": "Availability at prediction time is not documented",
    }
    assert all(
        columns[name]["availability"] == {
            "value": "available_at_prediction", "status": "scenario_assumption",
            "source": "Teaching scenario assumption; the dataset documentation does not establish availability at prediction time",
        }
        for name in columns.keys() - {"mpg", "acceleration"}
    )
    brief = auto_mpg["brief"]
    assert brief["source"]["fictitious"] is True
    assert "{current_method_error}" in brief["problem"] and "{target_error}" in brief["objective"]
    assert brief["current_method_error"] == {"value": 4.5, "unit": "mpg", "measure": "mae"}
    assert brief["target_error"] == {"value": 3.5, "unit": "mpg", "measure": "mae"}
    assert auto_mpg["error_metrics"] == ["mae", "rmse"]
    assert auto_mpg["uncertain_columns"] == ["acceleration"]
    assert auto_mpg["variant_kinds"] == [
        "ridge_nested_cv", "ridge_stronger", "ridge_weaker",
        "drop_group:Engine", "drop_group:Body and performance", "drop_group:Model", "ebm", "hgb",
    ]
    assert auto_mpg["resampling"] == {
        "method": "paired_bootstrap", "seed": 20261017, "replicates": 2000, "level": 0.95,
    }


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("track",), "temporal_regression"),
        (("domain",), "classification"),
        (("memberships", "path"), "private-sentinel/assignments.csv"),
        (("memberships", "url"), "https://example.invalid/assignments.csv"),
        (("memberships", "rows"), ["example"]),
        (("memberships", "sha256"), "invalid"),
        (("memberships", "folds"), 1),
        (("memberships", "public_check"), 0),
        (("memberships", "train"), 1),
        (("columns", "feature", "availability", "status"), "unverified"),
        (("columns", "feature", "availability", "source"), ""),
        (("error_metrics",), ["accuracy"]),
        (("variant_kinds",), ["random_forest"]),
        (("resampling", "replicates"), 0),
        (("final_test", "opened_in_walk"), "true"),
    ],
)
def test_declared_fields_are_closed_to_invalid_values_and_assignment_locators(schema, declaration, path, value):
    target = declaration
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert not schema.is_valid(declaration)


def test_assignment_hash_is_checked_before_the_bytes_are_decoded():
    with pytest.raises(ValueError, match=r"^The assignment does not match its pinned SHA-256\.$"):
        validate_memberships(b"\xff", pin())


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"private-sentinel,partition,fold\n", "The assignment header is invalid."),
        (HEADER + b"\xff", "The assignment is not valid UTF-8 CSV."),
        (HEADER + b'"private-sentinel,dev,1\n', "The assignment is not valid UTF-8 CSV."),
        (HEADER + b"private-sentinel,dev\n", "An assignment row is malformed."),
        (HEADER + b",dev,1\n", "An assignment row is malformed."),
        (HEADER + b" private-sentinel,dev,1\n", "An assignment row is malformed."),
        (VALID + b"mock-a,dev,1\n", "An assignment row is listed more than once."),
        (VALID + b"mock-a,public_check,\n", "An assignment row is listed more than once."),
        (VALID.replace(b",public_check,", b",private-sentinel,"), "An assignment Partition role is invalid."),
        (VALID.replace(b",public_check,", b",train,"), "An assignment Partition role is invalid."),
        (VALID.replace(b"mock-a,dev,1", b"mock-a,dev,"), "A development fold is invalid."),
        (VALID.replace(b"mock-a,dev,1", b"mock-a,dev,private-sentinel"), "A development fold is invalid."),
        (VALID.replace(b"mock-a,dev,1", b"mock-a,dev,3"), "A development fold is invalid."),
        (VALID.replace(b"mock-a,dev,1", b"mock-a,dev,01"), "A development fold is invalid."),
        (VALID.replace(b"mock-d,public_check,", b"mock-d,public_check,1"), "A public_check row has a fold."),
        (VALID.replace(b"mock-b,dev,2", b"mock-b,dev,1"), "The assignment does not cover every development fold."),
    ],
)
def test_private_assignment_refusals_hide_identifiers_and_raw_fields(raw, reason):
    with pytest.raises(ValueError) as caught:
        validate_memberships(raw, pin(raw))
    assert str(caught.value) == reason
    for secret in ("mock-a", "mock-b", "mock-c", "mock-d", "private-sentinel"):
        assert secret not in str(caught.value)


@pytest.mark.parametrize("expected", [pin(dev=4), pin(public_check=2)])
def test_assignment_counts_must_match_the_public_pin(expected):
    with pytest.raises(ValueError, match=r"^The assignment does not match its pinned Partition counts\.$"):
        validate_memberships(VALID, expected)
