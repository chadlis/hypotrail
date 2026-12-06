"""What if replays only the registered out-of-fold Development predictions."""

import json

import pytest
from _study_helpers import run_cli, run_json
from test_final_test_gate import (  # noqa: F401
    FINAL_TARGETS, assess as assess_fit, command, fit, open_final_test, opened_walk, printed_values, sequence,
)
from test_tabular_diagnostics import assessed_study  # noqa: F401

from hypotrail.core import exposure
from hypotrail.core import study as layout
from hypotrail.core.errors import HypotrailError
from hypotrail.ml.tabular import assess, step_cards


def test_the_whatif_part_contains_only_aligned_saved_development_points(assessed_study, monkeypatch):
    study, _, rows, assessments = assessed_study
    prefix = sequence(study)
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": row["assessment_id"]} for name, row in assessments.items()
    })
    read = command("journey", "--study", study, "--part", "whatif")
    assert set(read) == {"ok", "schema_version", "language", "write_sequence", "whatif"}
    projection = read["whatif"]
    assert projection["partition"] == "dev"
    assert {model["configuration"] for model in projection["models"]} == {"linear", "mean_baseline"}
    assert sorted(projection["observed"]) == sorted(row["mpg"] for row in rows)
    assert all(len(model["predicted"]) == len(rows) for model in projection["models"])
    small = [
        group for model in projection["models"] for feature in model["by_feature"]
        for group in feature["groups"] if group["small_cell"]
    ]
    assert small
    assert all(set(group) == {"value", "n", "small_cell"} for group in small)
    assert set(projection) == {"partition", "unit", "observed", "models", "residuals_by", "flagged"}
    assert sequence(study) == prefix


def test_the_whatif_part_groups_every_models_residuals_by_model_year_as_the_old_view(assessed_study, monkeypatch):
    study, _, rows, assessments = assessed_study
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": row["assessment_id"]} for name, row in assessments.items()
    })
    projection = command("journey", "--study", study, "--part", "whatif")["whatif"]
    bands = projection["residuals_by"]
    assert bands["column"] == "model_year" and not bands["binned"]
    assert [(group["value"], group["n_rows"]) for group in bands["groups"]] == [("70", 40), ("71", 30), ("72", 30)]
    for model in projection["models"]:
        residuals = [observed - predicted for observed, predicted in zip(projection["observed"], model["predicted"])]
        weighted = sum(group["n_rows"] * group["models"][model["configuration"]]["mean_residual"] for group in bands["groups"])
        assert weighted / len(rows) == pytest.approx(sum(residuals) / len(rows))
    # Each model's own residuals: the reference's bands are not the linear model's.
    means = {name: [group["models"][name]["mean_residual"] for group in bands["groups"]] for name in ("linear", "mean_baseline")}
    assert means["linear"] != pytest.approx(means["mean_baseline"])


def test_each_model_of_the_whatif_part_carries_its_scatter_and_five_largest_errors(assessed_study, monkeypatch):
    study, _, rows, assessments = assessed_study
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": row["assessment_id"]} for name, row in assessments.items()
    })
    projection = command("journey", "--study", study, "--part", "whatif")["whatif"]
    by_row = {row["row_id"]: row for row in rows}
    for model in projection["models"]:
        scatter = model["scatter"]
        assert (scatter["n_rows"], scatter["n_shown"]) == (len(rows), len(rows))
        assert sorted(point["prediction"] for point in scatter["points"]) == sorted(model["predicted"])
        residuals = sorted((abs(observed - predicted) for observed, predicted in zip(projection["observed"], model["predicted"])),
                           reverse=True)
        largest = model["largest"]
        assert [abs(row["residual"]) for row in largest] == pytest.approx(residuals[:5])
        for row in largest:
            source = by_row[row["row_key"]]
            assert row["observed"] == pytest.approx(source["mpg"])
            assert row["residual"] == pytest.approx(row["observed"] - row["prediction"])
            assert list(row["values"]) == sorted(row["values"])
            assert row["values"]["horsepower"] == str(source["horsepower"]) and row["values"]["origin"] == source["origin"]


def test_a_column_the_study_excluded_is_in_no_largest_error_and_no_residual_group(assessed_study, monkeypatch):
    study, _, _, assessments = assessed_study
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": row["assessment_id"]} for name, row in assessments.items()
    })
    projection = command("journey", "--study", study, "--part", "whatif")["whatif"]
    fitted = fitted_features(study, assessments["linear"]["observation_set_id"])
    assert "acceleration" not in fitted
    for model in projection["models"]:
        assert {feature["column"] for feature in model["by_feature"]} == set(fitted)
        assert all(set(row["values"]) == set(fitted) for row in model["largest"])


def test_the_whatif_part_names_the_columns_the_registered_linear_checks_flag(assessed_study, monkeypatch):
    from hypotrail.ml.tabular.diagnostics import read_development

    study, _, _, assessments = assessed_study
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": row["assessment_id"]} for name, row in assessments.items()
    })
    prefix = sequence(study)
    projection = command("journey", "--study", study, "--part", "whatif")["whatif"]
    checks = read_development(study, linear_assessment_id=assessments["linear"]["assessment_id"],
                              baseline_assessment_id=assessments["mean_baseline"]["assessment_id"])["linear_checks"]
    flagged = [flag["feature"] for flag in checks["flags"] if flag["feature"]]
    assert flagged
    assert projection["flagged"] == flagged
    assert sequence(study) == prefix


def fitted_features(study, observation_set_id):
    """The columns the linear fit recorded in its preparation."""
    _, manifest = layout.find_observation_set(study, observation_set_id)
    preparation = manifest["effective_config"]["configuration"]["declared"]["preparation"]
    return {*preparation["numeric"], *preparation["categorical"]}


def test_a_model_year_band_under_the_small_count_bound_keeps_only_its_count():
    import numpy as np

    from hypotrail.ml.tabular import whatif

    bands = whatif.period_groups("model_year", [70] * 30 + [71] * 5, {"linear": np.ones(35)}, "year (19xx)")
    assert bands["groups"] == [
        {"value": "70", "n_rows": 30, "small_count": False, "models": {"linear": {"mean_residual": 1.0}}},
        {"value": "71", "n_rows": 5, "small_count": True},
    ]


def test_a_marked_assessment_is_refused_before_any_prediction_lookup(assessed_study, monkeypatch):
    from hypotrail.ml.tabular import whatif

    study, _, _, assessments = assessed_study
    linear = assessments["linear"]["assessment_id"]
    monkeypatch.setattr(exposure, "entries", lambda _: [{"assessment_ids": [linear]}])

    def no_point_access(*args, **kwargs):
        pytest.fail("A marked Assessment must be refused before Observation metadata is opened")

    monkeypatch.setattr(assess, "development_observation_record", no_point_access)
    with pytest.raises(HypotrailError) as refusal:
        whatif.read(study, {"linear": linear}, unit="mpg")
    assert refusal.value.code == "PUBLIC_CHECK_REFUSED"


def test_replay_opens_only_the_completed_comparison_of_the_displayed_pair(assessed_study, monkeypatch):
    from hypotrail.core import study, write_journal
    from hypotrail.ml.tabular import whatif

    folder, _, _, assessed = assessed_study
    fits = {name: row["assessment_id"] for name, row in assessed.items()}
    compared = command(
        "compare", "--study", folder, "--control", fits["mean_baseline"], "--candidate", fits["linear"],
        "--read-sequence", str(sequence(folder)),
    )["comparison"]["comparison_id"]
    journal = write_journal.entries(folder)
    unrelated = folder / study.COMPARISONS_DIR / "unrelated" / "comparison.json"
    unrelated.parent.mkdir()
    unrelated.write_text("unrelated file must not be opened")
    original = study.read_record
    opened = []

    def read_named(root, relative):
        opened.append(relative)
        return original(root, relative)

    monkeypatch.setattr(study, "read_record", read_named)
    registered = {"linear": compared}
    wrong_kind = [
        {**entry, "written": [dict(item, kind="assessment") if item["id"] == compared else item
                              for item in entry.get("written", [])]}
        for entry in journal
    ]
    with pytest.raises(HypotrailError) as not_comparison:
        whatif.from_comparisons(folder, registered, fits, wrong_kind)
    assert not_comparison.value.code == "COMPARISON_NOT_FOUND"
    assert opened == []
    records = whatif.from_comparisons(folder, registered, fits, journal)
    assert records["linear"]["comparison_id"] == compared
    assert opened == [f"{study.COMPARISONS_DIR}/{compared}/comparison.json"]
    with pytest.raises(HypotrailError) as wrong_pair:
        whatif.from_comparisons(folder, registered, {**fits, "linear": fits["mean_baseline"]}, journal)
    assert wrong_pair.value.code == "OBSERVATIONS_INVALID"


def test_the_replay_refuses_public_check_observation_metadata_before_the_sentinel_payload(assessed_study, monkeypatch):
    from hypotrail.core import artifacts, study
    from hypotrail.ml.tabular import whatif

    root, _, _, assessed = assessed_study
    linear = assessed["linear"]
    sentinel = "unread-public-check-observations.csv"
    monkeypatch.setattr(study, "find_observation_set", lambda *_: (
        {"provenance": {"partition": "public_check"}, "normalized_ref": {"path": sentinel}},
        {"effective_config": {"partition": "public_check"}},
    ))
    read = artifacts.read_verified

    def checked_read(study_root, ref):
        assert ref["path"] != sentinel
        return read(study_root, ref)

    monkeypatch.setattr(artifacts, "read_verified", checked_read)
    with pytest.raises(HypotrailError) as refusal:
        whatif.read(root, {"linear": linear["assessment_id"]}, unit="mpg")
    assert refusal.value.code == "PUBLIC_CHECK_REFUSED"
    assert sentinel not in refusal.value.message


def test_a_sentinel_planted_in_public_check_is_found_nowhere_in_the_whatif_read(assessed_study, monkeypatch):
    study, _, _, assessments = assessed_study
    fits = {name: row["assessment_id"] for name, row in assessments.items()}
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {name: {"id": identifier} for name, identifier in fits.items()})
    # The fixture's one public_check row is named "synthetic-final"; the Study keeps it among its memberships.
    sentinel = b"synthetic-final"
    assert any(sentinel in file.read_bytes() for file in study.rglob("*") if file.is_file())
    code, payload, err = run_json("journey", "--study", study, "--part", "whatif")
    assert code == 0, (payload, err)
    assert payload["whatif"]["partition"] == "dev" and payload["whatif"]["models"]
    assert sentinel.decode() not in json.dumps(payload, ensure_ascii=False) + err


def test_the_whatif_part_is_read_with_json_only(assessed_study):
    study = assessed_study[0]
    code, out, err = run_cli("journey", "--study", str(study), "--part", "whatif")
    assert code == 2 and out == ""
    assert "The data, evidence and whatif parts are read with --json." in err


def test_after_the_final_test_opens_the_whatif_read_holds_no_final_test_value(opened_walk, monkeypatch):
    from hypotrail.ml.tabular import whatif

    study, _, _ = opened_walk
    development = {}
    for configuration in ("mean_baseline", "linear"):
        code, ran, err = fit(study, configuration)
        assert code == 0, (ran, err)
        code, assessed, err = assess_fit(study, ran["observation_set_id"])
        assert code == 0, (assessed, err)
        development[configuration] = {"ran": ran, "id": assessed["assessment"]["assessment_id"]}
    open_final_test(study, [development[name]["ran"]["attempt"]["attempt_id"] for name in ("mean_baseline", "linear")])
    final = {}
    for configuration in ("linear", "mean_baseline"):
        code, ran, err = fit(study, configuration, "public_check")
        assert code == 0, (ran, err)
        code, assessed, err = assess_fit(study, ran["observation_set_id"])
        assert code == 0, (assessed, err)
        final[configuration] = assessed["assessment"]["assessment_id"]
    command(
        "compare", "--study", study, "--control", final["mean_baseline"], "--candidate", final["linear"],
        "--read-sequence", str(sequence(study)),
    )
    assert command("status", "--study", study)["exposures"]["recorded_in_this_study"] == 3
    monkeypatch.setattr(step_cards.Evidence, "models_assessments", lambda _: {
        name: {"id": entry["id"]} for name, entry in development.items()
    })
    code, payload, err = run_json("journey", "--study", study, "--part", "whatif")
    assert code == 0, (payload, err)
    assert payload["whatif"]["partition"] == "dev" and len(payload["whatif"]["observed"]) == 6
    text = json.dumps(payload) + err
    assert printed_values(payload) == [] and "final-7" not in text and "final-8" not in text
    with pytest.raises(HypotrailError) as refusal:
        whatif.read(study, {"linear": final["linear"]}, unit="mpg")
    assert refusal.value.code == "PUBLIC_CHECK_REFUSED"


def test_the_linear_draft_is_the_old_what_if_draft_byte_for_byte():
    """The restatement, rationale and note of the old What if drawer, as the old tool's English walk captured them."""
    from pathlib import Path

    from hypotrail.ml.tabular import whatif

    root = Path(__file__).resolve().parents[1]
    sources = json.loads((root / "src" / "hypotrail" / "ml" / "tabular" / "journey" / "whatif.json").read_bytes())["sources"]
    elements = json.loads((root / sources["note"]).read_bytes())["elements"]
    start = next(index for index, element in enumerate(elements) if "ht-wi-draft" in element["classes"])
    title, label, quoted, rationale = elements[start + 1:start + 5]
    assert "ht-wi-label" in label["classes"] and "data-draft-restatement" in quoted["data"]
    # The captured linear Comparison's figures (shown to two decimals) and its result ID.
    record = {
        "comparison_id": "5cb4ede72a3b13032fc12e6b3579f0351729e779a418a2735a3c9b18f2db8cd7", "coverage": {"paired": 318},
        "tabular": {"models": {"candidate": {"mae": 3.69}, "control": {"mae": 7.16}},
                    "differences": {"mae": {"point": -3.4711084159252765, "low": -3.965386759546768, "high": -2.962045859596586}}},
    }
    draft = whatif.draft(record, "linear", "mpg")
    assert draft["restatement"] == quoted["text"]
    assert draft["rationale"] == rationale["text"]
    # The old title holds the label's element, then a space and the note.
    assert " " + draft["note"] == title["text"]
