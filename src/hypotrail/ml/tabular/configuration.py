"""Build the declared linear preparation before fitting a development fold."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.model_selection import KFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from hypotrail.core import decisions
from hypotrail.ml.tabular.journey import applied_uncertain_features, feature_availability


RIDGE_ALPHA = {"ridge_stronger": 10.0, "ridge_weaker": 1.0}
RIDGE_GRID = (100.0, 10.0, 1.0, 0.1, 0.01)
INNER_FOLDS = 3
INNER_SEED = 20261020


@dataclass(frozen=True)
class Preparation:
    numeric: tuple[str, ...] = ()
    categorical: tuple[str, ...] = ()
    log_transform: tuple[str, ...] = ()
    missing_indicators: tuple[str, ...] = ()

    def __post_init__(self):
        columns = self.numeric + self.categorical
        if not columns or len(columns) != len(set(columns)):
            raise ValueError("Linear preparation requires distinct feature columns.")
        if not set(self.log_transform) <= set(self.numeric):
            raise ValueError("A log transform requires a numeric feature column.")
        indicators = set(self.missing_indicators)
        if len(indicators) != len(self.missing_indicators) or not indicators <= set(self.numeric):
            raise ValueError("Missing indicators require distinct numeric feature columns.")

    @classmethod
    def from_workload(
        cls, workload: Mapping, *, dropped_group: str | None = None, kept_uncertain: Sequence[str] = (),
    ) -> "Preparation":
        """Prepare the declared features available at prediction time."""
        columns = workload["columns"]
        target = columns.get(workload["target_column"])
        if target is None or target["role"] != "target":
            raise ValueError("The declared target must name a target column.")
        available, _ = feature_availability(workload, kept_uncertain=kept_uncertain)
        features = {name: columns[name]["type"] for name in available}
        removed = set()
        if dropped_group is not None:
            removed = {name for name in features if columns[name].get("group") == dropped_group}
            if not removed or len(removed) == len(features):
                raise ValueError("The group must remove at least one available feature and leave another.")
            features = {name: kind for name, kind in features.items() if name not in removed}
        preparation = workload.get("preparation", {})
        return cls(
            numeric=tuple(name for name, kind in features.items() if kind in ("integer", "numeric")),
            categorical=tuple(name for name, kind in features.items() if kind in ("category", "string")),
            log_transform=tuple(name for name in preparation.get("log_transform", ()) if name not in removed),
            missing_indicators=tuple(name for name in preparation.get("missing_indicators", ()) if name not in removed),
        )

    @classmethod
    def from_study(cls, study: Path, workload: Mapping, *, dropped_group: str | None = None) -> "Preparation":
        """Resolve the adopted inputs of this Study, with the Workload default before adoption."""
        selected = applied_uncertain_features(workload, decisions.history(study))
        return cls.from_workload(workload, dropped_group=dropped_group, kept_uncertain=selected)

    def inputs(self, rows: Sequence[Mapping[str, float | str | None]]) -> np.ndarray:
        """Convert normalized cells and apply transforms independent of the training fold."""
        numeric_count = len(self.numeric) + len(self.missing_indicators)
        inputs = np.empty((len(rows), numeric_count + len(self.categorical)), dtype=object)
        for index, column in enumerate(self.numeric):
            values = np.array([row[column] for row in rows], dtype=float)
            if column in self.log_transform:
                values = np.sign(values) * np.log1p(np.abs(values))
            inputs[:, index] = values
        # The companion appends a numeric indicator for a declared special missing value.
        # Keep the missing cell in its original column for fold-local imputation.
        for index, column in enumerate(self.missing_indicators, start=len(self.numeric)):
            values = np.asarray(inputs[:, self.numeric.index(column)], dtype=float)
            inputs[:, index] = np.isnan(values).astype(float)
        for index, column in enumerate(self.categorical, start=numeric_count):
            inputs[:, index] = [np.nan if row[column] is None else str(row[column]) for row in rows]
        return inputs

    def pipeline(self, alpha: float | None = None) -> Pipeline:
        numeric = Pipeline([
            ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
            ("scale", StandardScaler()),
        ])
        categorical = Pipeline([
            ("impute", SimpleImputer(strategy="most_frequent", keep_empty_features=True)),
            ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ])
        numeric_count = len(self.numeric) + len(self.missing_indicators)
        prepare = ColumnTransformer([
            ("numeric", numeric, list(range(numeric_count))),
            ("categorical", categorical, list(range(numeric_count, numeric_count + len(self.categorical)))),
        ])
        estimator = LinearRegression() if alpha is None else Ridge(alpha=alpha)
        return Pipeline([("prepare", prepare), ("model", estimator)])


def choose_parameter(inputs: np.ndarray, targets: np.ndarray, values: Sequence, predict) -> dict:
    """Select a grid value on the outer training rows in the export's source order."""
    splits = list(KFold(n_splits=INNER_FOLDS, shuffle=True, random_state=INNER_SEED).split(inputs))
    best, best_error = values[0], float("inf")
    scores = []
    for value in values:
        errors = []
        for train, validation in splits:
            prediction = predict(inputs[train], targets[train], inputs[validation], value)
            errors.append(float(np.mean(np.abs(targets[validation] - prediction))))
        mean = sum(errors) / len(errors)
        scores.append({"value": value, "mean": mean})
        if mean < best_error - 1e-12:
            best, best_error = value, mean
    return {"value": best, "inner_scores": scores}


def choose_ridge(preparation: Preparation, inputs: np.ndarray, targets: np.ndarray) -> dict:
    """Select the penalty using the declared linear pipeline on each inner split."""
    def predict(train, observed, evaluation, alpha):
        return preparation.pipeline(alpha).fit(train, observed).predict(evaluation)

    return choose_parameter(inputs, targets, RIDGE_GRID, predict)
