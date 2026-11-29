import json
from pathlib import Path

import pytest
from _study_helpers import EXAMPLES
from test_tabular_init import initialize, tabular_inputs

from hypotrail.core import artifacts, canonical


_REFERENCE = Path(__file__).parent / "fixtures" / "parity" / "reference-en"


def auto_mpg():
    return json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())


def test_closed_feature_choices_apply_only_to_declared_uncertain_features():
    from hypotrail.ml.tabular.journey import feature_availability

    workload = auto_mpg()
    available = ("cylinders", "displacement", "horsepower", "weight", "origin")
    assert feature_availability(workload) == (available, ("acceleration",))
    assert feature_availability(workload, kept_uncertain=("acceleration",)) == (
        (*available[:4], "acceleration", *available[4:]), ("acceleration",),
    )
    # Availability metadata alone cannot add a feature to the closed alternatives.
    workload["columns"]["undocumented"] = {
        "role": "feature", "type": "numeric",
        "availability": {"value": "uncertain", "status": "unknown", "source": "Synthetic declaration"},
    }
    with pytest.raises(ValueError, match="declared uncertain feature"):
        feature_availability(workload, kept_uncertain=("undocumented",))
    target = workload["target_column"]
    workload["uncertain_columns"].append(target)
    with pytest.raises(ValueError, match="declared uncertain feature"):
        feature_availability(workload, kept_uncertain=(target,))


def test_the_named_target_cannot_be_promoted_even_with_conflicting_role_metadata():
    from hypotrail.ml.tabular.journey import feature_availability

    workload = auto_mpg()
    target = workload["target_column"]
    workload["columns"][target]["role"] = "feature"
    workload["columns"][target]["availability"]["value"] = "uncertain"
    workload["uncertain_columns"].append(target)
    with pytest.raises(ValueError, match="declared uncertain feature"):
        feature_availability(workload, kept_uncertain=(target,))


def test_error_measure_defaults_and_closed_options_use_the_pinned_labels():
    from hypotrail.ml.tabular.journey import error_measure, error_measure_options

    workload = auto_mpg()
    assert error_measure_options(workload) == [
        {"id": "mae", "label": "Mean absolute error (MAE)", "recommended": True},
        {"id": "rmse", "label": "Root mean squared error (RMSE)", "recommended": False},
    ]
    assert error_measure(workload, "rmse") == "rmse"
    workload["error_metrics"] = ["rmse"]
    assert error_measure(workload) == "rmse"
    assert error_measure_options(workload) == [
        {"id": "rmse", "label": "Root mean squared error (RMSE)", "recommended": True},
    ]
    with pytest.raises(ValueError, match="declared error measure"):
        error_measure(workload, "mae")


def test_fixed_success_criterion_options_match_the_pinned_reference_without_evidence():
    from hypotrail.ml.tabular.journey import criterion_options

    workload = auto_mpg()
    path = _REFERENCE / "06-success_criterion-pause.change.json"
    expected = json.loads(path.read_bytes())["before_proposal"]["criterion_options"]["candidates"]
    candidates = criterion_options(workload)
    assert candidates == expected
    rmse = criterion_options(workload, "rmse")
    assert [item["value"] for item in rmse] == [
        {"metric": "rmse_reduction", "min_share": item["value"]["min_share"]} for item in expected
    ]
    assert [item["text"] for item in rmse] == [item["text"] for item in expected]


@pytest.mark.parametrize(
    "error,unit,expected_bar", [(4.75, "mpg", {"business_max_error": 4.75}), (0, "mpg", {}), (-1, "mpg", {}), (4.75, "litres", {})],
)
def test_a_business_bar_must_be_positive_and_in_the_target_unit(error, unit, expected_bar):
    from hypotrail.ml.tabular.journey import criterion_options

    workload = auto_mpg()
    workload["brief"]["current_method_error"] = {"value": error, "measure": "rmse", "unit": unit}
    assert [item["value"] for item in criterion_options(workload, "rmse")] == [
        {"metric": "rmse_reduction", "min_share": share, **expected_bar} for share in (0.05, 0.1, 0.2)
    ]


def test_choices_read_frozen_metadata_without_memberships_or_a_development_export(tmp_path):
    from hypotrail.ml.tabular.journey import criterion_options, error_measure

    inputs = tabular_inputs(tmp_path)
    original = json.loads(inputs[1].read_bytes())
    original["error_metrics"] = ["rmse"]
    original["brief"]["current_method_error"] = {"value": 9.25, "measure": "rmse", "unit": "mpg"}
    inputs[1].write_text(json.dumps(original), encoding="utf-8")
    study = tmp_path / "study"
    spec = initialize(inputs, study)["study"]
    refs = {item["ref"]["role"]: item["ref"] for item in spec["artifacts"]}
    (study / refs["memberships"]["path"]).unlink()
    inputs[1].unlink()
    inputs[2].unlink()
    frozen = canonical.loads(artifacts.read_verified(study, refs["tabular_workload"]))
    assert error_measure(frozen) == "rmse"
    assert [item["value"] for item in criterion_options(frozen)] == [
        {"metric": "rmse_reduction", "min_share": share, "business_max_error": 9.25}
        for share in (0.05, 0.1, 0.2)
    ]


def structural_record(analysis, values, column=None):
    return {
        "analysis": analysis, "column": column, "partition": "dev", "reads_target": False,
        "study_revision": "revision", "membership_sha256": "membership", "development_sha256": "export",
        "values": {"partition": "dev", "n_rows": 100, **values},
    }


def test_preparation_drafts_the_pinned_rules_from_target_free_results():
    from hypotrail.ml.tabular.journey import preprocessing_draft

    quality = structural_record("quality", {
        "cardinality": [{"column": "origin", "n_distinct": 20, "rare_rows": 30, "rare": [{"n_rows": 1}]}],
        "missing": [{"column": "weight", "n_missing": 5}, {"column": "acceleration", "n_missing": 80}],
        "ranges": [
            {"column": "displacement", "n_below": 1, "n_above": 0, "skewness": 2},
            {"column": "cylinders", "max": 31, "quantiles": {"0.99": 10}, "skewness": 3},
            {"column": "horsepower", "skewness": 1},
        ],
    })
    distribution = structural_record("distribution", {"numeric": {"skewed": True}}, "weight")
    report = preprocessing_draft(auto_mpg(), ("quality-id", quality), {"weight": ("weight-id", distribution)})
    assert report["drafted"] is True
    assert report["value"] == {
        "rare_category_min_rows": {"origin": 30}, "missing": {"weight": "indicator"},
        "caps": {"displacement": [0.005, 0.995], "cylinders": [0.005, 0.995]},
        "log_transform": ["horsepower", "weight"], "motivated_by": ["quality-id", "weight-id"],
    }
    assert [
        (reason["rule"], reason["column"], reason["evidence"]) for reason in report["reasons"]
    ] == [
        ("rare_categories", "origin", {"result_id": "quality-id", "path": "cardinality.0.rare"}),
        ("missing_indicator", "weight", {"result_id": "quality-id", "path": "missing.0.n_missing"}),
        ("cap_declared_range", "displacement", {"result_id": "quality-id", "path": "ranges.0.n_below"}),
        ("cap_extreme_tail", "cylinders", {"result_id": "quality-id", "path": "ranges.1.max"}),
        ("signed_log", "horsepower", {"result_id": "quality-id", "path": "ranges.2.skewness"}),
        ("signed_log", "weight", {"result_id": "weight-id", "path": "numeric.skewed"}),
    ]
    assert report["reasons"][4]["text"] == (
        "The distribution of horsepower is strongly skewed (a long tail of large values): "
        "a signed log brings its scale closer to the others."
    )
    assert report["alternatives"] == [{
        "label": "Without transformation",
        "why": "Nothing is added, to compare: the model keeps only the fixed preparation.",
        "value": {
            "rare_category_min_rows": 0, "missing": "none", "caps": {}, "log_transform": [],
            "motivated_by": ["quality-id", "weight-id"],
        },
    }]


def test_preparation_keeps_the_default_when_no_rule_fires():
    from hypotrail.ml.tabular.journey import preprocessing_draft

    quality = structural_record("quality", {
        "missing": [{"column": "weight", "n_missing": 4}],
        "cardinality": [{"column": "origin", "n_distinct": 19, "rare_rows": 30, "rare": [{"n_rows": 20}]}],
        "ranges": [{"column": "cylinders", "max": 30, "quantiles": {"0.99": 10}, "skewness": 0.99}],
    })
    distribution = structural_record("distribution", {"numeric": {"skewed": False}}, "cylinders")
    report = preprocessing_draft(auto_mpg(), ("q", quality), {"cylinders": ("d", distribution)})
    assert report["drafted"] is False
    assert report["reasons"] == []
    assert report["value"] == report["alternatives"][0]["value"]
    assert report["motivated_by"] == ["q", "d"]


@pytest.mark.parametrize("altered", [
    {"reads_target": True}, {"partition": "public_check"}, {"analysis": "special_values"},
    {"study_revision": "stale"}, {"membership_sha256": "different_membership"}, {"development_sha256": "different_export"},
])
def test_preparation_refuses_inapplicable_or_target_read_results(altered):
    from hypotrail.ml.tabular.journey import preprocessing_draft

    quality = structural_record("quality", {})
    distribution = {**structural_record("distribution", {"numeric": {"skewed": True}}, "weight"), **altered}
    with pytest.raises(ValueError, match="target-free development"):
        preprocessing_draft(auto_mpg(), ("q", quality), {"weight": ("d", distribution)})


def test_frozen_choices_use_verified_source_order_and_old_declaration_fallback(tmp_path):
    from hypotrail.ml.tabular.journey import feature_availability, preprocessing_draft

    inputs = tabular_inputs(tmp_path)
    study = tmp_path / "study"
    spec = initialize(inputs, study)["study"]
    refs = {item["ref"]["role"]: item["ref"] for item in spec["artifacts"]}
    frozen = canonical.loads(artifacts.read_verified(study, refs["tabular_workload"]))
    source_order = canonical.loads(artifacts.read_verified(study, refs["tabular_sampling"]))["columns"]
    quality = structural_record("quality", {})
    distributions = {
        name: (name, structural_record("distribution", {"numeric": {"skewed": True}}, name))
        for name in ("acceleration", "weight")
    }

    legacy, _ = feature_availability(frozen, kept_uncertain=("acceleration",))
    assert legacy == ("acceleration", "cylinders", "displacement", "horsepower", "origin", "weight")
    resolved, _ = feature_availability(frozen, kept_uncertain=("acceleration",), column_order=source_order)
    assert resolved == ("cylinders", "displacement", "horsepower", "weight", "acceleration", "origin")

    old_draft = preprocessing_draft(frozen, ("q", quality), distributions, kept_uncertain=("acceleration",))
    draft = preprocessing_draft(
        frozen, ("q", quality), distributions, kept_uncertain=("acceleration",), column_order=source_order,
    )
    assert old_draft["value"]["log_transform"] == ["acceleration", "weight"]
    assert draft["value"]["log_transform"] == ["weight", "acceleration"]
    assert [reason["column"] for reason in draft["reasons"]] == ["weight", "acceleration"]
    assert draft["motivated_by"] == ["q", "weight", "acceleration"]


def test_supplied_source_order_must_cover_the_declared_columns_once():
    from hypotrail.ml.tabular.journey import feature_availability

    workload = auto_mpg()
    order = tuple(workload["columns"])
    for invalid in (order[:-1], (*order, order[0]), (*order[:-1], "undeclared")):
        with pytest.raises(ValueError, match="each declared column exactly once"):
            feature_availability(workload, column_order=invalid)
