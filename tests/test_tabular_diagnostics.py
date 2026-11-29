"""Check the pinned development diagnostics on invented Observations."""

import csv
import json
from pathlib import Path

import numpy as np
import pytest
from _study_helpers import EXAMPLES, run_json
from test_tabular_init import initialize
from test_tabular_run import authorize_export, execute

from hypotrail.core import artifacts, canonical, study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError
from hypotrail.ml.tabular import development, diagnostics as tabular_diagnostics
from hypotrail.ml.tabular.study import SAMPLING_ROLE


@pytest.fixture
def assessed_study(tmp_path, monkeypatch, request):
    examples = tmp_path / "examples"
    workload = examples / "auto_mpg" / "workload.json"
    workload.parent.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    order = getattr(request, "param", ())
    columns = declaration["columns"]
    declaration["columns"] = {name: columns[name] for name in dict.fromkeys((*order, *columns))}
    rows = [
        {
            "row_id": f"invented-{power}-{mass}", "fold": (power + mass) % 5 + 1,
            "mpg": 10 + power + 2 * mass + (power - 4.5)**2 + (mass - 4.5)**2,
            "cylinders": 4, "displacement": 100, "horsepower": 40 + power, "weight": 1500 + 10 * mass,
            "acceleration": 3, "model_year": 70 + mass % 3, "origin": "1", "car_name": "synthetic",
        }
        for power in range(10) for mass in range(10)
    ]
    assignment = tmp_path / "assignment.csv"
    memberships = ("row_id,partition,fold\n" + "".join(
        f"{row['row_id']},dev,{row['fold']}\n" for row in rows
    ) + "synthetic-final,public_check,\n").encode()
    assignment.write_bytes(memberships)
    declaration["memberships"] = {"sha256": canonical.sha256_hex(memberships), "dev": len(rows), "public_check": 1, "folds": 5}
    workload.write_text(json.dumps(declaration), encoding="utf-8")
    study = tmp_path / "study"
    initialize((examples, workload, assignment), study)
    export = tmp_path / "development.csv"
    with export.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        writer.writerows(reversed(rows))
    authorize_export(monkeypatch, export)
    assessments = {}
    for sequence, configuration in ((2, "mean_baseline"), (6, "linear")):
        code, ran, stderr = execute(study, configuration, sequence=sequence)
        assert code == 0, (ran, stderr)
        code, assessed, stderr = run_json(
            "assess", "--study", study, "--observations", ran["observation_set_id"], "--scorer", "regression_mae_v1",
            "--references", "tabular_dev", "--read-sequence", str(sequence + 2),
        )
        assert code == 0, (assessed, stderr)
        assessments[configuration] = assessed["assessment"]
    return study, export, rows, assessments


def read(study, assessments, **options):
    return tabular_diagnostics.read_development(
        study, linear_assessment_id=assessments["linear"]["assessment_id"],
        baseline_assessment_id=assessments["mean_baseline"]["assessment_id"], **options,
    )


def test_track_read_uses_verified_assessments_without_a_write(assessed_study):
    study, _, rows, assessments = assessed_study
    before = {file.relative_to(study): file.read_bytes() for file in study.rglob("*") if file.is_file()}

    result = read(study, assessments)

    assert {file.relative_to(study): file.read_bytes() for file in study.rglob("*") if file.is_file()} == before
    assert result["unit"] == "mpg"
    assert [(flag["check"], flag["feature"]) for flag in result["linear_checks"]["flags"] if flag["feature"]] == [
        ("nonlinearity", "horsepower"), ("nonlinearity", "weight"),
    ]
    [period] = result["residuals_by"]
    assert period["column"] == "model_year"
    assert [group["value"] for group in period["groups"]] == ["70", "71", "72"]
    assert all(group["models"].keys() == {"linear", "mean_baseline"} for group in period["groups"])
    assert sum(group["n_rows"] for group in period["groups"]) == 100
    assert {point["row_key"]: point["observed"] for point in result["scatter"]["points"]} == {
        row["row_id"]: row["mpg"] for row in rows
    }
    assert "synthetic-final" not in json.dumps(result)


@pytest.mark.parametrize(("failure", "code"), (
    ("wrong_partition", "PUBLIC_CHECK_REFUSED"), ("wrong_configuration", "OBSERVATIONS_INVALID"),
    ("stale_assessment", "OBSERVATIONS_INVALID"), ("public_observation", "PUBLIC_CHECK_REFUSED"),
    ("non_tabular_study", "UNSUPPORTED_CAPABILITY"), ("protected_study", "RANKING_HELD_OUT_REFUSED"),
    ("changed_attempt", "OBSERVATIONS_INVALID"),
))
def test_track_read_refuses_other_inputs_before_opening_any_points(assessed_study, monkeypatch, failure, code):
    study, _, _, assessments = assessed_study
    linear = assessments["linear"]
    if failure == "wrong_configuration":
        assessments["linear"] = assessments["mean_baseline"]
    if failure == "stale_assessment":
        old = layout.find_assessment
        monkeypatch.setattr(layout, "find_assessment", lambda path, identity: (
            {**linear, "study_revision": {**linear["study_revision"], "number": 2}}
            if identity == linear["assessment_id"] else old(path, identity)
        ))
    if failure == "public_observation":
        old = layout.find_observation_set
        baseline = assessments["mean_baseline"]["observation_set_id"]

        def public_observation(path, identity):
            observation, manifest = old(path, identity)
            if identity == baseline:
                observation = {**observation, "provenance": {**observation["provenance"], "partition": "public_check"}}
            return observation, manifest

        monkeypatch.setattr(layout, "find_observation_set", public_observation)
    if failure in ("non_tabular_study", "protected_study"):
        spec = {"domain": "ranking", "partition": "held_out"} if failure == "protected_study" else {"domain": "regression"}
        monkeypatch.setattr(layout, "read_spec", lambda _: spec)
        monkeypatch.setattr(layout, "find_assessment", lambda *_: pytest.fail("Looked for an Assessment before refusing"))
    if failure == "changed_attempt":
        old = layout.find_observation_set

        def changed_attempt(path, identity):
            observation, manifest = old(path, identity)
            if identity == linear["observation_set_id"]:
                manifest = {**manifest, "effective_config": {**manifest["effective_config"], "bounds": {}}}
            return observation, manifest

        monkeypatch.setattr(layout, "find_observation_set", changed_attempt)
    verified = artifacts.read_verified

    def metadata_only(path, ref):
        assert ref["role"] in ("assessment", "observation_set", "tabular_workload"), ref["role"]
        return verified(path, ref)

    monkeypatch.setattr(artifacts, "read_verified", metadata_only)
    monkeypatch.setattr(development, "read", lambda *_: pytest.fail("Opened the development export before refusing"))
    options = {"partition": "public_check"} if failure == "wrong_partition" else {}
    with pytest.raises(InvalidInputError) as caught:
        read(study, assessments, **options)
    assert caught.value.code == code


@pytest.mark.parametrize("role", ("references", "observations"))
def test_track_read_refuses_changed_scored_artifacts(assessed_study, role):
    study, _, _, assessments = assessed_study
    observation, _ = layout.find_observation_set(study, assessments["linear"]["observation_set_id"])
    ref = assessments["linear"]["references_ref"] if role == "references" else observation["normalized_ref"]
    artifacts.resolve(study, ref["path"]).write_bytes(b"changed")

    with pytest.raises(IntegrityError) as caught:
        read(study, assessments)
    assert caught.value.code == "ARTIFACT_INTEGRITY"


def test_track_read_refuses_a_new_export_pin_after_fitting(assessed_study, monkeypatch):
    study, export, _, assessments = assessed_study
    export.write_bytes(export.read_bytes().replace(b",synthetic\n", b",different\n"))
    authorize_export(monkeypatch, export)
    open_file = development.os.open

    def refuse_export(path, *args, **kwargs):
        assert Path(path) != export, "Opened a repinned development export"
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(development.os, "open", refuse_export)

    with pytest.raises(IntegrityError) as caught:
        read(study, assessments)
    assert caught.value.code == "DATA_INTEGRITY"


def alter_fit(monkeypatch, observation_id, change):
    find = layout.find_observation_set

    def altered(study, identity):
        observation, manifest = find(study, identity)
        if identity == observation_id:
            effective = manifest["effective_config"]
            change(effective)
            manifest["effective_config_digest"] = canonical.digest(effective)
        return observation, manifest

    monkeypatch.setattr(layout, "find_observation_set", altered)


@pytest.mark.parametrize("failure", ("different_pin", "missing_pin", "excluded_feature", "wrong_kind", "missing_feature"))
def test_track_read_refuses_conflicting_recorded_inputs_before_points(assessed_study, monkeypatch, failure):
    study, _, _, assessments = assessed_study
    configuration = "mean_baseline" if failure in ("different_pin", "missing_pin") else "linear"

    def change(effective):
        if failure == "different_pin":
            effective["input_digests"]["dataset"] = "b" * 64
        elif failure == "missing_pin":
            del effective["input_digests"]["dataset"]
        else:
            preparation = effective["configuration"]["declared"]["preparation"]
            if failure == "excluded_feature":
                preparation["numeric"].append("acceleration")
            elif failure == "wrong_kind":
                preparation["categorical"].append(preparation["numeric"].pop())
            else:
                preparation["numeric"].remove("weight")

    alter_fit(monkeypatch, assessments[configuration]["observation_set_id"], change)
    verified = artifacts.read_verified

    def metadata_only(path, ref):
        assert ref["role"] in ("assessment", "observation_set", "tabular_workload"), ref["role"]
        return verified(path, ref)

    monkeypatch.setattr(artifacts, "read_verified", metadata_only)
    monkeypatch.setattr(development, "read", lambda *_, **__: pytest.fail("Opened the export before checking the recorded inputs"))

    with pytest.raises(IntegrityError) as caught:
        read(study, assessments)
    assert caught.value.code == "DATA_INTEGRITY"


def test_residuals_keep_the_recorded_numeric_order_when_source_order_is_unavailable(assessed_study, monkeypatch):
    study, _, _, assessments = assessed_study
    spec = layout.read_spec(study)
    older_spec = {**spec, "artifacts": [entry for entry in spec["artifacts"] if entry["ref"]["role"] != SAMPLING_ROLE]}
    monkeypatch.setattr(layout, "read_spec", lambda _: older_spec)

    def reordered(effective):
        effective["configuration"]["declared"]["preparation"]["numeric"].reverse()

    alter_fit(monkeypatch, assessments["linear"]["observation_set_id"], reordered)

    result = read(study, assessments)

    assert [item["column"] for item in result["by_feature"]] == ["origin", "weight", "horsepower", "displacement", "cylinders"]


@pytest.mark.parametrize("assessed_study", [("weight", "cylinders", "horsepower", "displacement")], indirect=True)
def test_residuals_keep_frozen_source_order_separate_from_fit_order(assessed_study):
    study, _, _, assessments = assessed_study
    _, manifest = layout.find_observation_set(study, assessments["linear"]["observation_set_id"])
    preparation = manifest["effective_config"]["configuration"]["declared"]["preparation"]
    assert preparation["numeric"] == ["cylinders", "displacement", "horsepower", "weight"]

    result = read(study, assessments)

    assert [item["column"] for item in result["by_feature"]] == ["origin", "weight", "cylinders", "horsepower", "displacement"]
    assert [flag["feature"] for flag in result["linear_checks"]["flags"] if flag["feature"]] == ["weight", "horsepower"]


def test_track_read_rejects_tampered_frozen_source_order_before_points(assessed_study, monkeypatch):
    study, _, _, assessments = assessed_study
    spec = layout.read_spec(study)
    sampling = next(entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == SAMPLING_ROLE)
    artifacts.resolve(study, sampling["path"]).write_bytes(b"changed")
    monkeypatch.setattr(development, "read", lambda *_, **__: pytest.fail("Opened the export before checking the frozen order"))

    with pytest.raises(IntegrityError) as caught:
        read(study, assessments)

    assert caught.value.code == "ARTIFACT_INTEGRITY"


def diagnostics(rows, observed, predictions, features, **options):
    from hypotrail.ml.tabular.diagnostics import development_diagnostics

    keyed = {f"synthetic-{index}": row for index, row in enumerate(rows)}
    return development_diagnostics("dev", keyed, observed, predictions, features, candidate="linear", **options)


def test_residual_groups_keep_tied_quantiles_and_missing_values():
    rows = [{"signal": value} for value in [0.0] * 25 + list(range(1, 11)) + [None]]
    observed = np.arange(len(rows), dtype=float) % 5
    result = diagnostics(rows, observed, {"linear": np.zeros(len(rows))}, {"signal": "numeric"})
    assert result["by_feature"] == [{
        "column": "signal",
        "binned": True,
        "binning": "5 quantile bins of the rows shown",
        "groups": [
            {"value": "(-0.001, 3.2]", "n": 28, "mean_residual": pytest.approx(53 / 28), "mae": pytest.approx(53 / 28), "small_cell": True},
            {"value": "(3.2, 10.0]", "n": 7, "mean_residual": pytest.approx(17 / 7), "mae": pytest.approx(17 / 7), "small_cell": True},
            {"value": "(missing)", "n": 1, "mean_residual": 0, "mae": 0, "small_cell": True},
        ],
    }]


def test_residual_groups_keep_numeric_order_and_flag_only_cells_under_thirty_rows():
    rows = [{"signal": value} for value in [10] * 30 + [2] * 29]
    observed = np.ones(len(rows))
    result = diagnostics(rows, observed, {"linear": np.zeros(len(rows))}, {"signal": "integer"})
    groups = result["by_feature"][0]["groups"]
    assert [(group["value"], group["n"], group["small_cell"]) for group in groups] == [("2", 29, True), ("10", 30, False)]


def test_category_groups_keep_the_largest_eleven_before_other_and_missing():
    values = [f"level-{index:02d}" for index in range(12)] + [None, None]
    rows = [{"category": value} for value in values]
    result = diagnostics(rows, np.zeros(len(rows)), {"linear": np.ones(len(rows))}, {"category": "category"})
    groups = result["by_feature"][0]["groups"]
    assert [(group["value"], group["n"]) for group in groups] == [
        *((f"level-{index:02d}", 1) for index in range(10)),
        ("(other values)", 2),
        ("(missing)", 2),
    ]


def test_period_uses_observed_bin_labels_and_the_same_groups_for_both_models():
    years = np.tile(np.arange(70, 83), 4)
    rows = [{"year": int(year)} for year in years]
    result = diagnostics(rows, years, {"linear": years - (years - 76), "baseline": years - 2}, {},
                         period_column="year", period_unit="year")
    [period] = result["residuals_by"]
    assert period["column"] == "year" and period["binned"]
    assert period["binning"] == "5 out-of-fold quantile bins"
    assert period["min_group_rows"] == 30
    assert [
        (group["value"], group["n_rows"], group["models"]["linear"]["mean_residual"])
        for group in period["groups"]
    ] == [
        ("70 to 72 year", 12, -5), ("73 to 75 year", 12, -2), ("76 to 77 year", 8, 0.5),
        ("78 to 80 year", 12, 3), ("81 to 82 year", 8, 5.5),
    ]
    assert all(group["small_count"] and group["models"]["baseline"] == {"mae": 2, "mean_residual": 2}
               for group in period["groups"])


def test_scatter_samples_exactly_one_hundred_fifty_stably_spaced_points():
    rows = [{} for _ in range(300)]
    predictions = np.tile([3.0, 1.0, 2.0], 100)
    scatter = diagnostics(rows, predictions + 1.0, {"linear": predictions}, {})["scatter"]
    order = [*range(1, 300, 3), *range(2, 300, 3), *range(0, 300, 3)]
    positions = [round(index * 299 / 149) for index in range(150)]
    assert (scatter["n_rows"], scatter["n_shown"]) == (300, 150)
    assert [point["row_key"] for point in scatter["points"]] == [f"synthetic-{order[index]}" for index in positions]
    assert all(point["observed"] == point["prediction"] + 1 and point["residual"] == 1 for point in scatter["points"])


def test_observed_predicted_diagnostic_uses_tie_aware_rank_correlation_under_ten_rows():
    result = diagnostics([{}] * 6, [1, 2, 6, 9, 12, 15], {"linear": [1, 2, 3, 4, 5, 6]}, {})
    value = result["heteroscedasticity"]
    assert value["abs_residual_prediction_correlation"] == pytest.approx(0.9856107606091623)
    assert value["spread_ratio_top_bottom"] is None
    assert value["flag"] is True


def test_nonlinearity_uses_pooled_residual_spread_and_bonferroni():
    signal_a = np.tile(np.repeat(np.arange(10), 10), 4)
    signal_b = np.tile(np.arange(10), 40)
    predicted = np.repeat([20, 25, 30, 35], 100)
    observed = predicted + (signal_a - 4.5)**2 + (signal_b - 4.5)**2 - 16.5
    rows = [{"signal_a": a, "signal_b": b} for a, b in zip(signal_a, signal_b, strict=True)]
    result = diagnostics(rows, observed, {"linear": predicted}, {"signal_a": "numeric", "signal_b": "integer"})
    checks = result["linear_checks"]
    assert [(entry["check"], entry["feature"]) for entry in checks["flags"]] == [
        ("nonlinearity", "signal_a"), ("nonlinearity", "signal_b"),
    ]
    for entry in checks["nonlinearity"]:
        assert entry["df"] == 5 and entry["level"] == 0.005
        assert entry["statistic"] == pytest.approx(169.27272727272725)
        assert entry["p_value"] == pytest.approx(1.0429597615078899e-34, rel=1e-12, abs=0)


def test_interaction_uses_cochrans_q_on_slopes_and_overall_slope_stays_in_band():
    predicted = np.tile(np.arange(1, 121), 2)
    observed = predicted * np.repeat([0.6, 1.4], 120) + np.tile(np.arange(1, 121) % 3 - 1, 2)
    rows = [{"segment": value} for value in ["a"] * 120 + ["b"] * 120]
    result = diagnostics(rows, observed, {"linear": predicted}, {"segment": "category"})
    checks = result["linear_checks"]
    [segment] = checks["interaction"]
    assert [group["slope"] for group in segment["groups"]] == pytest.approx([0.5997222029307591, 1.399722202930759])
    assert segment["df"] == 1 and segment["q"] == pytest.approx(67972.72131138426)
    assert segment["p_value"] == 0 and segment["flagged"] is True
    assert checks["calibration_slope"]["slope"] == pytest.approx(0.9997222029307591)
    assert [(entry["check"], entry["feature"]) for entry in checks["flags"]] == [("interaction", "segment")]


@pytest.mark.parametrize("partition", ["public_check", "held_out"])
def test_other_partitions_are_refused_before_taking_any_values(partition):
    from hypotrail.ml.tabular.diagnostics import development_diagnostics

    class UnreadRows:
        def __len__(self):
            pytest.fail("The supplied rows were touched.")

    with pytest.raises(ValueError, match="development Partition"):
        development_diagnostics(partition, UnreadRows(), (), {}, {}, candidate="linear")


def test_integer_degrees_chi_square_tail_matches_the_old_scipy_tail():
    from scipy.stats import chi2

    from hypotrail.ml.tabular.diagnostics import _chi_square_tail

    for degrees in range(1, 12):
        for statistic in (0.0, 0.00001, 0.1, 1.0, 5.0, float(chi2.isf(0.01, degrees)), 200.0, 720.0):
            assert _chi_square_tail(statistic, degrees) == pytest.approx(chi2.sf(statistic, degrees), rel=2e-12, abs=0)


def test_calibration_slope_requires_both_the_band_and_interval_to_flag():
    predicted = np.arange(1, 41, dtype=float)
    observed = 0.55 * predicted + (predicted % 3 - 1)
    checks = diagnostics([{}] * 40, observed, {"linear": predicted}, {})["linear_checks"]
    slope = checks["calibration_slope"]
    assert slope["band"] == [0.8, 1.2]
    assert slope["low"] < slope["slope"] < slope["high"] < 0.8
    assert checks["flags"] == [{"check": "calibration_slope", "feature": None, "p_value": None, "slope": slope["slope"]}]
    exact = diagnostics([{}] * 40, 0.5 * predicted, {"linear": predicted}, {})["linear_checks"]
    assert exact["calibration_slope"]["se"] == 0
    assert exact["calibration_slope"]["low"] is None
    assert exact["flags"] == []
