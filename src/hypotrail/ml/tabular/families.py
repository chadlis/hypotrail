"""Tabular regression family choices ported from OLD at 4ef4925."""

import warnings
from collections.abc import Mapping, Sequence

from hypotrail.ml.tabular.configuration import INNER_FOLDS, INNER_SEED, Preparation, choose_parameter


FAMILY_GRIDS = {"ebm": (0, 3), "hgb": (2, 4)}
_FAMILY_PARAMETERS = {"ebm": "interactions", "hgb": "max_depth"}
_FIT_SEED = 0
_FAMILIES = ("linear", "ebm", "hgb")


def shortlist(
    declaration: Mapping | None, diagnostics: Mapping | None, *, diagnostic_result: str | None = None,
) -> dict:
    """Choose the pinned family order from declared constraints and linear diagnostics.

    Text keys refer to the journey's existing trials catalogue.
    """
    declared = (declaration or {}).get("constraints") or {}
    interpretability = declared.get("interpretability")
    declared_value = interpretability.get("value") if isinstance(interpretability, Mapping) else None
    constraint = declared_value if declared_value in ("required", "preferred", "none") else "none"
    checks = diagnostics.get("linear_checks") if isinstance(diagnostics, Mapping) else None
    flags = list((checks or {}).get("flags") or [])
    families = []
    for name in _FAMILIES:
        allowed = name != "hgb" or constraint != "required"
        families.append({
            "family": name,
            "default": name == "linear",
            "interpretability": "black_box" if name == "hgb" else "glass_box",
            "allowed": allowed,
            "excluded_reason_key": None if allowed else "excluded.interpretability",
            "motivated": name != "linear" and bool(flags) and allowed,
        })
    if checks is None:
        recommendation, key = ("rerun_diagnostics", "shortlist.old_diagnostics") if isinstance(diagnostics, Mapping) else (
            "run_diagnostics", "shortlist.no_diagnostics",
        )
    elif not flags:
        recommendation, key = "stay_linear", "shortlist.stay_linear"
    else:
        recommendation, key = "compare_nonlinear", "shortlist.try_nonlinear"
    return {
        "constraints": {"interpretability": constraint, "declared": bool(interpretability)},
        "evidence": {"source": diagnostic_result, "checked": checks is not None, "flags": flags, "checks": checks},
        "families": families,
        "shortlist": ["linear", *(family["family"] for family in families if family["motivated"])],
        "recommendation": recommendation,
        "text_key": key,
        "data_contingent": bool(flags),
        "catalogue": list(_FAMILIES),
    }


def estimator(family: str, *, value: int, seed: int, columns: int, categorical: Sequence[int]):
    """Build the pinned regressor for one grid value and the prepared column order."""
    if type(value) is not int or value not in FAMILY_GRIDS.get(family, ()):
        raise ValueError("The model family or its tuning value is unavailable.")

    if family == "ebm":
        from interpret.glassbox import ExplainableBoostingRegressor

        # Preserve the pinned engine's inference, including numeric-looking category strings.
        return ExplainableBoostingRegressor(
            interactions=value, random_state=seed, outer_bags=1, inner_bags=0,
            max_rounds=500, learning_rate=0.05, n_jobs=1,
        )

    import numpy as np
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OrdinalEncoder

    categories = sorted(categorical)
    numeric = [index for index in range(columns) if index not in categories]
    parts = []
    if categories:
        parts.append(("categorical", OrdinalEncoder(
            handle_unknown="use_encoded_value", unknown_value=np.nan, encoded_missing_value=np.nan,
            max_categories=250,
        ), categories))
    if numeric:
        parts.append(("numeric", "passthrough", numeric))
    prepare = ColumnTransformer(parts, verbose_feature_names_out=False)
    model = HistGradientBoostingRegressor(
        max_depth=value, random_state=seed, categorical_features=[True] * len(categories) + [False] * len(numeric),
        max_iter=100, learning_rate=0.1, early_stopping=False,
    )
    return Pipeline([("preprocess", prepare), ("model", model)])


def _family_inputs(values, categorical, missing):
    import numpy as np

    prepared = np.array(values, dtype=object, copy=True)
    for index in range(prepared.shape[1]):
        if index in categorical:
            prepared[:, index] = [missing if value is None or value != value else str(value) for value in prepared[:, index]]
        else:
            prepared[:, index] = prepared[:, index].astype(float)
    return prepared


def fit_predict(family: str, train, target, evaluation, *, categorical: Sequence[int], value: int, seed: int):
    """Fit on supplied prepared training rows and predict the separate evaluation rows."""
    import numpy as np
    from threadpoolctl import threadpool_limits

    missing = None if family == "ebm" else np.nan
    learning = _family_inputs(train, categorical, missing)
    pending = _family_inputs(evaluation, categorical, missing)
    model = estimator(family, value=value, seed=seed, columns=learning.shape[1], categorical=categorical)
    target = np.asarray(target)
    if family == "ebm":
        with warnings.catch_warnings():
            # The pinned engine uses the fitted terms rather than the plots that warn about missing values.
            warnings.simplefilter("ignore", UserWarning)
            model.fit(learning, target)

    with threadpool_limits(limits=1, user_api="openmp"):
        if family == "hgb":
            model.fit(learning, target)
        return np.asarray(model.predict(pending), dtype=float)


def _predictor(family: str, preparation: Preparation):
    numeric_count = len(preparation.numeric)
    categorical = tuple(range(numeric_count, numeric_count + len(preparation.categorical)))

    def predict(train, observed, evaluation, value):
        design, training, pending = preparation.prepared_pair(train, evaluation)
        numeric_end = len(design.numeric)
        marker_end = numeric_end + len(design.missing_indicators)
        # The old design appends special-value and learned indicators after the original features.
        order = [
            *range(numeric_count), *range(marker_end, training.shape[1]),
            *range(numeric_end, marker_end), *range(numeric_count, numeric_end),
        ]
        return fit_predict(family, training[:, order], observed, pending[:, order], categorical=categorical, value=value, seed=_FIT_SEED)

    return predict


def fit_development(family: str, rows, targets, membership, fold_ids, preparation: Preparation):
    """Tune on each outer training subset and refit to predict its validation fold."""
    import numpy as np

    inputs = preparation.fitting_rows(rows)
    values = FAMILY_GRIDS[family]
    predict = _predictor(family, preparation)
    predictions = np.empty_like(targets)
    choices = []
    for fold in fold_ids:
        validation = membership == fold
        train, observed = inputs[~validation], targets[~validation]
        choice = choose_parameter(train, observed, values, predict)
        choices.append({"fold": int(fold), **choice})
        predictions[validation] = predict(train, observed, inputs[validation], choice["value"])
    return predictions, {"seed": _FIT_SEED, "tuning": {
        "parameter": _FAMILY_PARAMETERS[family], "values": values, "inner_folds": INNER_FOLDS,
        "seed": INNER_SEED, "metric": "mae", "per_fold": choices,
    }}


def fit_final(family: str, rows, targets, evaluation, preparation: Preparation):
    """Tune on every development row by inner cross-validation, refit on all of them and predict the final-test rows.

    The same choice and fit as one outer fold of `fit_development`, with the development rows as its training subset.
    """
    import numpy as np

    train, pending = preparation.fitting_rows(rows), preparation.fitting_rows(evaluation)
    values = FAMILY_GRIDS[family]
    predict = _predictor(family, preparation)
    observed = np.asarray(targets, dtype=float)
    choice = choose_parameter(train, observed, values, predict)
    predictions = predict(train, observed, pending, choice["value"])
    return predictions, {"seed": _FIT_SEED, "tuning": {
        "parameter": _FAMILY_PARAMETERS[family], "values": values, "inner_folds": INNER_FOLDS,
        "seed": INNER_SEED, "metric": "mae", "choice": choice,
    }}
