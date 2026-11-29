"""Build the declared linear preparation before fitting a development fold."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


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
    def from_workload(cls, workload: Mapping) -> "Preparation":
        """Prepare the declared features available at prediction time."""
        columns = workload["columns"]
        target = columns.get(workload["target_column"])
        if target is None or target["role"] != "target":
            raise ValueError("The declared target must name a target column.")
        features = {
            name: column["type"]
            for name, column in columns.items()
            if column["role"] == "feature" and column["availability"]["value"] == "available_at_prediction"
        }
        return cls(
            numeric=tuple(name for name, kind in features.items() if kind in ("integer", "numeric")),
            categorical=tuple(name for name, kind in features.items() if kind in ("category", "string")),
            log_transform=tuple(workload.get("preparation", {}).get("log_transform", ())),
            missing_indicators=tuple(workload.get("preparation", {}).get("missing_indicators", ())),
        )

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

    def pipeline(self) -> Pipeline:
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
        return Pipeline([("prepare", prepare), ("model", LinearRegression())])
