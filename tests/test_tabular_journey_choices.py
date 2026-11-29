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
