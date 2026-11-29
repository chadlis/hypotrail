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

    def __post_init__(self):
        columns = self.numeric + self.categorical
        if not columns or len(columns) != len(set(columns)):
            raise ValueError("Linear preparation requires distinct feature columns.")
        if not set(self.log_transform) <= set(self.numeric):
            raise ValueError("A log transform requires a numeric feature column.")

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
        )

    def inputs(self, rows: Sequence[Mapping[str, float | str | None]]) -> np.ndarray:
        """Convert normalized cells and apply transforms independent of the training fold."""
        columns = self.numeric + self.categorical
        inputs = np.empty((len(rows), len(columns)), dtype=object)
        for index, column in enumerate(self.numeric):
            values = np.array([row[column] for row in rows], dtype=float)
            if column in self.log_transform:
                values = np.sign(values) * np.log1p(np.abs(values))
            inputs[:, index] = values
        for index, column in enumerate(self.categorical, start=len(self.numeric)):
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
        numeric_count = len(self.numeric)
        prepare = ColumnTransformer([
            ("numeric", numeric, list(range(numeric_count))),
            ("categorical", categorical, list(range(numeric_count, numeric_count + len(self.categorical)))),
        ])
        return Pipeline([("prepare", prepare), ("model", LinearRegression())])
