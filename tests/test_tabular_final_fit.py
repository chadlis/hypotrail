"""The final refit applies exactly the adopted preparation the development folds apply (T18, review of #479).

Synthetic rows only: the "final" rows here are invented and stand for the sealed rows of a Study.
"""

import numpy as np
import pytest

from hypotrail.ml.tabular import configuration, run
from hypotrail.ml.tabular.configuration import Preparation

PLAN = {
    "missing": {"x": "indicator"},
    "rare_category_min_rows": {"group": 3},
    "caps": {"x": [0.1, 0.9]},
    "log_transform": ["x"],
}


def _rows(count, *, final=False, seed=0):
    draw = np.random.default_rng(seed)
    rows = []
    for index in range(count):
        x = None if index % 11 == 3 else float(draw.uniform(-50, 400))
        rows.append({
            "x": x, "y": float(draw.normal(5, 2)), "group": ("a", "b", "c", "rare")[index % 4 if index % 9 else 3],
            "_final": final,  # not a feature: marks where a row came from
        })
    return rows


def _target(rows):
    return [(np.sign(row["x"]) * np.log1p(abs(row["x"])) if row["x"] is not None else 2.0) * 3 + row["y"] for row in rows]


@pytest.mark.parametrize("configuration_id", ["linear", "ridge_stronger", "ridge_nested_cv"])
def test_the_final_refit_applies_the_adopted_preparation_learned_on_development_rows_only(monkeypatch, configuration_id):
    preparation = Preparation(numeric=("x", "y"), categorical=("group",), fold_preparation=PLAN)
    development, final = _rows(60), _rows(12, final=True, seed=1)
    targets = _target(development)
    calls = []
    native = configuration.prepare_fold

    def spy(training, evaluation, features, plan, **options):
        made = native(training, evaluation, features, plan, **options)
        calls.append({"training": list(training), "evaluation": list(evaluation), "plan": plan, "fitted": made[2]})
        return made

    monkeypatch.setattr(configuration, "prepare_fold", spy)
    predictions, parameters = run.predict_final(development, targets, final, configuration_id, preparation)

    # Every preparation is learned on development rows only, with the adopted plan; the last one is the final refit's.
    assert calls and all(not row["_final"] for call in calls for row in call["training"])
    assert all(call["plan"] is PLAN for call in calls)
    refit = calls[-1]
    assert len(refit["training"]) == len(development) and all(row["_final"] for row in refit["evaluation"])

    # The final pipeline is the development pipeline's spec: the same prepared design, fitted on every development row.
    alpha = {"linear": None, "ridge_stronger": 10.0}.get(configuration_id)
    if configuration_id == "ridge_nested_cv":
        alpha = parameters["tuning"]["choice"]["value"]
    monkeypatch.setattr(configuration, "prepare_fold", native)
    design, fitted, pending = preparation.prepared_pair(preparation.fitting_rows(development), preparation.fitting_rows(final))
    assert refit["fitted"]["log_transform"] == ["x"]
    expected = design.pipeline(alpha).fit(fitted, np.asarray(targets)).predict(pending)
    assert predictions == pytest.approx(tuple(expected.tolist()))


def test_the_ebm_final_fit_learns_the_adopted_preparation_on_development_rows_only(monkeypatch):
    from hypotrail.ml.tabular import families

    preparation = Preparation(numeric=("x", "y"), categorical=("group",), fold_preparation=PLAN)
    development, final = _rows(60), _rows(12, final=True, seed=1)
    calls = []
    native = configuration.prepare_fold

    def spy(training, evaluation, features, plan, **options):
        calls.append({"training": list(training), "evaluation": list(evaluation), "plan": plan})
        return native(training, evaluation, features, plan, **options)

    monkeypatch.setattr(configuration, "prepare_fold", spy)
    predictions, parameters = families.fit_final("ebm", development, _target(development), final, preparation)
    assert len(predictions) == len(final) and parameters["tuning"]["choice"]["value"] in families.FAMILY_GRIDS["ebm"]
    assert calls and all(call["plan"] is PLAN for call in calls)
    assert all(not row["_final"] for call in calls for row in call["training"])
    refit = calls[-1]
    assert len(refit["training"]) == len(development) and all(row["_final"] for row in refit["evaluation"])
