from math import log

import pytest


FEATURES = {"x": "numeric", "group": "category", "marker": "numeric", "y": "numeric"}
ROWS = (
    {"x": -10, "group": "red", "marker": None, "y": None, "marker=?": 1},
    {"x": 0, "group": "red", "marker": 2, "y": 2, "marker=?": 0},
    {"x": 10, "group": "blue", "marker": 3, "y": 3, "marker=?": 0},
    {"x": 1000, "group": "unseen", "marker": None, "y": None, "marker=?": 1},
    {"x": None, "group": None, "marker": 4, "y": 4, "marker=?": 0},
)
OPTIONS = {
    "missing": {"x": "indicator", "marker": "indicator", "y": "indicator", "unused": "indicator"},
    "rare_category_min_rows": {"group": 2},
    "caps": {"x": (0.25, 0.75)},
    "log_transform": ["x"],
}


def test_preparation_learns_caps_and_rare_levels_only_in_each_fit_fold():
    from hypotrail.ml.tabular.fold_preparation import prepare_fold

    outer_train, outer_evaluation, outer = prepare_fold(ROWS[:3], ROWS[3:], FEATURES, OPTIONS, special_missing={"marker"})
    assert [row["x"] for row in outer_train] == pytest.approx([-log(6), 0, log(6)])
    assert outer_evaluation[0]["x"] == pytest.approx(log(6))
    assert outer_evaluation[1]["x"] is None
    assert [row["group"] for row in outer_train] == ["red", "red", "(rare)"]
    assert [row["group"] for row in outer_evaluation] == ["(rare)", None]
    assert outer == {
        "missing_indicators": ["y=(missing)"],
        "rare_categories": {"group": {"kept": 1, "folded": ["blue"]}},
        "caps": {"x": [-5.0, 5.0]}, "log_transform": ["x"], "ignored": ["unused"],
    }

    inner_train, inner_evaluation, inner = prepare_fold(ROWS[:2], ROWS[2:3], FEATURES, OPTIONS, special_missing={"marker"})
    assert [row["x"] for row in inner_train] == pytest.approx([-log(8.5), -log(3.5)])
    assert inner_evaluation[0]["x"] == pytest.approx(-log(3.5))
    assert inner["caps"] == {"x": [-7.5, -2.5]}
    assert inner["rare_categories"] == {"group": {"kept": 1, "folded": []}}
    assert inner_evaluation[0]["group"] == "(rare)"


def test_validation_rows_do_not_change_fitted_training_values_or_add_indicators():
    from hypotrail.ml.tabular.fold_preparation import prepare_fold

    train = ROWS[:3]
    first, predicted, fitted = prepare_fold(train, ROWS[3:], FEATURES, OPTIONS, special_missing={"marker"})
    altered_evaluation = [{**ROWS[3], "x": -1e14, "group": "blue", "y": 7} for _ in range(20)]
    second, _, altered = prepare_fold(train, altered_evaluation, FEATURES, OPTIONS, special_missing={"marker"})
    assert first == second and fitted == altered
    assert [row["y=(missing)"] for row in first] == [1, 0, 0]
    assert [row["y=(missing)"] for row in predicted] == [1, 0]
    assert [row["marker=?"] for row in predicted] == [1, 0]
    assert all("marker=(missing)" not in row and "x=(missing)" not in row for row in [*first, *predicted])
    assert [row["x"] for row in ROWS] == [-10, 0, 10, 1000, None]
    assert "y=(missing)" not in ROWS[0]


def test_default_or_absent_preparation_preserves_the_fixed_inputs():
    from hypotrail.ml.tabular.fold_preparation import prepare_fold

    default = {"missing": "none", "rare_category_min_rows": 0, "caps": {}, "log_transform": []}
    train, evaluation, fitted = prepare_fold(ROWS[:3], ROWS[3:], FEATURES, None, special_missing={"marker"})
    assert train == list(ROWS[:3]) and evaluation == list(ROWS[3:]) and fitted is None
    train, evaluation, fitted = prepare_fold(ROWS[:3], ROWS[3:], FEATURES, default, special_missing={"marker"})
    assert train == list(ROWS[:3]) and evaluation == list(ROWS[3:])
    assert fitted == {"missing_indicators": [], "rare_categories": {}, "caps": {}, "log_transform": [], "ignored": []}


def test_no_training_values_supply_no_cap_bound():
    from hypotrail.ml.tabular.fold_preparation import prepare_fold

    options = {"missing": "none", "rare_category_min_rows": 0, "caps": {"x": (0.25, 0.75)}, "log_transform": []}
    train, evaluation, fitted = prepare_fold([{"x": None}], [{"x": 100}], {"x": "numeric"}, options)
    assert train == [{"x": None}] and evaluation == [{"x": 100}]
    assert fitted["caps"] == {"x": [None, None]}
