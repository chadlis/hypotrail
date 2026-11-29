import csv
import json
import math

import pytest
from _study_helpers import EXAMPLES, run_json
from test_tabular_init import initialize

from hypotrail.core import artifacts, canonical, study as layout


@pytest.fixture
def development_study(tmp_path, monkeypatch, request):
    examples = tmp_path / "examples"
    directory = examples / "auto_mpg"
    directory.mkdir(parents=True)
    declaration = json.loads((EXAMPLES / "auto_mpg" / "workload.json").read_bytes())
    if getattr(request, "param", False):
        declaration["columns"]["mpg"] = dict(declaration["columns"]["horsepower"])
    memberships = ("row_id,partition,fold\n" + "".join(
        f"dev-{item},dev,{(item - 1) // 3 + 1}\n" for item in range(1, 7)
    ) + "synthetic-final,public_check,\n").encode()
    assignment = tmp_path / "assignment.csv"
    assignment.write_bytes(memberships)
    declaration["memberships"] = {"sha256": canonical.sha256_hex(memberships), "dev": 6, "public_check": 1, "folds": 2}
    workload = directory / "workload.json"
    workload.write_bytes(canonical.dumps(declaration))
    study = tmp_path / "study"
    initialize((examples, workload, assignment), study)
    export = tmp_path / "development.csv"
    with export.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, ["row_id", "fold", *declaration["columns"]], lineterminator="\n")
        writer.writeheader()
        for item in range(6, 0, -1):
            writer.writerow({
                "row_id": f"dev-{item}", "fold": (item - 1) // 3 + 1, "mpg": 2 * item + 1,
                "cylinders": item, "displacement": 100, "horsepower": 50, "weight": 2100, "acceleration": 1000 - item,
                "model_year": 77, "origin": "1", "car_name": "synthetic",
            })
    authorize_export(monkeypatch, export)
    return study, export


def authorize_export(monkeypatch, export):
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_FILE", str(export))
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_SHA256", canonical.sha256_hex(export.read_bytes()))


def execute(study, configuration="linear", *, partition="dev", sequence=2, request_id=None, retry_of=None):
    return run_json(
        "run", "ml", "--study", study, "--config", configuration, "--partition", partition,
        "--request-id", request_id or f"synthetic-{configuration}", "--read-sequence", str(sequence),
        *(("--retry-of", retry_of) if retry_of else ()),
    )


def test_cli_records_both_development_attempts_and_assessments(development_study, monkeypatch):
    study, export = development_study
    observations = []
    for index, configuration in enumerate(("mean_baseline", "linear")):
        code, payload, err = execute(study, configuration, sequence=2 + 2 * index)
        assert code == 0, (payload, err)
        assert payload["attempt"]["item_counts"] == {"produced": 6, "failed": 0, "missing": 0}
        assert payload["attempt"]["effective_config"]["partition"] == "dev"
        assert str(export) not in json.dumps(payload)
        observations.append(payload["observation_set_id"])
    code, replay, err = execute(study, "linear")
    assert code == 0 and replay["replayed"], (replay, err)
    assert replay["observation_set_id"] == observations[-1]

    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_FILE")
    monkeypatch.delenv("HYPOTRAIL_TABULAR_DEV_SHA256")
    for index, observation_id in enumerate(observations):
        code, payload, err = run_json(
            "assess", "--study", study, "--observations", observation_id, "--scorer", "regression_mae_v1",
            "--references", "tabular_dev", "--read-sequence", str(6 + 2 * index),
        )
        assert code == 0, (payload, err)
        assessment = payload["assessment"]
        assert assessment["observation_set_id"] == observation_id
        assert assessment["counts"]["scored"] == 6
        assert all(metric["unit"] == "mpg" for metric in assessment["metrics"])
        expected = {"mae": 6, "rmse": math.sqrt(116 / 3), "mean_residual": 0} if index == 0 else {
            "mae": 0, "rmse": 0, "mean_residual": 0,
        }
        assert {metric["id"]: metric["value"] for metric in assessment["metrics"]} == pytest.approx(expected)
        assert "synthetic-final" not in json.dumps(payload) + err

    code, status, err = run_json("status", "--study", study, "--since", "2")
    assert code == 0, (status, err)
    assert status["write_sequence"] == 10 and status["exposures"]["recorded_in_this_study"] == 0
    assert [entry["command"] for entry in status["writes_since"]] == ["run ml"] * 4 + ["assess"] * 4
    assert all("synthetic-final" not in json.dumps(record) for record in status["writes_since"])


@pytest.mark.parametrize(("corruption", "error_code"), [
    ("digest", "DATA_INTEGRITY"),
    ("partition_member", "DATA_INTEGRITY"),
    ("fold", "DATA_INTEGRITY"),
    ("missing", "DATA_MISSING"),
])
def test_unverified_export_cannot_start_an_attempt(development_study, monkeypatch, corruption, error_code):
    study, export = development_study
    if corruption == "missing":
        export.unlink()
    elif corruption == "digest":
        export.write_bytes(export.read_bytes() + b"\n")
    else:
        if corruption == "partition_member":
            damaged = export.read_bytes().replace(b"dev-1,", b"synthetic-final,")
        else:
            damaged = export.read_bytes().replace(b"dev-1,1,", b"dev-1,2,")
        export.write_bytes(damaged)
        authorize_export(monkeypatch, export)
    code, payload, err = execute(study)
    assert code != 0 and payload["error"]["code"] == error_code
    assert all(value not in json.dumps(payload) + err for value in (str(export), "synthetic-final"))
    assert layout.attempt_ids(study) == []


def test_non_development_partition_refuses_before_reading_export(development_study):
    study, export = development_study
    export.unlink()
    code, payload, _ = execute(study, partition="public_check")
    assert code != 0 and payload["error"]["code"] == "PUBLIC_CHECK_REFUSED"
    assert layout.attempt_ids(study) == []


@pytest.mark.parametrize("development_study", [True], indirect=True)
def test_linear_refuses_a_target_declared_as_a_feature_before_reading_development(development_study):
    study, export = development_study
    export.unlink()

    code, payload, _ = execute(study)

    assert code != 0 and payload["error"]["code"] == "WORKLOAD_DECLARATION_INVALID"
    assert layout.attempt_ids(study) == []


def test_assessment_refuses_changed_frozen_references(development_study):
    study, _ = development_study
    code, payload, err = execute(study, "mean_baseline")
    assert code == 0, (payload, err)
    references = next(ref for ref in payload["attempt"]["input_refs"] if ref["role"] == "references")
    artifacts.resolve(study, references["path"]).write_bytes(b"tamper")
    code, payload, _ = run_json(
        "assess", "--study", study, "--observations", payload["observation_set_id"], "--scorer", "regression_mae_v1",
        "--references", "tabular_dev",
    )
    assert code != 0 and payload["error"]["code"] == "ARTIFACT_INTEGRITY"
    assert layout.assessment_records(study) == []


def test_mean_baseline_weights_other_fold_rows_and_keeps_input_order():
    from hypotrail.ml.tabular.run import predict_development

    targets = (2.0, 11.0, 4.0, 20.0, 14.0)
    folds = (1, 2, 1, 3, 2)

    predictions = predict_development(({},) * 5, targets, folds, "mean_baseline")

    assert predictions == pytest.approx((15.0, 26 / 3, 15.0, 31 / 4, 26 / 3))


def test_linear_applies_signed_log_before_fitting_fold_local_imputation():
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.run import predict_development

    rows = tuple({"power": value} for value in (-3, 15, None, 0, 3, 255))
    preparation = Preparation(numeric=("power",), log_transform=("power",))

    predictions = predict_development(rows, (-2, 4, 1, 0, 2, 8), (1, 1, 1, 2, 2, 2), "linear", preparation)

    assert predictions == pytest.approx((-2, 4, 2, 0, 2, 8), abs=1e-12)


def test_linear_treats_numeric_category_codes_as_nominal_and_ignores_unseen_levels():
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.run import predict_development

    rows = tuple({"origin": code} for code in (1, 1, 2, None, 3, None, 2))
    preparation = Preparation(categorical=("origin",))

    predictions = predict_development(
        rows, (10, 10, 20, 10, 100, 110, 120), (1, 1, 1, 1, 2, 2, 2), "linear", preparation
    )

    assert predictions[4:] == pytest.approx((15.0, 10.0, 20.0))


def test_development_metrics_use_every_row_and_observed_minus_predicted():
    from hypotrail.ml.tabular.assess import regression_metrics

    assert regression_metrics((2, 1, 14), (5, 1, 8)) == pytest.approx({
        "mae": 3.0,
        "rmse": math.sqrt(15),
        "mean_residual": 1.0,
    })


@pytest.mark.parametrize("targets,folds", [((1, 2), (1, 1)), ((1, 2), (1,)), ((1, math.inf), (1, 2))])
def test_predictions_refuse_malformed_development_inputs(targets, folds):
    from hypotrail.ml.tabular.run import predict_development

    with pytest.raises(ValueError):
        predict_development(({}, {}), targets, folds, "mean_baseline")


@pytest.mark.parametrize("targets,predictions", [((), ()), ((1, 2), (1,)), ((1,), (math.nan,))])
def test_assessment_refuses_unaligned_or_non_finite_values(targets, predictions):
    from hypotrail.ml.tabular.assess import regression_metrics

    with pytest.raises(ValueError):
        regression_metrics(targets, predictions)


def test_linear_cli_retains_the_declared_marker_in_addition_to_imputing(development_study, monkeypatch):
    study, export = development_study
    with export.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    for row in rows:
        if row["row_id"] in {"dev-2", "dev-5"}:
            row["horsepower"] = ""
            row["mpg"] = str(int(row["mpg"]) + 9)
    with export.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    authorize_export(monkeypatch, export)

    code, payload, err = execute(study)
    assert code == 0, (payload, err)
    config = payload["attempt"]["effective_config"]["configuration"]["declared"]
    code, scored, err = run_json(
        "assess", "--study", study, "--observations", payload["observation_set_id"], "--scorer", "regression_mae_v1",
        "--references", "tabular_dev", "--read-sequence", "4",
    )
    assert code == 0, (scored, err)
    assert {metric["id"]: metric["value"] for metric in scored["assessment"]["metrics"]} == pytest.approx(
        {"mae": 0, "rmse": 0, "mean_residual": 0}, abs=1e-12,
    )
    assert config["preparation"]["missing_indicators"] == ["horsepower"]


def test_special_marker_indicator_follows_numeric_and_precedes_nominal_inputs():
    from hypotrail.ml.tabular.configuration import Preparation

    preparation = Preparation(
        numeric=("power", "weight"), categorical=("origin",), log_transform=("power",), missing_indicators=("power",),
    )
    first, second = preparation.inputs([
        {"power": None, "weight": 3, "origin": "a"}, {"power": -3, "weight": 5, "origin": "b"},
    ]).tolist()
    assert math.isnan(first[0]) and first[1:] == [3, 1, "a"]
    assert second == [-math.log1p(3), 5, 0, "b"]


def test_cli_runs_and_assesses_the_nested_ridge_variant(development_study):
    from hypotrail.core import revisions

    study, _ = development_study
    code, payload, err = execute(study, "ridge_nested_cv")
    assert code == 0, (payload, err)
    config = payload["attempt"]["effective_config"]
    assert config["study_revision"] == revisions.identity(layout.read_spec(study))
    tuning = config["effective_parameters"]["tuning"]
    assert tuning["metric"] == "mae" and tuning["seed"] == 20261020 and tuning["inner_folds"] == 3
    assert [fold["fold"] for fold in tuning["per_fold"]] == [1, 2]
    assert [fold["value"] for fold in tuning["per_fold"]] == [0.01, 0.01]

    code, scored, err = run_json(
        "assess", "--study", study, "--observations", payload["observation_set_id"],
        "--scorer", "regression_mae_v1", "--references", "tabular_dev", "--read-sequence", "4",
    )
    assert code == 0, (scored, err)
    assert scored["assessment"]["counts"]["scored"] == 6
    metrics = {metric["id"]: metric["value"] for metric in scored["assessment"]["metrics"]}
    assert metrics["mae"] == pytest.approx(6 * 0.01 / 3.01)


def test_cli_variant_budget_refuses_a_fourth_before_writing_and_preserves_replays(development_study):
    study, _ = development_study
    records = []
    for index, variant in enumerate(("ridge_nested_cv", "ridge_stronger", "ridge_weaker")):
        code, payload, err = execute(study, variant, sequence=2 + 2 * index)
        assert code == 0, (payload, err)
        records.append(payload["attempt"]["attempt_id"])
    code, before, err = run_json("status", "--study", study, "--since", "2")
    assert code == 0 and before["write_sequence"] == 8, (before, err)
    files = sorted(path.relative_to(study) for path in study.rglob("*") if path.is_file())

    code, replay, err = execute(study, "ridge_nested_cv")
    assert code == 0 and replay["replayed"] and replay["attempt"]["attempt_id"] == records[0], (replay, err)
    code, refusal, _ = execute(study, "drop_group:Model", sequence=8)
    assert code == 2
    assert refusal["error"]["code"] == "VARIANT_BUDGET_EXHAUSTED"
    assert refusal["error"]["details"] == {"limit": 3, "used": 3, "configuration": "drop_group:Model"}
    assert run_json("status", "--study", study, "--since", "2")[1] == before
    assert sorted(path.relative_to(study) for path in study.rglob("*") if path.is_file()) == files
    assert sorted(layout.attempt_ids(study)) == sorted(records)

    code, retry, err = execute(study, "ridge_weaker", sequence=8, request_id="weak-retry", retry_of=records[-1])
    assert code == 0 and retry["attempt"]["retry_of"] == records[-1] and not retry["replayed"], (retry, err)
    code, second_refusal, _ = execute(study, "drop_group:Model", sequence=10)
    assert code == 2 and second_refusal["error"]["details"]["used"] == 3


@pytest.mark.parametrize(("configuration", "alpha"), [("ridge_stronger", 10), ("ridge_weaker", 1)])
def test_fixed_ridge_variants_apply_the_declared_penalty(configuration, alpha):
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.run import predict_development

    rows = tuple({"feature": item} for item in range(6))
    targets = tuple(2 * item for item in range(6))
    predictions = predict_development(rows, targets, (1, 1, 1, 2, 2, 2), configuration, Preparation(numeric=("feature",)))
    expected = tuple(mean * 2 + (value - mean) * 2 * 3 / (3 + alpha) for value, mean in zip(range(6), (4, 4, 4, 1, 1, 1)))
    assert predictions == pytest.approx(expected)


def test_nested_ridge_does_not_tune_on_the_outer_validation_targets():
    from hypotrail.ml.tabular.configuration import Preparation
    from hypotrail.ml.tabular.run import predict_development

    rows = tuple({"feature": item} for item in range(12))
    folds = (1, 2, 3) * 4
    targets = (3, 5, 6, 4, 8, 3, 15, 14, 10, 30, 27, 31)
    changed = tuple(target + 1000 if fold == 2 else target for target, fold in zip(targets, folds, strict=True))
    preparation = Preparation(numeric=("feature",))
    before = predict_development(rows, targets, folds, "ridge_nested_cv", preparation)
    after = predict_development(rows, changed, folds, "ridge_nested_cv", preparation)
    assert after[1::3] == before[1::3]
    assert after[::3] != before[::3]


def test_cli_drop_group_removes_features_and_their_preparation(development_study):
    study, _ = development_study
    code, payload, err = execute(study, "drop_group:Engine")
    assert code == 0, (payload, err)
    declared = payload["attempt"]["effective_config"]["configuration"]["declared"]
    assert declared["group"] == "Engine"
    assert declared["preparation"] == {"numeric": ["weight"], "categorical": ["origin"], "log_transform": [], "missing_indicators": []}


@pytest.mark.parametrize("group", ["unknown", "only"])
def test_group_removal_requires_a_change_with_at_least_one_feature_left(group):
    from hypotrail.ml.tabular.configuration import Preparation

    available = {"role": "feature", "type": "numeric", "group": "only", "availability": {"value": "available_at_prediction"}}
    declaration = {"target_column": "target", "columns": {"input": available, "target": {"role": "target"}}}
    with pytest.raises(ValueError, match="available feature"):
        Preparation.from_workload(declaration, dropped_group=group)


@pytest.mark.parametrize(("family", "parameter", "values", "expected_mae"), [
    ("ebm", "interactions", [0, 3], 4.000016064762949),
    ("hgb", "max_depth", [2, 4], 6),
])
def test_cli_runs_and_assesses_declared_model_families(development_study, family, parameter, values, expected_mae):
    from hypotrail.core import revisions

    study, export = development_study
    code, payload, err = execute(study, family)
    assert code == 0, (payload, err)
    attempt = payload["attempt"]
    assert attempt["item_counts"] == {"produced": 6, "failed": 0, "missing": 0}
    config = attempt["effective_config"]
    assert config["configuration"]["declared"]["kind"] == family
    assert config["study_revision"] == revisions.identity(layout.read_spec(study))
    tuning = config["effective_parameters"]["tuning"]
    assert {name: tuning[name] for name in ("parameter", "values", "inner_folds", "seed", "metric")} == {
        "parameter": parameter, "values": values, "inner_folds": 3, "seed": 20261020, "metric": "mae",
    }
    assert [fold["fold"] for fold in tuning["per_fold"]] == [1, 2]
    assert [fold["value"] for fold in tuning["per_fold"]] == [values[0], values[0]]
    assert all([score["value"] for score in fold["inner_scores"]] == values for fold in tuning["per_fold"])
    assert str(export) not in json.dumps(payload) + err

    code, replay, err = execute(study, family)
    assert code == 0 and replay["replayed"] and replay["attempt"]["attempt_id"] == attempt["attempt_id"], (replay, err)
    code, scored, err = run_json(
        "assess", "--study", study, "--observations", payload["observation_set_id"],
        "--scorer", "regression_mae_v1", "--references", "tabular_dev", "--read-sequence", "4",
    )
    assert code == 0, (scored, err)
    assert scored["assessment"]["counts"]["scored"] == 6
    metrics = {metric["id"]: metric["value"] for metric in scored["assessment"]["metrics"]}
    # The expected values come from the pinned old engine on this synthetic Study.
    assert metrics["mae"] == pytest.approx(expected_mae)
    assert "synthetic-final" not in json.dumps(scored) + err


def test_cli_model_families_use_the_shared_variant_budget(development_study):
    study, _ = development_study
    for index, variant in enumerate(("ridge_stronger", "ebm", "hgb")):
        code, payload, err = execute(study, variant, sequence=2 + 2 * index)
        assert code == 0, (payload, err)
    before = run_json("status", "--study", study, "--since", "2")[1]
    code, refusal, _ = execute(study, "ridge_weaker", sequence=8)
    assert code == 2 and refusal["error"]["code"] == "VARIANT_BUDGET_EXHAUSTED"
    assert refusal["error"]["details"] == {"limit": 3, "used": 3, "configuration": "ridge_weaker"}
    assert run_json("status", "--study", study, "--since", "2")[1] == before
