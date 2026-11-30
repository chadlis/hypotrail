"""Build the declared linear preparation before fitting a development fold."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
import os
from pathlib import Path

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.model_selection import KFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from hypotrail.core import artifacts, canonical, decisions, explorations, revisions, write_journal
from hypotrail.core.errors import IntegrityError
from hypotrail.ml.tabular.development import PIN_ENV
from hypotrail.ml.tabular.exploration_records import preparation_evidence
from hypotrail.ml.tabular.fold_preparation import prepare_fold
from hypotrail.ml.tabular.journey import applied_uncertain_features, feature_availability, preprocessing_draft
from hypotrail.ml.tabular.study import SAMPLING_ROLE


RIDGE_ALPHA = {"ridge_stronger": 10.0, "ridge_weaker": 1.0}
RIDGE_GRID = (100.0, 10.0, 1.0, 0.1, 0.01)
INNER_FOLDS = 3
INNER_SEED = 20261020


def _preparation_problem() -> IntegrityError:
    return IntegrityError(
        "ARTIFACT_INTEGRITY", "The adopted preparation requires current verified development evidence.", stage="artifact",
    )


def _adopted_evidence(study: Path, spec: dict, decision: dict) -> tuple[tuple[tuple[str, dict], dict[str, tuple[str, dict]]], set[str]]:
    pick = decision["option_id"]
    if pick not in ("draft", "default"):
        raise ValueError("The Decision must name the drafted or default preparation.")
    pin = os.environ.get(PIN_ENV)
    cited = {identifier for identifier in decision["cited_ids"] if identifier.startswith("exploration-")}
    entries = write_journal.entries(study)
    purposes = {}
    for write in explorations.completed_writes(entries):
        if write.identifier not in cited:
            continue
        header = explorations.read_header(study, write, {spec["revision"]: spec})
        if header is None or not pin or header.metadata["development_sha256"] != pin:
            raise _preparation_problem()
        purposes[write.identifier] = header.metadata["analysis"], header.metadata["column"]
    if purposes.keys() != cited:
        raise _preparation_problem()
    columns = [column for analysis, column in purposes.values() if analysis == "distribution" and column is not None]
    if (
        list(purposes.values()).count(("quality", None)) != 1
        or len(purposes) != len(columns) + 1 or len(set(columns)) != len(columns)
    ):
        raise _preparation_problem()
    evidence = preparation_evidence(study, spec, entries, development_sha256=pin, distribution_columns=columns)
    if evidence is None:
        raise _preparation_problem()
    quality, distributions = evidence
    if {quality[0], *(record_id for record_id, _ in distributions.values())} != cited:
        raise _preparation_problem()
    return evidence, cited


def draft_from_verified_evidence(
    study: Path, spec: Mapping, workload: Mapping,
    evidence: tuple[tuple[str, Mapping], Mapping[str, tuple[str, Mapping]]], kept: Sequence[str],
) -> dict:
    """Build the preparation draft with the frozen column order and selected evidence."""
    quality, distributions = evidence
    sampling = next((entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == SAMPLING_ROLE), None)
    order = canonical.loads(artifacts.read_verified(study, sampling))["columns"] if sampling is not None else None
    return preprocessing_draft(workload, quality, distributions, kept_uncertain=kept, column_order=order)


@dataclass(frozen=True)
class Preparation:
    numeric: tuple[str, ...] = ()
    categorical: tuple[str, ...] = ()
    log_transform: tuple[str, ...] = ()
    missing_indicators: tuple[str, ...] = ()
    fold_preparation: dict | None = None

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
    def from_study(cls, study: Path, spec: dict, workload: Mapping, *, dropped_group: str | None = None) -> "Preparation":
        """Resolve the adopted inputs of this Study, with the Workload default before adoption."""
        def verify_current_explorations(identifiers):
            if not identifiers:
                return set()
            headers = explorations.citation_headers(study, identifiers, revisions.revision_specs(study))
            if headers.keys() != identifiers:
                return set()
            pin = os.environ.get(PIN_ENV)
            if not pin or any(
                header.metadata["study_revision"] != spec["revision"] or header.metadata["development_sha256"] != pin
                for header in headers.values()
            ):
                raise _preparation_problem()
            return {
                identifier for identifier, header in headers.items()
                if (body := explorations.verify_body(header)) is not None
                and explorations.structural_record(body) is not None
            }

        previous, chosen = decisions.latest_applicable(
            study, "journey:preprocessing", verify_explorations=verify_current_explorations,
        )
        if chosen is None and previous is not None and previous["revision"] == spec["revision"]:
            raise _preparation_problem()
        history = decisions.history(study, question_id="journey:feature_availability")
        selected = applied_uncertain_features(workload, history)
        declared = cls.from_workload(workload, dropped_group=dropped_group, kept_uncertain=selected)
        if chosen is not None:
            evidence, cited = _adopted_evidence(study, spec, chosen)
            draft = draft_from_verified_evidence(study, spec, workload, evidence, selected)
            return declared.with_adopted(draft, chosen["option_id"], cited)
        return declared

    def with_adopted(self, draft: Mapping, option_id: str, cited: set[str]) -> "Preparation":
        """Bind the selected draft or default to exactly the evidence it uses."""
        plan = draft["value"] if option_id == "draft" else draft["alternatives"][0]["value"]
        return replace(self, log_transform=(), fold_preparation={**plan, "cited_explorations": sorted(cited)})

    def manifest(self) -> dict:
        """Describe the effective inputs without adding a field to earlier preparation records."""
        declared = asdict(self)
        if self.fold_preparation is None:
            declared.pop("fold_preparation")
        return declared

    def fitting_rows(self, rows: Sequence[Mapping]) -> np.ndarray:
        """Keep chosen transformations with their eventual training split."""
        return self.inputs(rows) if self.fold_preparation is None else np.asarray(rows, dtype=object)

    def prepared_pair(self, training, evaluation) -> tuple["Preparation", np.ndarray, np.ndarray]:
        """Apply the adopted preparation once, learning only from these training rows."""
        if self.fold_preparation is None:
            return self, training, evaluation
        features = dict.fromkeys(self.numeric, "numeric")
        features.update(dict.fromkeys(self.categorical, "category"))
        train, validation, fitted = prepare_fold(
            training, evaluation, features, self.fold_preparation, special_missing=self.missing_indicators,
        )
        design = replace(self, numeric=(*self.numeric, *fitted["missing_indicators"]), log_transform=(), fold_preparation=None)
        return design, design.inputs(train), design.inputs(validation)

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
        design, fitted, pending = preparation.prepared_pair(train, evaluation)
        return design.pipeline(alpha).fit(fitted, observed).predict(pending)

    return choose_parameter(inputs, targets, RIDGE_GRID, predict)
