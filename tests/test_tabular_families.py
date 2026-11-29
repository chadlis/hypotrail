"""Check the tabular regression families against pinned settings on synthetic rows."""

import numpy as np
import pytest


@pytest.mark.parametrize(("diagnostics", "recommendation"), [
    (None, "run_diagnostics"),
    ({}, "rerun_diagnostics"),
    ({"linear_checks": {"flags": []}}, "stay_linear"),
])
def test_without_fit_diagnostics_that_motivate_variants_the_shortlist_keeps_linear(diagnostics, recommendation):
    from hypotrail.ml.tabular.families import shortlist

    result = shortlist({}, diagnostics)
    assert result["recommendation"] == recommendation
    assert result["shortlist"] == ["linear"]
    assert not result["data_contingent"]
    assert result["evidence"]["checked"] is (recommendation == "stay_linear")
    assert all(not family["motivated"] for family in result["families"])


@pytest.mark.parametrize(("required", "allowed"), [
    (False, ["linear", "ebm", "hgb"]),
    (True, ["linear", "ebm"]),
])
def test_shortlist_orders_the_readable_family_first_and_respects_a_declared_constraint(required, allowed):
    from hypotrail.ml.tabular.families import shortlist

    declaration = {"constraints": {"interpretability": {"value": "required" if required else "preferred"}}}
    flags = [{"kind": "shape", "feature": "synthetic-feature"}]
    checks = {"flags": flags}
    result = shortlist(declaration, {"linear_checks": checks}, diagnostic_result="synthetic-diagnostic")
    assert result["recommendation"] == "compare_nonlinear"
    assert result["shortlist"] == allowed
    assert result["data_contingent"] is True
    assert result["evidence"] == {
        "source": "synthetic-diagnostic", "checked": True, "flags": flags, "checks": checks,
    }
    _, ebm, hgb = result["families"]
    assert ebm["family"] == "ebm" and ebm["allowed"] and ebm["motivated"]
    assert hgb["family"] == "hgb" and hgb["allowed"] is (not required)
    assert hgb["motivated"] is (not required)
    assert hgb["excluded_reason_key"] == ("excluded.interpretability" if required else None)
    assert result["text_key"] == "shortlist.try_nonlinear"


def test_the_two_estimator_catalogues_keep_the_pinned_grids_settings_and_seed():
    from hypotrail.ml.tabular.families import FAMILY_GRIDS, estimator

    assert FAMILY_GRIDS == {"ebm": (0, 3), "hgb": (2, 4)}
    params = estimator("ebm", value=3, seed=17, columns=3, categorical=(1,)).get_params()
    assert {key: params[key] for key in ("interactions", "outer_bags", "inner_bags", "max_rounds", "learning_rate", "n_jobs", "random_state")} == {
        "interactions": 3, "outer_bags": 1, "inner_bags": 0, "max_rounds": 500, "learning_rate": 0.05, "n_jobs": 1, "random_state": 17,
    }
    pipeline = estimator("hgb", value=2, seed=17, columns=3, categorical=(1,))
    params = pipeline.named_steps["model"].get_params()
    assert {key: params[key] for key in ("max_depth", "max_iter", "learning_rate", "early_stopping", "random_state", "categorical_features")} == {
        "max_depth": 2, "max_iter": 100, "learning_rate": 0.1, "early_stopping": False, "random_state": 17,
        "categorical_features": [True, False, False],
    }
    name, encoder, columns = pipeline.named_steps["preprocess"].transformers[0]
    assert name == "categorical" and columns == [1]
    assert encoder.max_categories == 250 and encoder.handle_unknown == "use_encoded_value"
    assert np.isnan(encoder.unknown_value) and np.isnan(encoder.encoded_missing_value)


@pytest.mark.parametrize(("family", "value"), [("ebm", 3), ("hgb", 2)])
def test_each_family_fits_seeded_and_predicts_missing_and_unseen_categories(family, value):
    from hypotrail.ml.tabular.families import fit_predict

    training = np.array([[index, f"category-{index % 3}" if index % 7 else None, 4.0] for index in range(24)], dtype=object)
    targets = np.array([(index % 4) ** 2 + index / 7 for index in range(24)])
    evaluation = np.array([[4, "unseen", 4.0], [13, None, 4.0], [9, "category-2", 4.0]], dtype=object)
    result = fit_predict(family, training, targets, evaluation, categorical=(1,), value=value, seed=17)
    repeated = fit_predict(family, training, targets, evaluation, categorical=(1,), value=value, seed=17)
    assert result.shape == (3,) and np.isfinite(result).all()
    np.testing.assert_array_equal(result, repeated)
