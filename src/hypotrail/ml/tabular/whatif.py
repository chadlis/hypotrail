"""Replay the Study's verified out-of-fold Development predictions."""

from collections.abc import Mapping, Sequence
import json
from pathlib import Path
import re

import numpy as np

from ...core import artifacts, canonical, evaluator, exposure, revisions, study_write, write_journal
from ...core import study as layout
from ...core.cite import fmt_number
from ...core.errors import IntegrityError, InvalidInputError
from ..partitions import DEV, PUBLIC_CHECK
from . import assess, development, diagnostics

_STAGE = "journey"


def _refuse_exposed(study: Path, field: str, identifiers) -> None:
    if any(set(identifiers).intersection(row.get(field, ())) for row in exposure.entries(study)):
        exposure.refuse_public_check(PUBLIC_CHECK, PUBLIC_CHECK)


def from_comparisons(
    study: Path, comparisons: Mapping[str, str], assessments: Mapping[str, str],
    journal: Sequence[Mapping],
) -> dict[str, dict]:
    """Open only the registered current Development Comparisons for the displayed pair."""
    wanted = set(comparisons.values())
    _refuse_exposed(study, "comparison_ids", wanted)
    written = {
        item["id"] for entry in journal if entry.get("phase") == write_journal.END and entry.get("outcome") == write_journal.COMPLETED
        for item in entry["written"] if item["kind"] == study_write.COMPARISON
    }
    admitted = wanted & written
    folder = study / layout.COMPARISONS_DIR
    records = {
        candidate.name: layout.read_record(study, f"{layout.COMPARISONS_DIR}/{candidate.name}/comparison.json")
        for candidate in folder.iterdir() if candidate.name in admitted and (candidate / "comparison.json").is_file()
    } if folder.is_dir() else {}
    if set(records) != wanted:
        raise InvalidInputError("COMPARISON_NOT_FOUND", "What if needs the registered development Comparisons.", stage=_STAGE)
    result = {}
    for name, identifier in comparisons.items():
        record = records[identifier]
        # Current comparison/1 stores partition provenance on its Assessments.
        exposure.refuse_public_check(PUBLIC_CHECK, record.get("partition"))
        control, candidate = assessments["mean_baseline"], assessments.get(name)
        roles = record["roles"]
        if (
            record.get("partition", DEV) != DEV or record.get("check_informed") or record["comparison_id"] != identifier
            or "tabular" not in record or record["comparability"]["status"] != "compatible"
            or (roles["control_assessment_id"], roles["candidate_assessment_id"]) != (control, candidate)
            or (record["left_assessment_id"], record["right_assessment_id"]) != (control, candidate)
            or record["tabular"]["models"]["control"]["configuration"] != "mean_baseline"
            or record["tabular"]["models"]["candidate"]["configuration"] != name
        ):
            raise InvalidInputError("OBSERVATIONS_INVALID", "What if needs Comparisons of the current development fits.", stage=_STAGE)
        result[name] = record
    return result


def comparison_summary(record: Mapping, *, reference: bool = False) -> dict:
    tabular = record["tabular"]
    model = tabular["models"]["control" if reference else "candidate"]
    return {
        "id": record["comparison_id"], "level": tabular["level"], "replicates": tabular["replicates"],
        "mae": {"point": model["mae"], **model["intervals"]["mae"]},
        "difference": None if reference else tabular["differences"]["mae"],
    }


_CONTENT = Path(__file__).with_name("journey")
# The model choice's draft templates and figures, ported from the old tool's content/drafts.yaml into texts.json.
_DRAFT_SLOTS = {"linear": "fit.linear", "mean_baseline": "fit.baseline"}
_FIGURE = re.compile(r"\{\{(\w+)\}\}")


def _content(kind: str) -> dict:
    return json.loads((_CONTENT / f"{kind}.json").read_bytes())


def _figure(view: Mapping, path: Sequence[str]):
    for key in path:
        view = view[key]
    return view


def draft(record: Mapping, name: str, unit: str) -> dict | None:
    """The old tool's draft of the model choice for `name`, filled from the registered Comparison of the linear model."""
    slot = _DRAFT_SLOTS.get(name)
    if slot is None:
        return None
    drafts = _content("texts")["data"]["yaml"]["drafts"]
    texts = drafts["drafts"]["model_choice"][slot]
    tabular = record["tabular"]
    # The Comparison laid out as the old result the figure paths read: the linear model against the mean.
    view = {
        "n": record["coverage"]["paired"],
        "models": {"fit.linear": {"mae": tabular["models"]["candidate"]["mae"]},
                   "fit.baseline": {"mae": tabular["models"]["control"]["mae"]}},
        "deltas": {"fit.linear": {"mae": tabular["differences"]["mae"]}},
    }
    figures = {key: fmt_number(_figure(view, spec["path"]), spec["fmt"])
               for key, spec in drafts["figures"]["model_choice"].items()}
    figures["rid8"] = record["comparison_id"][:8]

    def filled(template: str) -> str:
        return _FIGURE.sub(lambda match: figures[match.group(1)], template).replace("{unit}", unit)

    return {
        "proposable": True, "restatement": filled(texts["restatement_cv"]), "rationale": filled(texts["rationale"]),
        "note": _content("whatif")["data"]["note"],
    }


def period_groups(column: str, values: list, residuals: Mapping[str, np.ndarray], unit: str | None) -> dict:
    """The mean residual of each model by period band; a band under the small-count bound keeps its count only."""
    bands = diagnostics.period_bands(column, values, residuals, unit)
    for group in bands["groups"]:
        if group["small_count"]:
            del group["models"]
        else:
            group["models"] = {name: {"mean_residual": errors["mean_residual"]} for name, errors in group["models"].items()}
    return bands


# The old engine's number of largest errors shown per model (diagnostics.py MAX_EXAMPLES at 4ef4925).
_LARGEST = 5


def _written(value):
    """A cell as the old engine wrote it in the largest errors: None when missing, an integer without its decimal point."""
    return None if value is None or value != value else diagnostics.cell_text(value)


def _groups(study, spec, workload, digest, ids, observed, models, linear_config):
    declaration = canonical.loads(artifacts.read_verified(study, workload))
    columns = declaration["columns"]
    # The columns the linear fit used, as the diagnostics read them: a column the Study excluded has no residual group.
    feature_types = diagnostics.recorded_features(study, spec, declaration, linear_config)
    segments, numeric = diagnostics.residual_columns(feature_types)
    features = (segments + numeric)[:8]
    periods = [name for name, column in columns.items() if column["role"] == "time"]
    period = periods[0] if len(periods) == 1 else None
    read = features + [period] if period else features
    try:
        export = development.project(study, spec, declaration, expected_digest=digest)
        if set(export.ids) != set(ids):
            raise IntegrityError("DATA_INTEGRITY", "The replay and development groups use different rows.", stage=_STAGE)
        rows = export.cells(tuple(ids), tuple(read))
    except IntegrityError as error:
        if error.code == "DATA_MISSING":
            return None
        raise
    values = {name: [item[name] for item in rows] for name in read}
    target = np.asarray(observed, dtype=float)
    residuals = {}
    for model in models:
        predicted = np.asarray(model["predicted"], dtype=float)
        residual = residuals[model["configuration"]] = target - predicted
        by_feature = [diagnostics.residual_groups(name, values[name], residual, name in numeric) for name in features]
        for feature in by_feature:
            for group in feature["groups"]:
                if group["small_cell"]:
                    del group["mean_residual"]
                    del group["mae"]
        model["by_feature"] = by_feature
        shown = diagnostics.scatter(ids, target, predicted, np.argsort(predicted, kind="stable"))
        model["scatter"] = {
            "n_rows": shown["n_rows"], "n_shown": shown["n_shown"], "sampling": shown["sampling"],
            "points": [{"prediction": point["prediction"], "observed": point["observed"]} for point in shown["points"]],
        }
        model["largest"] = [{
            "row_key": ids[index], "observed": float(target[index]), "prediction": float(predicted[index]),
            "residual": float(residual[index]),
            "values": {name: _written(values[name][index]) for name in sorted(features)},
        } for index in np.argsort(-np.abs(residual), kind="stable")[:_LARGEST]]
    if period is None:
        return None
    # As the diagnostics read the period column: an integer column's values as integers.
    years = [int(value) if columns[period]["type"] == "integer" and value is not None else value for value in values[period]]
    return period_groups(period, years, residuals, columns[period].get("unit"))


def read(study: Path, assessments: Mapping[str, str], *, unit: str) -> dict | None:
    if not assessments:
        return None
    spec = layout.read_spec(study)
    evaluator.refuse_protected(spec, stage=_STAGE)
    workload = layout.tabular_workload_ref(spec)
    _refuse_exposed(study, "assessment_ids", assessments.values())
    admitted = []
    configs = {}
    digests = set()
    for name, identifier in assessments.items():
        assessment = layout.find_assessment(study, identifier)
        if assessment is None:
            raise InvalidInputError("ASSESSMENT_NOT_FOUND", "What if needs the registered development Assessments.", stage=_STAGE)
        if assessment.get("check_informed"):
            exposure.refuse_public_check(PUBLIC_CHECK, PUBLIC_CHECK)
        observation, manifest, references = assess.development_observation_record(
            study, spec, assessment["observation_set_id"], stage=_STAGE,
        )
        config = manifest["effective_config"]
        if (
            assessment["study_revision"] != revisions.identity(spec) or assessment["references_ref"] != references
            or manifest["technical_status"] != "completed" or manifest["operation"] != "execute"
            or manifest["effective_config_digest"] != canonical.digest(config)
            or (config.get("protocol") or {}).get("protocol_digest") != spec["protocol_digest"]
            or workload is None or workload not in manifest["input_refs"]
            or config.get("bounds") != {"fit_partition": DEV, "validation": "out_of_fold"}
            or (config.get("configuration") or {}).get("id") != name
            or observation["provenance"].get("configuration") != name
        ):
            raise InvalidInputError("OBSERVATIONS_INVALID", "What if needs Assessments of the current development fits.", stage=_STAGE)
        digest = (config.get("input_digests") or {}).get("dataset")
        digests.add(digest if isinstance(digest, str) else None)
        admitted.append((name, observation, references))
        configs[name] = config
    observed = ids = None
    models = []
    for name, observation, references in admitted:
        current_ids, current, predicted = assess.read_development_observations(study, observation, references, stage=_STAGE)
        if observed is not None and (observed != current or ids != current_ids):
            raise IntegrityError("DATA_INTEGRITY", "The development Assessments do not share the same targets.", stage=_STAGE)
        observed, ids = current, current_ids
        models.append({"configuration": name, "predicted": predicted})
    bands = None
    if len(digests) == 1 and (digest := next(iter(digests))) and "linear" in configs:
        bands = _groups(study, spec, workload, digest, ids, observed, models, configs["linear"])
    return {"partition": DEV, "unit": unit, "observed": observed, "models": models, "residuals_by": bands}
