"""Named text bindings for the tabular Study journey."""

from collections.abc import Callable, Mapping, Sequence
import json
from math import isfinite
import os
from pathlib import Path
from typing import Literal, NamedTuple, NotRequired, TypedDict

from ...core import artifacts, canonical, decisions, evaluator, explorations, journey as guide, requests, study_write, write_journal
from ...core.cite import CitedSegment, CitedValue, NamedValue, Segment, Unavailable, fill, fmt_number, parse_path
from ...core.errors import IntegrityError, InvalidInputError
from ..partitions import DEV, PUBLIC_CHECK
from . import models_records
from .development import PIN_ENV
from .final_opening import OpeningChoice, bind_opening_choice
from .exploration_records import (
    TARGET_LOOK_COUNT, TRAIN_EXPLORATIONS, current_split, development_look_evidence, journal_before_training,
    preparation_evidence, preparation_receipts_match, target_look_ids, target_looks, training_progress,
)
from .preparation_rules import EXTREME_TAIL_QUANTILE, EXTREME_TAIL_RATIO, MISSING_MIN_SHARE, SKEW_LOG_MIN
from .quality_fold import quality_fold_lines, quality_fold_parts
from .study import SAMPLING_ROLE, feature_availability_snapshot, feature_availability_source


_CONTENT = Path(__file__).with_suffix("")
_DISCOVER_DATA = "discover_data"
_PREDICTION_TIME = "prediction_time"
_AUTO_MPG_PREDICTION_MOMENT = "When technical characteristics are fixed, before measuring fuel efficiency"
_AUTO_MPG_DATA_SOURCE = {
    "dataset_id": "uci-auto-mpg-v1", "row_id": "source_line",
    "sha256": "48b830e11feee5572525f8f1691ddb9d38d3d7b7063edcd8fca672c2a5e17d8d",
}
_FEATURE_AVAILABILITY = "feature_availability"
_SPLIT = "split"
_ERROR_METRIC = "error_metric"
_SUCCESS_CRITERION = "success_criterion"
_STRUCTURAL_EDA = "structural_eda"
_STRUCTURAL_COLUMNS = ("horsepower",)
_PREPARATION = "preprocessing"
PREPARATION_QUALITY_PART = "preparation-quality"
QUALITY_PARTS = ("first", "second")
_TRAIN_EDA = "train_eda"
_MODELS = "models"
_MODEL_VARIANT = "model_variant"
_MODEL_CHOICE = "model_choice"
_TUNED_VARIANT_ID = 'variants:["ridge_nested_cv"]'
_MODEL_PICKER_IDS = ("fit.linear", "fit.variant", "fit.variant:2", "fit.variant:3", "fit.baseline")
_ModelDecisionStep = Literal["model_variant", "model_choice"]
_ModelProposal = tuple[models_records.ModelsEvidence, tuple[str, ...]]
_REVIEW_POSITIONS = {
    _FEATURE_AVAILABILITY: 3, _ERROR_METRIC: 5, _SUCCESS_CRITERION: 6, _PREPARATION: 8, _MODEL_VARIANT: 11,
}
_CRITERION_SHARES = (0.05, 0.1, 0.2)
_CRITERION_PICKER_IDS = tuple(str(share) for share in _CRITERION_SHARES)
# Typed value from the approved 04-split-pause.change capture, used only for receipt classification.
_LEGACY_SPLIT_RECEIPT = {"method": "temporal_folds", "folds": 5, "seed": 20261017}


class _DecisionEvidence(NamedTuple):
    sequence: int
    journal_digest: str
    citations: tuple[str, ...]


class _CriterionValue(TypedDict):
    metric: str
    min_share: float
    business_max_error: NotRequired[float]


class _CriterionCandidate(TypedDict):
    value: _CriterionValue
    per_1000: None
    text: str


class _CriterionAssessment(TypedDict):
    status: Literal["met", "not_met", "uncertain", "not_assessed"]
    result_id: str | None
    gain: float | None
    low: float | None
    high: float | None
    business_met: bool | None


class OpeningPreview(NamedTuple):
    """The proposed opening bound to a read sequence, without confirmation authority."""

    choice: OpeningChoice
    read_sequence: int
    snapshot_digest: str
    cited_ids: tuple[str, ...]
    question: str
    restatement: str
    sealed_rows: CitedValue


def _catalog(kind: str) -> dict:
    return json.loads((_CONTENT / f"{kind}.json").read_bytes())["data"]


def step_name(step: str) -> str:
    """Return the English name of a Track journey step."""
    return _catalog("texts")["python"]["companion"]["step_names"][step]


def _data_card(step: Mapping, card: Mapping, declaration: Mapping, data_copy: Mapping) -> dict:
    return {
        **{key: step[key] for key in ("step", "n", "name", "short", "moment", "state", "decision")},
        "picture": {
            "kind": "row_card",
            "caption": card["caption"]["en"].format(row_unit=data_copy["labels"]["not_stated"]),
            "more": card["more"]["en"],
            "illustrative": False,
            "data": {"columns": declaration["columns"], "target": declaration["target_column"]},
        },
        "prepares": card["prepares"]["en"],
        "questions": [],
        "no_chart": None,
        "limit": card["limit"]["en"],
        "next": card["next"]["en"],
    }


def argument_error(step: str, value: str | None, *, part: str) -> str | None:
    """Explain which explicit review or current-step selector is unavailable."""
    if step == _SUCCESS_CRITERION and part == "pause":
        if value is not None and value not in _CRITERION_PICKER_IDS:
            return "That value is unavailable for the success criterion"
        return None
    if step in ("current", _MODEL_CHOICE) and part == "pause" and value in _MODEL_PICKER_IDS:
        return None
    if step == "current" and part == "pause" and value in _CRITERION_PICKER_IDS:
        return None
    if step == _FEATURE_AVAILABILITY and part == "pause" and (value is None or value.startswith("keep:")):
        return None
    if step == _STRUCTURAL_EDA and part == "pause" and value is None:
        return None
    if step == _TRAIN_EDA and part == "pause" and value is None:
        return None
    if step == _ERROR_METRIC and part == "pause" and value in (None, "mae", "rmse"):
        return None
    if step == _PREPARATION and part == "pause" and value in (None, "draft", "default"):
        return None
    if step in ("current", _MODEL_VARIANT) and part == "pause" and value == _TUNED_VARIANT_ID:
        return None
    if step == _MODEL_VARIANT and part == "pause" and value is None:
        return None
    if step not in ("current", _DISCOVER_DATA):
        return "That step is unavailable in this journey"
    if value is not None:
        return "The data card has no choice value"
    return None


def declared_choice(pause: Mapping, option_id: str) -> dict | None:
    """Resolve the declared prediction moment or split from the current Decision pause."""
    if (
        pause["id"] not in (_PREDICTION_TIME, _SPLIT) or pause["kind"] != "decision"
        or option_id != "declared" or (pause.get("value") or {}).get("id") != option_id
    ):
        return None
    adopt = next((option for option in pause["options"] if option["id"] == "adopt"), None)
    if adopt is None:
        return None
    return {
        "question": pause["question"], "option": adopt["label"], "cited_ids": pause["cited_ids"], "option_id": option_id,
    }


def _steps_after_data_card(
    status: Mapping, content: Mapping, copy: Mapping, *, split_result: str | None = None, criterion_ready: bool = False,
    structural_results: Sequence[str] = (), preparation_ready: bool = False, training_results: Sequence[str] = (),
    model_results: Sequence[str] = (), variant_selection: Mapping | None = None,
    completed_final: models_records.CompletedFinal | None = None,
) -> dict:
    order = [
        {
            **entry,
            "name": copy["step_names"][entry["step"]],
            "short": copy["step_labels"][entry["step"]],
            "title": content["engine"][entry["step"]]["title"],
        }
        for entry in json.loads((_CONTENT / "step_order.json").read_bytes())
    ]
    completion = {
        entry["step"]: {"complete": entry["step"] in (_DISCOVER_DATA, _PREDICTION_TIME, _FEATURE_AVAILABILITY), "results": []}
        for entry in order
    }
    if split_result is not None:
        completion[_SPLIT] = {"complete": True, "results": [split_result]}
        completion[_ERROR_METRIC] = {"complete": True, "results": []}
    if criterion_ready:
        completion[_SUCCESS_CRITERION] = {"complete": True, "results": []}
    if structural_results:
        completion[_STRUCTURAL_EDA] = {"complete": True, "results": list(structural_results)}
    if preparation_ready:
        completion[_PREPARATION] = {"complete": True, "results": []}
    if training_results:
        completion[_TRAIN_EDA] = {"complete": len(training_results) == len(TRAIN_EXPLORATIONS), "results": list(training_results)}
    if model_results:
        completion[_MODELS] = {"complete": len(model_results) == 2, "results": list(model_results)}
    if variant_selection and variant_selection["adopted"]:
        fits = variant_selection["fits"]
        assessments = variant_selection.get("assessments", ())
        completion[_MODEL_VARIANT] = {
            "complete": len(assessments) == len(fits) == len(variant_selection["adopted"]),
            "results": [*(fit.attempt_id for fit in fits), *assessments],
        }
        if completion[_MODEL_VARIANT]["complete"]:
            completion[_MODEL_CHOICE]["complete"] = variant_selection.get("model_choice_active", False)
            completion[_MODEL_CHOICE]["results"] = list(variant_selection.get("comparisons", ()))
    if completed_final is not None:
        recorded, _ = guide.step_decisions(status["decisions"])
        opening = recorded.get("final_test")
        if opening is not None and opening["decision_id"] == completed_final.decision_id:
            # The opening is historical evidence even if its original Model choice is superseded.
            status = {**status, "decisions": [
                {**row, "applies": True} if row is opening else row for row in status["decisions"]
            ]}
            next(entry for entry in order if entry["step"] == "final_test")["depends_on"] = []
            completion["final_test"]["complete"] = True
            conclusion = recorded.get("conclusion")
            verified_conclusion = variant_selection.get("conclusion") if variant_selection else None
            completion["conclusion"] = {
                "complete": conclusion is not None and verified_conclusion is not None
                and conclusion["decision_id"] == verified_conclusion["decision_id"],
                "results": list(completed_final.citations),
            }
    return guide.steps(status, order, content["moments"], completion)


def _approved_split(spec: Mapping, declaration: Mapping) -> bool:
    return (
        spec["workload"] == "auto_mpg" and declaration["memberships"]["folds"] == 5
        and declaration.get("split_order_column") == "model_year"
    )


def _approved_error_metric(declaration: Mapping) -> bool:
    return declaration["target_unit"] == "mpg" and declaration["error_metrics"] == ["mae", "rmse"]


def _split_work(copy: Mapping) -> dict:
    return {
        "text": [{"text": copy["progress"]}],
        "commands": [{"command": "explore", "arguments": ["--analysis=split"]}],
    }


def _structural_work(copy: Mapping, start: int) -> dict:
    lines = (copy["quality"], copy["distribution"])
    commands = [
        {"command": "explore", "arguments": ["--analysis=quality"]},
        {"command": "explore", "arguments": ["--analysis=distribution", "--column=horsepower"]},
    ]
    return {
        "text": [{"text": "\n".join(lines[start:])}],
        "commands": commands[start:],
    }


def _training_work(copy: Mapping, start: int) -> dict:
    return {
        "text": [{"text": "\n".join(copy["progress"][start:])}],
        "commands": [
            {"command": "explore", "arguments": [f"--analysis={analysis}", *([f"--column={column}"] if column else [])]}
            for analysis, column in TRAIN_EXPLORATIONS[start:]
        ],
    }


def _models_work(
    copy: Mapping, question: str, commands: list[dict], activities=("fit.baseline", "fit.baseline", "fit.linear", "fit.linear"),
    *, question_template="question_answered_by_run",
) -> dict:
    lines = _scheduled_work_lines(copy, question, activities[-len(commands):], question_template)
    return {"text": [{"text": "\n".join(lines)}], "commands": commands}


def _scheduled_work_lines(copy: Mapping, question: str, activities: Sequence[str], question_template: str) -> list[str]:
    guide_copy = copy["guide"]
    detail = guide_copy[question_template].format(question=question)
    lines = []
    for activity in activities:
        lead = guide_copy["scheduled_activity"].format(activity=_guide_activity_words(activity, copy["audience"]), on="")
        lines.append(f"{lead} {detail}")
    return lines


def _variant_work_preview(work: dict, copy: Mapping, engine: Mapping, selection: Mapping) -> None:
    activities = ("fit.variant", "fit.variant:2", "fit.variant:3")[:len(selection["adopted"])]
    fits = activities[len(selection.get("fits", ())):]
    assessments = activities[len(selection.get("assessments", ())):]
    comparisons = ("evaluate.regression",) * (len(activities) + 1 - len(selection.get("comparisons", ())))
    lines = [
        *_scheduled_work_lines(copy, engine[_MODEL_VARIANT]["question"], (*fits, *assessments), "decision_after_run"),
        *_scheduled_work_lines(copy, engine["model_choice"]["question"], comparisons, "decision_after_run"),
    ]
    commands = ["run"] * len(fits) + ["assess"] * len(assessments) + ["compare"] * len(comparisons)
    work["text"] = [{"text": "\n".join(lines)}]
    pending = commands[len(work["commands"]):]
    if pending:
        work["deferred_commands"] = pending


def _training_resolver(summary: tuple[str, dict]):
    identifier, record = summary
    bindings = json.loads((_CONTENT / "slots.json").read_bytes())

    def resolve(kind, name, source):
        slot = bindings.get(name) if kind == "slot" and name == "eda.target_summary" else None
        if slot is None or slot["read"] != "explore" or (slot["partition"], slot["analysis"]) != (record["partition"], record["analysis"]):
            return Unavailable.MISSING
        path = slot["paths"].get(source)
        if path is None:
            return Unavailable.MISSING
        section, field = parse_path(path)
        value = record[section].get(field)
        if type(value) not in (int, float) or not isfinite(value):
            return Unavailable.MISSING
        return CitedValue(value, path, identifier)

    return resolve


def _framing_decision_state(study, spec, step, scoped_records, verified_ids, qualifies):
    question_id = f"journey:{step}"
    if scoped_records is None:
        latest, adopted = decisions.latest_applicable(study, question_id, verify_explorations=verified_ids.intersection)
        if adopted is None or adopted is not latest or not qualifies(adopted):
            return [], None
        row = {**adopted, "applies": True, "level": decisions.level(adopted)}
        return [row], row

    scoped = decisions.history_in_scope(scoped_records, question_id, spec["revision"], verified_ids=verified_ids)
    rows = [{**row, "applies": row["applies"] and qualifies(row)} for row in scoped]
    recorded, applying = guide.step_decisions(rows)
    adopted = applying.get(step)
    return rows, adopted if adopted is recorded.get(step) else None


def _training_decision_state(study, spec, journal, request, question, scoped_records):
    finished = next(
        index for index, entry in enumerate(journal, 1)
        if entry["request_id"] == request and entry.get("outcome") == write_journal.COMPLETED
    )

    def qualifies(record):
        return (
            finished < record["write_sequence"] < len(journal)
            and record["option_id"] == "continue" and record["question"] == question
            and record["option"] == "Let's continue" and record["cited_ids"] == [spec["revision"]]
            and (scoped_records is None or decisions.receipt_matches(journal, record))
        )

    return _framing_decision_state(study, spec, _TRAIN_EDA, scoped_records, set(), qualifies)


def _native_criterion_history(
    framing_history: Callable[[str], list[dict]], declaration: Mapping, sequence: int,
) -> tuple[list[dict], str | None, tuple[str, ...]]:
    if not _approved_error_metric(declaration):
        return [], None, ()
    measured = [row for row in framing_history(_ERROR_METRIC) if row["write_sequence"] <= sequence]
    latest, applicable = guide.step_decisions(measured)
    measure = applicable.get(_ERROR_METRIC)
    if measure is None or measure is not latest[_ERROR_METRIC] or measure["option_id"] not in declaration["error_metrics"]:
        return measured, None, ()
    criteria = [row for row in framing_history(_SUCCESS_CRITERION) if row["write_sequence"] <= sequence]
    latest, applicable = guide.step_decisions(criteria)
    criterion = applicable.get(_SUCCESS_CRITERION)
    offered = {criterion_id(choice["value"]) for choice in criterion_choices(declaration, measure["option_id"])}
    if (
        criterion is not None and criterion is latest[_SUCCESS_CRITERION] and criterion["option_id"] in offered
        and criterion["write_sequence"] > measure["write_sequence"]
        and tuple(declaration.get("preparation", {}).get("log_transform", ())) == _STRUCTURAL_COLUMNS
    ):
        return [*measured, *criteria], measure["option_id"], _STRUCTURAL_COLUMNS
    return [*measured, *criteria], measure["option_id"], ()


def _preparation_decision_state(study, spec, declaration, evidence, steps, journal, scoped_records, feature_history):
    quality, distributions = evidence
    current_ids = {quality[0], *(identifier for identifier, _ in distributions.values())}

    def qualifies(record):
        position = record["write_sequence"]
        if record["option_id"] not in ("draft", "default") or position > len(journal):
            return False
        if scoped_records is not None and (
            not decisions.receipt_matches(journal, record)
            or not preparation_receipts_match(journal[:position - 1], evidence)
        ):
            return False
        context, _ = _preparation_pause(
            study, spec, declaration, evidence, record["option_id"], feature_history=feature_history,
        )
        offered = guide.pause(steps, spec["revision"], context)
        return (
            offered["kind"] == "decision" and record["question"] == offered["question"]
            and record["option"] == offered["options"][0]["label"] and set(record["cited_ids"]) == set(offered["cited_ids"])
        )

    return _framing_decision_state(study, spec, _PREPARATION, scoped_records, current_ids, qualifies)


def read(
    study: Path, spec: Mapping, workload: Mapping, *, part: str, since: int | None, language: str,
    step: str = "current", value: str | None = None, marked_preparation: bool = False, training_execution: bool = False,
    quality_part: str | None = None, at_sequence: int | None = None,
    capture_models: Callable[[models_records.ModelsEvidence | models_records.VariantEvidence | models_records.ChoiceEvidence], None] | None = None,
    capture_model_proposal: Callable[[_ModelProposal], None] | None = None, model_decision_step: _ModelDecisionStep | None = None,
    model_preflight: bool = False, completed_final: models_records.CompletedFinal | None = None,
    final_conclusion: models_records.FinalSummary | None = None,
    capture_conclusion_option: Callable[[list[Segment]], None] | None = None,
    capture_opening_preview: Callable[[OpeningPreview], None] | None = None,
) -> dict:
    """Read the framing pause from the frozen declaration and the Study's Write journal.

    A caller supplying a verified completed opening must hold the same Study lock.
    A pause on that snapshot is available only for the current Conclusion.
    Reporting the criterion outcome requires the digest-verified opening summary.
    An opening preview also requires the Study lock and the exact sequence previously read.
    """
    if final_conclusion is not None and (
        completed_final is None or final_conclusion.opening != completed_final
        or part != "pause" or value not in (None, "adopt_model")
    ):
        raise _completed_path_unavailable()
    if capture_conclusion_option is not None and (final_conclusion is None or value != "adopt_model"):
        raise _completed_path_unavailable()
    if completed_final is not None or capture_opening_preview is not None:
        from ...core import study as layout

        actual = layout.read_owned_spec(study)
        evaluator.refuse_protected(actual, stage="journey")
        if actual != spec or actual["domain"] != "regression" or workload != layout.tabular_workload_ref(actual):
            if completed_final is not None:
                raise _completed_path_unavailable()
            raise study_write.invalid_arguments("The proposal requires the current Study and Workload.", study_write.JOURNEY)
    if capture_opening_preview is not None and (
        part != "pause" or step != "current" or value is not None or completed_final is not None
        or capture_models is not None or capture_model_proposal is not None or training_execution
        or type(at_sequence) is not int or at_sequence < 0
    ):
        raise study_write.invalid_arguments("Read the opening proposal at the current pause sequence.", study_write.JOURNEY)
    if completed_final is not None:
        if (
            part not in ("path", "pause") or step != "current"
            or (value is not None and (
                part != "pause" or (value not in ("keep_baseline", "inconclusive") and final_conclusion is None)
            ))
            or capture_models is not None or capture_model_proposal is not None or training_execution
        ):
            raise _completed_path_unavailable()
    if step == _MODEL_CHOICE and part == "pause" and value in _MODEL_PICKER_IDS:
        step = "current"
    quality_read = part == PREPARATION_QUALITY_PART
    owned_models = capture_model_proposal is not None
    owned_reads = owned_models or completed_final is not None or capture_opening_preview is not None
    model_selection_value = value if owned_models else None
    if owned_models:
        value = None  # Interpret the selection only at the matching current model pause.
    if quality_read and (at_sequence is None or quality_part not in QUALITY_PARTS):
        raise study_write.invalid_arguments("Select a Quality part and the pause sequence.", study_write.JOURNEY)
    requested_sequence = at_sequence if quality_read else since
    if owned_reads:
        journal = models_records.owned_journal(study)
        sequence = len(journal)
    else:
        sequence, journal = write_journal.since(study, requested_sequence or 0, include_previous=True)
    if quality_read:
        if at_sequence != sequence:
            raise write_journal.study_changed(at_sequence, sequence, journal[at_sequence:])
        if journal and journal[-1]["phase"] == write_journal.BEGIN:
            raise _quality_unavailable()
    if capture_opening_preview is not None:
        if at_sequence > sequence:
            raise write_journal.sequence_ahead(at_sequence, sequence)
        if at_sequence != sequence:
            raise write_journal.study_changed(at_sequence, sequence, journal[at_sequence:])
        owned_decisions = models_records.verified_decision_index(study, journal)
        if (
            (journal and journal[-1]["phase"] == write_journal.BEGIN)
            or any(row["question_id"] == "journey:final_test" for row in owned_decisions.values())
            or any(item["kind"] in (study_write.FREEZE, study_write.EXPOSURE)
                   for row in journal for item in row.get("written", ()))
        ):
            raise study_write.invalid_arguments("The final-test opening proposal is unavailable.", study_write.JOURNEY)
    opening = None
    final_state = "sealed"
    if completed_final is not None:
        if canonical.digest([spec["study_id"], journal]) != completed_final.snapshot_digest:
            raise _completed_path_unavailable()
        if since is not None and since > sequence:
            raise write_journal.sequence_ahead(since, sequence)
        owned_decisions = models_records.verified_decision_index(study, journal)
        verified_opening = owned_decisions.get(completed_final.decision_id)
        if verified_opening is None or verified_opening["question_id"] != "journey:final_test":
            raise _completed_path_unavailable()
        opening, = decisions.history_in_scope([verified_opening], "journey:final_test", spec["revision"])
    changes = [] if since is None else journal[since:]
    read_workload = models_records.read_owned_verified if owned_reads else artifacts.read_verified
    declaration = canonical.loads(read_workload(study, workload))
    content = _catalog("steps")
    copy = _catalog("texts")["python"]
    moment = content["moments"][0]
    order = [{
        "step": _DISCOVER_DATA,
        "name": copy["companion"]["step_names"][_DISCOVER_DATA],
        "short": copy["companion"]["step_labels"][_DISCOVER_DATA],
        "title": content["engine"][_DISCOVER_DATA]["title"],
        "moment": moment["id"],
        "decision": True,
        "depends_on": [],
    }]
    # Check preparation's active evidence before projecting unrelated historical citations.
    if step == _PREPARATION:
        pin = os.environ.get(PIN_ENV)
        framing = journal_before_training(study, spec, journal, development_sha256=pin) if pin and marked_preparation else journal
        context, templates = _preparation_review(study, spec, declaration, framing, value, marked_only=marked_preparation)
    # Current framing only authorizes the revision and its selected Exploration evidence.
    read_decisions = models_records.owned_decisions if owned_models else decisions.records
    if completed_final is not None or capture_opening_preview is not None:
        scoped_records = list(owned_decisions.values())
    else:
        scoped_records = read_decisions(study) if step == "current" else None

    def framing_history(framing_step):
        question_id = f"journey:{framing_step}"
        if scoped_records is None:
            return decisions.history(study, question_id=question_id)
        return decisions.history_in_scope(scoped_records, question_id, spec["revision"])

    first_decisions = framing_history(_DISCOVER_DATA)
    steps = guide.steps({"decisions": first_decisions}, order, [moment], {_DISCOVER_DATA: {"complete": True, "results": []}})
    criterion_measure = None
    structural_evidence = None
    structural_completed = None
    training_preparation = None
    training_results = ()
    training_summary = None
    feature_history = None
    model_selection = None
    model_results = ()
    model_commands = []
    native = step in ("current", _STRUCTURAL_EDA, _TRAIN_EDA)
    if native and steps["current"] is not None:
        steps = _steps_after_data_card({"decisions": first_decisions}, content, copy["companion"])
    elif native:
        prediction_decisions = framing_history(_PREDICTION_TIME)
        framing_decisions = [*first_decisions, *prediction_decisions]
        _, applicable = guide.step_decisions(prediction_decisions)
        if _PREDICTION_TIME in applicable:
            feature_history = framing_history(_FEATURE_AVAILABILITY)
            framing_decisions.extend(feature_history)
        steps = _steps_after_data_card({"decisions": framing_decisions}, content, copy["companion"])
        if steps["current"]["step"] == _SPLIT and _approved_split(spec, declaration):
            split_decisions = framing_history(_SPLIT)
            framing_decisions.extend(split_decisions)
            latest, applicable = guide.step_decisions(split_decisions)
            adopted = applicable.get(_SPLIT)
            if adopted is not None and adopted is latest[_SPLIT] and adopted["option_id"] == "declared":
                pin = os.environ.get(PIN_ENV)
                criterion_history, observed_measure, preparation_columns = _native_criterion_history(
                    framing_history, declaration, sequence,
                )
                framing = journal
                if not quality_read and pin and preparation_columns:
                    framing = journal_before_training(
                        study, spec, journal, development_sha256=pin, recorded_decisions=scoped_records,
                    )
                result = current_split(
                    study, spec, declaration, framing, development_sha256=pin, preparation_columns=preparation_columns,
                    selected_only=quality_read or owned_reads,
                ) if pin else None
                if result is not None:
                    framing_decisions.extend(criterion_history)
                    criterion_measure = observed_measure
                structural_results = []
                if result is not None and preparation_columns:
                    available = preparation_evidence(
                        study, spec, framing, development_sha256=pin,
                        distribution_columns=preparation_columns, marked_only=True, allow_partial=True,
                        selected_only=quality_read or owned_reads,
                    )
                    if available is not None:
                        quality, distributions = available
                        if len(distributions) == len(preparation_columns):
                            structural_evidence = available
                            structural_results = [quality[0], *(identifier for identifier, _ in distributions.values())]
                        else:
                            _, applicable = guide.step_decisions(criterion_history)
                            after_criterion = journal[applicable[_SUCCESS_CRITERION]["write_sequence"] + 1:]
                            if any(
                                write.identifier == quality[0] and write.reads_target is False
                                for write in explorations.completed_writes(after_criterion, require_exact_marks=True)
                            ):
                                structural_completed = 1
                steps = _steps_after_data_card(
                    {"decisions": framing_decisions}, content, copy["companion"],
                    split_result=result, criterion_ready=criterion_measure is not None,
                    structural_results=structural_results,
                )
                if result is None:
                    steps["current"]["work"] = _split_work(copy["split_work"])
                else:
                    if structural_results:
                        preparation_history, confirmed = _preparation_decision_state(
                            study, spec, declaration, structural_evidence, steps, journal, scoped_records, feature_history,
                        )
                        framing_decisions.extend(preparation_history)
                        if confirmed is not None:
                            if quality_read:
                                raise _quality_unavailable()
                            progress = training_progress(study, spec, journal, confirmed, development_sha256=pin)
                            training_results = progress.results
                            training_summary = progress.target_summary
                            if len(training_results) == len(TRAIN_EXPLORATIONS):
                                training_history, continued = _training_decision_state(
                                    study, spec, journal, progress.requests[-1], copy["training_work"]["read_question"], scoped_records,
                                )
                                framing_decisions.extend(training_history)
                                if continued is not None and step == "current":
                                    kept = applied_uncertain_features(declaration, feature_history or ())
                                    models = models_records.models_evidence(
                                        study, spec, declaration, journal, continued, preparation=confirmed,
                                        evidence=structural_evidence, kept_uncertain=kept, measure=criterion_measure,
                                        development_sha256=pin, owned_handles=owned_reads,
                                    )
                                    model_commands = models_records.pending_commands(models, continued, criterion_measure)
                                    if model_commands and capture_models is not None:
                                        capture_models(models)
                                    model_results = [item.assessment_id for item in models.progress if item and item.assessment_id]
                                    if not model_commands:
                                        model_selection = models_records.variant_selection(
                                            models, journal, recorded_decisions=scoped_records, owned_handles=owned_reads,
                                            completed_final=completed_final,
                                        )
                                        if model_selection:
                                            framing_decisions.extend(model_selection.get("decision_history", ()))
                                            if model_selection.get("model_choice"):
                                                framing_decisions.append(model_selection["model_choice"])
                                                if opening is not None:
                                                    framing_decisions.append(opening)
                                                    if model_selection.get("conclusion"):
                                                        framing_decisions.append(model_selection["conclusion"])
                                                    final_state = (
                                                        "opened" if model_selection["model_choice_active"]
                                                        and model_selection["model_choice"]["decision_id"] in opening["cited_ids"]
                                                        else "changed"
                                                    )
                        if preparation_history:
                            steps = _steps_after_data_card(
                                {"decisions": framing_decisions}, content, copy["companion"], split_result=result,
                                criterion_ready=True, structural_results=structural_results, preparation_ready=True,
                                training_results=training_results, model_results=model_results, variant_selection=model_selection,
                                completed_final=completed_final,
                            )
                        if confirmed is not None and len(training_results) < len(TRAIN_EXPLORATIONS):
                            start = 0 if training_execution else len(training_results)
                            steps["current"]["work"] = _training_work(copy["training_work"], start)
                            training_preparation = confirmed
                        elif model_commands and completed_final is None and part in ("pause", "all"):
                            steps["current"]["work"] = _models_work(copy, content["engine"][_MODELS]["question"], model_commands)
                        elif model_selection is not None:
                            companion = copy["companion"]
                            models_row = next(row for row in steps["list"] if row["step"] == _MODELS)
                            models_row["panel_line"] = [{"text": companion["lines"]["path_figure"].format(
                                step=models_row["name"], figure=companion["figure_labels"]["diagnostics"],
                            )}]
                            if completed_final is None and part in ("pause", "all"):
                                work = None
                                variant = models_records.pending_variant(models, model_selection)
                                pending = (
                                    (variant, models_records.variant_commands(variant)) if variant is not None
                                    else models_records.pending_variant_assessment(models, model_selection)
                                )
                                if pending is not None:
                                    variant, commands = pending
                                    if capture_models is not None:
                                        capture_models(variant)
                                    activities = ("fit.variant", "fit.variant:2", "fit.variant:3")[:len(variant.chosen)]
                                    work = _models_work(
                                        copy, content["engine"][_MODEL_VARIANT]["question"], commands, activities,
                                        question_template="decision_after_run",
                                    )
                                elif (choice := models_records.pending_choice(models, model_selection)) is not None:
                                    if capture_models is not None:
                                        capture_models(choice)
                                    work = _models_work(
                                        copy, content["engine"]["model_choice"]["question"], choice.commands,
                                        ("evaluate.regression",) * len(choice.commands),
                                        question_template="decision_after_run",
                                    )
                                if work is not None:
                                    _variant_work_preview(work, copy, content["engine"], model_selection)
                                    steps["current"]["work"] = work
                            variant_row = next(row for row in steps["list"] if row["step"] == _MODEL_VARIANT)
                            if variant_row["state"] == "done":
                                variant_row["panel_line"] = [{"text": companion["lines"]["path_figure"].format(
                                    step=variant_row["name"], figure=companion["figure_labels"]["variants"],
                                )}]
                    split = next(row for row in steps["list"] if row["step"] == _SPLIT)
                    split["panel_line"] = [{"text": copy["split_work"]["panel"]}]
                    if structural_results:
                        structural = next(row for row in steps["list"] if row["step"] == _STRUCTURAL_EDA)
                        structural["panel_line"] = [{"text": copy["structural_work"]["panel"]}]
                    elif preparation_columns and steps["current"]["step"] == _STRUCTURAL_EDA:
                        start = 0 if training_execution else structural_completed or 0
                        steps["current"]["work"] = _structural_work(copy["structural_work"], start)
            elif scoped_records is not None and split_decisions:
                steps = _steps_after_data_card({"decisions": framing_decisions}, content, copy["companion"])
    if completed_final is not None and not any(
        row["step"] == "final_test" and row["state"] == "done"
        and row["decision"]["decision_id"] == completed_final.decision_id
        for row in steps["list"]
    ):
        raise _completed_path_unavailable()
    current = steps["current"]
    if capture_opening_preview is not None and (current is None or current["step"] != "final_test"):
        raise study_write.invalid_arguments("The final-test opening proposal is unavailable.", study_write.JOURNEY)
    if step == "current" and value == _TUNED_VARIANT_ID and (
        not current or current["step"] != _MODEL_VARIANT or "work" in current
    ):
        raise study_write.invalid_arguments("That variant is unavailable at the current pause.", study_write.JOURNEY)
    if not owned_models and step == "current" and value in _MODEL_PICKER_IDS and (
        not current or current["step"] != _MODEL_CHOICE or "work" in current
    ):
        raise study_write.invalid_arguments("That model choice is unavailable at the current pause.", study_write.JOURNEY)
    if quality_read:
        if current is None or current["step"] != _PREPARATION or structural_evidence is None:
            raise _quality_unavailable()
        quality = _read_preparation_quality(
            study, spec, declaration, structural_evidence, sequence, quality_part, copy, feature_history=feature_history,
        )
        current_sequence, updates = write_journal.since(study, sequence)
        if current_sequence != sequence:
            raise write_journal.study_changed(sequence, current_sequence, updates)
        return quality
    look_count = None
    quality_locator = None
    cards_copy = _catalog("step_cards")["steps"]
    card_copy = cards_copy[_DISCOVER_DATA]
    glossary = _catalog("glossary")["terms"] if part in ("pause", "glossary", "all") else {}
    pause = None
    if completed_final is not None and part == "pause":
        if final_state != "opened" or current is None or current["step"] != "conclusion":
            raise _completed_path_unavailable()
        pickers = copy["pickers"]
        context: guide.PauseContext = {"cited_ids": list(completed_final.citations)}
        templates: guide.PauseTemplates = {}
        restatement: list[Segment] | None = None
        outcome = "not_assessed"
        if final_conclusion is not None:
            criterion_row = next(row for row in steps["list"] if row["step"] == _SUCCESS_CRITERION)
            criterion_decision = criterion_row["decision"]
            choice = final_conclusion.choice
            if (
                criterion_row["state"] != "done" or criterion_decision is None
                or criterion_decision["decision_id"] != choice.criterion_id or choice.criterion_id not in opening["cited_ids"]
                or model_selection["model_choice"]["decision_id"] != choice.choice_id
                or choice.revision != spec["revision"] or choice.option_id != opening["option_id"]
                or final_conclusion.comparison.get("comparison_id") != completed_final.citations[2]
            ):
                raise _completed_path_unavailable()
            criterion = applied_criterion(declaration, steps)
            assessment = criterion_assessment(
                criterion, final_conclusion.comparison, configuration=choice.configuration, final=True,
            )
            outcome = assessment["status"]
        if value is None:
            context["question"] = pickers["questions"]["conclusion"]
            context["choice_options"] = [
                {"id": identifier, "label": label} for identifier, label in pickers["verdicts"].items()
            ]
            templates["digest"] = [copy["guide"]["decision_summary"]["conclusion"]]
            if outcome != "not_assessed":
                templates["digest"].append(_criterion_status_sentence(copy, outcome, "final"))
        elif final_conclusion is None:
            restatement = [{"text": f'{pickers["verdicts"][value]}.'}]
        else:
            if model_selection["model_choice"]["option_id"] != "fit.linear":
                raise _completed_path_unavailable()
            workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
            rendered = _linear_conclusion_copy(
                declaration, workload_id, completed_final, criterion, assessment, final_conclusion.comparison,
            ) if criterion is not None else None
            if rendered is None:
                raise _completed_path_unavailable()
            restatement, option = rendered
            if capture_conclusion_option is not None:
                capture_conclusion_option(option)
        if restatement is not None:
            context["restatement"] = restatement
        pause = guide.enrich(guide.pause(steps, spec["revision"], context), templates, lambda *_: None)
        if restatement is not None:
            lead, _, tail = _guided_proposal("conclusion", "{restatement}", copy).partition("{restatement}")
            pause["value"] = {"id": value, "words": restatement}
            pause["proposal"] = [{"text": lead}, *restatement, {"text": tail}]
        pause["evidence"] = []
    elif step == _STRUCTURAL_EDA:
        if current and current["step"] == _STRUCTURAL_EDA and "work" in current:
            # The historical run has an action descriptor but waits for no answer.
            context = {"question": content["engine"][_STRUCTURAL_EDA]["question"]}
            pause = guide.enrich(guide.pause(steps, spec["revision"], context), {}, lambda *_: None)
    elif step == _TRAIN_EDA:
        if current and current["step"] == _TRAIN_EDA:
            approved = copy["training_work"]
            review = steps
            question = approved["run_question"]
            if len(training_results) == len(TRAIN_EXPLORATIONS):
                # The historical read records the pending Models position while the picker still answers Exploration.
                review = {
                    **steps, "current": {"step": _MODELS, "n": current["n"] + 1},
                    "list": [{**row, "state": "done"} if row["step"] == _TRAIN_EDA else row for row in steps["list"]],
                }
                question = approved["read_question"]
            pause = guide.enrich(guide.pause(review, spec["revision"], {"question": question}), {}, lambda *_: None)
    elif step in _REVIEW_POSITIONS:
        review = {**steps, "current": {"step": step, "n": _REVIEW_POSITIONS[step]}, "total": len(content["engine"])}
        if step == _SUCCESS_CRITERION:
            measure_history = decisions.history(study, question_id=f"journey:{_ERROR_METRIC}")
            _, applied = guide.step_decisions(measure_history)
            spoken = applied.get(_ERROR_METRIC)
            measure = error_measure(declaration, spoken["option_id"] if spoken is not None else None)
            context, templates = _criterion_pause(declaration, measure, value)
        elif step == _FEATURE_AVAILABILITY:
            context, templates = _feature_review(spec, declaration, value)
        elif step == _ERROR_METRIC:
            context, templates = _measure_review(declaration, value)
        elif step == _MODEL_VARIANT:
            context, templates = _variant_review(study, spec, declaration)
            if value is not None:
                context, templates = _selected_variant_offer(context, templates, value, copy)
        frame = guide.pause(review, spec["revision"], context)
        pause = guide.enrich(frame, templates, lambda *_: None)
        pause["evidence"] = []
    elif part in ("pause", "all") and (current is None or "work" not in current):
        resolver = lambda *_: None
        facts = None
        values = None
        if current is None or current["step"] == _DISCOVER_DATA:
            term = glossary["development_rows"]
            explanation = content["steps"][_DISCOVER_DATA]
            context = {"question": copy["pickers"]["questions"]["data_card"]}
            templates = {
                "explain": [term["term"], term["definition"], *(explanation[key] for key in ("context", "method", "interpretation"))],
                "then": {"text": card_copy["next"]["en"], "commands": []},
            }
        elif (
            current["step"] == _PREDICTION_TIME and spec["workload"] == "auto_mpg"
            and declaration["prediction_moment"] == _AUTO_MPG_PREDICTION_MOMENT
        ):
            approved = copy["prediction_time_pause"]
            term = glossary[_PREDICTION_TIME]
            explanation = content["steps"][_PREDICTION_TIME]
            if tutorial := declaration.get("tutorial_decision"):
                facts = {"decision": tutorial["value"]}
            context = {"restatement": approved["restatement"]}
            templates = {
                "proposal": approved["digest"],
                "value": {"id": "declared", "words": approved["restatement"]},
                "explain": [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(explanation[key] for key in ("context", "method", "interpretation", "consequence")),
                ],
                "then": {"text": cards_copy[_PREDICTION_TIME]["next"]["en"], "commands": []},
            }
        elif current["step"] == _FEATURE_AVAILABILITY:
            context, templates = _feature_review(spec, declaration)
            if "restatement" in context:
                approved = copy["feature_and_measure_proposals"]
                templates["digest"], values = _feature_digest(study, spec, declaration, copy["guide"])
                templates["proposal"] = _guided_proposal(_FEATURE_AVAILABILITY, context["restatement"], copy)
                templates["then"] = {"text": cards_copy[_FEATURE_AVAILABILITY]["next"]["en"], "commands": []}
                term = glossary[_FEATURE_AVAILABILITY]
                explanation = content["steps"][_FEATURE_AVAILABILITY]
                templates["explain"] = [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(explanation[key] for key in ("context", "method", "interpretation", "consequence")),
                ]
                if declaration["data_source"] == _AUTO_MPG_DATA_SOURCE:
                    facts = {"observation_unit": approved["feature_observation_unit"]}
        elif current["step"] == _SPLIT and _approved_split(spec, declaration):
            restatement = copy["split_pause"]["restatement"]
            guide_copy = copy["guide"]
            reasons = guide_copy["recommendation_reasons"]
            reason = guide_copy["recommendation"].format(reason=reasons["split"] + reasons["split_folds"])
            term = glossary["cross_validation"]
            explanation = content["steps"][_SPLIT]
            context = {"restatement": restatement}
            templates = {
                "digest": [
                    guide_copy["decision_summary"]["cv_with_count"], reason, guide_copy["data_card"]["sealed"],
                ],
                "value": {"id": "declared", "words": restatement},
                "proposal": _guided_proposal(_SPLIT, restatement, copy),
                "explain": [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(explanation[key] for key in ("context", "method", "consequence")),
                ],
            }
            workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
            counts = declaration["memberships"]
            # These are frozen declaration counts, available before the split or final test runs.
            values = {
                "development_rows": CitedValue(counts[DEV], f"memberships.{DEV}", workload_id, "int"),
                "folds": CitedValue(counts["folds"], "memberships.folds", workload_id, "int"),
                "sealed_rows": CitedValue(counts[PUBLIC_CHECK], f"memberships.{PUBLIC_CHECK}", workload_id, "int"),
            }
        elif current["step"] == _ERROR_METRIC and _approved_error_metric(declaration):
            context, templates = _measure_review(declaration, None)
            guide_copy = copy["guide"]
            reason = guide_copy["recommendation_reasons"][_ERROR_METRIC].format(unit=declaration["target_unit"])
            templates["digest"] = [guide_copy["recommendation"].format(reason=reason)]
            templates["proposal"] = _guided_proposal(_ERROR_METRIC, context["restatement"], copy)
        elif current["step"] == _SUCCESS_CRITERION and criterion_measure is not None:
            context, templates = _criterion_pause(declaration, criterion_measure, value)
            if value is None:
                templates = _criterion_picker_copy(declaration, criterion_measure, context["choice_options"], copy)
            else:
                templates["proposal"] = _guided_proposal(_SUCCESS_CRITERION, templates["value"]["words"], copy)
            templates["explain"] = _criterion_explanation(
                criterion_measure, content["steps"][_SUCCESS_CRITERION], glossary[_SUCCESS_CRITERION],
            )
        elif current["step"] == _PREPARATION and structural_evidence is not None:
            context, templates = _preparation_pause(
                study, spec, declaration, structural_evidence, None, include_digest=True, feature_history=feature_history,
            )
            if "restatement" in context:
                term = glossary["data_contingent_decision"]
                preparation = content["steps"][_PREPARATION]
                templates["proposal"] = _guided_proposal(_PREPARATION, context["restatement"], copy)
                templates["explain"] = [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(preparation[key] for key in ("context", "method", "interpretation", "consequence")),
                ]
                if digest := templates.get("digest"):
                    if "preparation_rules" in structural_evidence[0][1]["values"]:
                        quality_locator = {
                            "title": copy["preparation"]["quality_fold_title"],
                            "parts": list(QUALITY_PARTS),
                            "write_sequence": sequence,
                        }
                    look_ids = target_look_ids(study, journal)
                    look_count = len(look_ids)
                    if look_count == 0:
                        digest.append(copy["guide"]["decision_summary"]["preparation_without_target_look"])
                    else:
                        words = copy["preparation"]
                        digest.append(f'{words["target_looks"]} {words["look_explanation"]}')
                        evidence = development_look_evidence(study, journal, look_ids)
                        if isinstance(evidence, Unavailable):
                            values = {"looks": evidence}
                        else:
                            labels = [_guide_activity_words(activity, copy["audience"]) for activity in evidence.activities]
                            values = {
                                "looks": CitedValue(
                                    look_count, f"values.{TARGET_LOOK_COUNT}", evidence.latest_id, "compact_decimal2",
                                ),
                                "activities": _join_guide_words(labels),
                            }
        elif current["step"] == _TRAIN_EDA and len(training_results) == len(TRAIN_EXPLORATIONS):
            approved = copy["training_work"]
            explanation = content["steps"][_TRAIN_EDA]
            term = glossary["target_distribution"]
            example = term["cited_example"].replace("<unit>", declaration["target_unit"])
            target = declaration["target_column"]
            approved_target = (
                spec["workload"] == "auto_mpg" and target == "mpg" and declaration["target_unit"] == "mpg"
                and declaration["prediction_moment"] == _AUTO_MPG_PREDICTION_MOMENT
            )
            facts = {"target": approved["target_fact"] if approved_target else target}
            interpretation = approved["interpretation"] if approved_target else explanation["interpretation"]
            context = {"question": approved["read_question"]}
            templates = {
                "digest": [approved["read_digest"]], "panel_line": approved["panel"],
                "explain": [
                    f'**{term["term"]}**: {term["definition"]} {example}',
                    explanation["context"], explanation["method"], interpretation, explanation["consequence"],
                ],
            }
            resolver = _training_resolver(training_summary)
        elif current["step"] == _MODEL_CHOICE and model_decision_step == _MODEL_CHOICE and model_preflight:
            context = {"availability": "blocked"}
            if model_selection and len(model_selection.get("comparisons", ())) == 1 + len(model_selection["adopted"]):
                context = {
                    "question": copy["pickers"]["questions"][_MODEL_CHOICE],
                    "choice_options": _model_choice_options(model_selection["adopted"], copy),
                }
            templates = {}
        elif current["step"] == "model_choice" and model_selection and model_selection["adopted"]:
            token = models_records.VariantEvidence(
                models, model_selection["decision"], model_selection["adopted"], model_selection["fits"],
            )
            if owned_models:
                checked = None
                if model_decision_step == _MODEL_CHOICE:
                    checked = models_records.choice_selection_under_lock(token, criterion_for="linear")
            else:
                checked = models_records.choice_selection_evidence(token, criterion_for="linear")
            context, templates = {"availability": "blocked"}, {}
            if checked is not None:
                if owned_models:
                    capture_model_proposal((models, (spec["revision"], *model_selection["comparisons"])))
                    context, templates = _model_choice_picker(checked)
                    if model_selection_value in {item["id"] for item in context["choice_options"]}:
                        context, templates = _model_choice_picker(checked, model_selection_value)
                else:
                    context, templates = _model_choice_picker(checked, value)
                    templates["explain"], facts, resolver = _model_choice_explanation(checked, declaration, workload_id=spec["workload"])
        elif (
            current["step"] == "final_test" and model_selection and model_selection.get("model_choice_active")
            and declaration["final_test"]["opened_in_walk"] and declaration["memberships"][PUBLIC_CHECK] > 0
        ):
            choice = model_selection["model_choice"]
            context = {"availability": "blocked", "cited_ids": [choice["decision_id"]]}
            guide_copy = copy["guide"]
            summary = guide_copy["decision_summary"]
            reason = guide_copy["recommendation"].format(reason=guide_copy["recommendation_reasons"]["final_test"])
            templates = {"digest": [summary["final_test"], reason, summary["final_count"]]}
            workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
            sealed_rows = CitedValue(
                declaration["memberships"][PUBLIC_CHECK], f"memberships.{PUBLIC_CHECK}", workload_id, "int",
            )
            values = {"sealed_rows": sealed_rows}
            if capture_opening_preview is not None and choice["option_id"] == "fit.linear":
                latest, applicable = guide.step_decisions(framing_history(_SUCCESS_CRITERION))
                criterion = applicable.get(_SUCCESS_CRITERION)
                if criterion is not None and criterion is latest[_SUCCESS_CRITERION]:
                    bound = bind_opening_choice(
                        revision=spec["revision"], declaration=declaration, selection=model_selection,
                        criterion=criterion, value={"model": choice["option_id"], "rule": None},
                    )
                    if bound is not None:
                        restatement = (
                            'You open the final test once, for the linear model and the criterion fixed in advance; '
                            'its figures are the result, even a disappointing one, and any later change is labelled '
                            '"after the final test".'
                        )
                        question = f'{restatement}\n\n{copy["pickers"]["questions"]["adopt"]}'
                        capture_opening_preview(OpeningPreview(
                            bound, sequence, canonical.digest([spec["study_id"], journal]),
                            tuple(sorted([bound.revision, bound.choice_id, bound.criterion_id])),
                            question, restatement, sealed_rows,
                        ))
        elif current["step"] == _MODEL_VARIANT and model_selection is not None:
            if capture_model_proposal is not None:
                capture_model_proposal((models, (spec["revision"], *(item.assessment_id for item in models.progress))))
            recorded_questions = {
                row["question_id"] for row in scoped_records if row["revision"] == spec["revision"]
            }
            context, templates = _current_variant_pause(declaration, model_selection, recorded_questions, selected=value)
            if (
                model_decision_step == _MODEL_VARIANT and not model_preflight
                and model_selection_value == _TUNED_VARIANT_ID and context.get("choice_options")
            ):
                context, templates = _selected_variant_offer(context, templates, model_selection_value, copy)
        else:
            context = {"availability": "blocked"}
            templates = {}
        pause = guide.enrich(guide.pause(steps, spec["revision"], context), templates, resolver, facts=facts, values=values)
        if quality_locator is not None:
            pause["quality_fold"] = quality_locator
        pause["evidence"] = []
    cards = []
    if part in ("cards", "all"):
        cards.append(_data_card(steps["list"][0], card_copy, declaration, copy["data_card_text"]))
    return {
        "schema_version": "journey/1",
        "language": language,
        "write_sequence": sequence,
        "steps": steps,
        "pause": pause,
        **({"structural_completed": structural_completed} if training_execution and structural_completed else {}),
        **({"training_preparation": training_preparation} if training_execution and training_preparation else {}),
        "cards": {"schema_version": "step-cards/1", "current": current["n"] if current else None, "total": steps["total"], "steps": cards},
        "todo": [],
        "since": changes if part in ("path", "all") else [],
        "ledger": {"target_looks": target_looks(study, journal) if look_count is None else look_count, "lines": []},
        "deliverables": [],
        "pills": {
            "defensible": {"state": "pending", "points": []},
            "mode": "guided",
            "final_test": {
                "state": final_state, "rows": declaration["memberships"][PUBLIC_CHECK],
                "exposures": 0 if completed_final is None else 3,
            },
        },
        "glossary": glossary if part in ("glossary", "all") else {},
        "predictions": [],
        "whatif": None,
        "after": None,
    }


def opening_preview_under_lock(study: Path, read_sequence: int) -> OpeningPreview | None:
    """Read the preconfirmation proposal from owned metadata while holding the Study lock."""
    from ...core import study as layout

    spec = layout.read_owned_spec(study)
    evaluator.refuse_protected(spec, stage="journey")
    workload = layout.tabular_workload_ref(spec)
    if spec["domain"] != "regression" or workload is None:
        return None
    previews: list[OpeningPreview] = []
    read(
        study, spec, workload, part="pause", since=None, language="en", at_sequence=read_sequence,
        capture_opening_preview=previews.append,
    )
    return previews[0] if previews else None


def prepare_linear_conclusion_answer(
    study: Path, spec: Mapping, workload: Mapping, completed_final: models_records.CompletedFinal,
    final_conclusion: models_records.FinalSummary, *, words: Sequence[str],
) -> dict:
    """Prepare fields for an already relayed answer under the caller's Study lock."""
    texts = list(words) if isinstance(words, Sequence) and not isinstance(words, (str, bytes, bytearray)) else []
    if not texts or any(not isinstance(text, str) or not text for text in texts) or sum(map(len, texts)) > 16000:
        raise InvalidInputError(
            "ARGUMENTS_NOT_VALID", "Give the words relayed for the Conclusion.", stage="config",
        )

    option_copy: list[list[Segment]] = []
    pause = read(
        study, spec, workload, part="pause", since=None, language="en", value="adopt_model",
        completed_final=completed_final, final_conclusion=final_conclusion,
        capture_conclusion_option=option_copy.append,
    )["pause"]
    option, = option_copy
    return {
        "question": "".join(segment["text"] for segment in pause["question"]),
        "question_id": "journey:conclusion",
        "option": "".join(segment["text"] for segment in option),
        "option_id": pause["value"]["id"],
        "cited_ids": sorted(pause["cited_ids"]),
        "words": {"texts": texts, "channel": decisions.CHAT_RELAYED, "by": None, "authenticated": False},
    }


def _completed_path_unavailable() -> IntegrityError:
    return IntegrityError(
        "ARTIFACT_INTEGRITY", "The completed final opening could not be projected.", stage="journey",
    )


def models_handoff(
    study: Path, spec: Mapping, workload: Mapping,
) -> models_records.ModelsEvidence | models_records.VariantEvidence | models_records.ChoiceEvidence | None:
    """Bind the next Models writer to the same evidence that produces the current work plan."""
    captured = []
    read(study, spec, workload, part="pause", since=None, language="en", capture_models=captured.append)
    return captured[0] if captured else None


def _model_answer(pause: Mapping | None, option_id: str | None, step: _ModelDecisionStep) -> dict | None:
    """The selected answer offered by the current native model pause."""
    if not pause or pause["id"] != step or pause["kind"] != "decision":
        return None
    value = (pause.get("value") or {}).get("id")
    adopt = next((entry for entry in pause["options"] if entry["id"] == "adopt"), None)
    if not value or not adopt or option_id not in (None, value) or (step == _MODEL_CHOICE and value != option_id):
        return None
    return {"option_id": value, "question": pause["question"], "option": adopt["label"], "cited_ids": list(pause["cited_ids"])}


def record_model_decision(
    study, *, step: _ModelDecisionStep | Literal["success_criterion"], request_id, read_sequence, question, option, option_id,
    author, source, cited_ids, words, channel, by, review_step=None,
):
    """Bind the direct input to a current model proposal or an explicitly requested criterion review."""
    if (step == _SUCCESS_CRITERION or review_step is not None) and not (review_step == step == _SUCCESS_CRITERION):
        raise study_write.invalid_arguments("--review-step must name the reviewed success criterion", study_write.DECIDE)

    def prepare(_recorded, _pause=None):
        _, wanted = decisions.decision_input(
            study, question, option, author, source, cited_ids, f"journey:{step}", option_id,
            words, channel, by, owned_spec=True,
        )
        return wanted

    return _write_model_decision(study, request_id=request_id, read_sequence=read_sequence, prepare=prepare, step=step, selected=option_id)


def record_model_choice(study, *, step: _ModelDecisionStep, request_id, read_sequence, option, value, channel, words):
    """Bind a chat choice to the active proposal, or to the original Decision on replay."""
    if (
        channel not in (decisions.CHAT_CHOICE, decisions.CHAT_RELAYED) or bool(words) != (channel == decisions.CHAT_RELAYED)
        or not all(isinstance(text, str) and text for text in words) or sum(map(len, words)) > 16000
    ):
        raise study_write.invalid_arguments("Give the channel of the current model answer and its words.", study_write.DECIDE)

    def prepare(recorded, pause=None):
        if recorded is None:
            if pause is None:
                raise InvalidInputError("PAUSE_NOT_WAITING", "This pause is no longer waiting. Read the Study again.", stage="journey")
            answer = _model_answer(pause, value, step) if option == "adopt" else None
            if answer is None:
                guide.answer_option(pause, step, option, value)
                raise InvalidInputError("OPTION_NOT_OFFERED", "This pause does not offer that answer.", stage="journey")
        else:
            requires_value = step == _MODEL_CHOICE
            if value is None and step == _MODEL_VARIANT and recorded.get("option_id") == _TUNED_VARIANT_ID:
                # A fresh single-variant picker requires its value; an existing reconfirmation offers adoption directly.
                copy = _catalog("texts")["python"]
                requires_value = recorded["question"] == f'{copy["trials"]["tuned"]}\n\n{copy["pickers"]["questions"]["adopt"]}'
            if (
                option != "adopt" or recorded.get("question_id") != f"journey:{step}"
                or (requires_value and value is None)
                or value not in (None, recorded.get("option_id"))
            ):
                raise requests.conflict_between_decisions(request_id, recorded["decision_id"], ["option_id"])
            answer = {field: recorded[field] for field in ("question", "option", "option_id", "cited_ids")}
        return {
            **answer, "cited_ids": sorted(set(answer["cited_ids"])), "question_id": f"journey:{step}",
            "author": "human", "source": None,
            "words": {"texts": list(words) or [answer["option"]], "channel": channel, "by": None, "authenticated": False},
        }

    return _write_model_decision(
        study, request_id=request_id, read_sequence=read_sequence, prepare=prepare, chat=True,
        step=step, selected=value if option == "adopt" else None,
    )


def _write_model_decision(study, *, request_id: str, read_sequence: int, prepare, step, selected, chat=False) -> tuple[dict, bool]:
    """Write the current Track-owned Decision using its authenticated Development evidence."""
    from ...core import study as layout

    study = Path(study)
    if step not in (_MODEL_VARIANT, _MODEL_CHOICE) and (step != _SUCCESS_CRITERION or chat):
        raise study_write.invalid_arguments("--question-id must name the current journey step", study_write.DECIDE)
    study_write.check_arguments(study_write.DECIDE, read_sequence, request_id)
    if read_sequence is None:
        raise study_write.invalid_arguments("a decision is made on the write sequence its author read: --read-sequence is required", study_write.DECIDE)
    evaluator.refuse_protected(layout.read_owned_spec(study), stage=decisions.STAGE)
    if chat:
        def request_owner():
            return models_records.owned_request_owner(
                study, request_id, models_records.owned_journal(study), models_records.owned_decisions(study),
            )

        if request_owner() is None:
            try:
                _, pause, _ = _current_model_offer(study, step, selected, preflight=True)
                selected_model = (
                    (step == _MODEL_CHOICE or (step == _MODEL_VARIANT and selected == _TUNED_VARIANT_ID))
                    and pause and pause["id"] == step and pause["kind"] == "choice"
                    and any(option["id"] == selected for option in pause["options"])
                )
                if not selected_model:
                    prepare(None, pause)
            except (InvalidInputError, IntegrityError):
                # A concurrent Decision may be newer than the journal snapshot read for this proposal.
                if request_owner() is None:
                    raise
    with study_write.locked(
        study, study_write.DECIDE, request_id, read_sequence=read_sequence, evaluator_stage=decisions.STAGE, owned_spec=True,
    ) as write:
        return _record_model_locked(study, write, prepare, request_id, read_sequence, step, selected)


def _record_model_locked(study, write, prepare, request_id, read_sequence, step, selected):
    from ...core import study as layout

    entries = models_records.owned_journal(study)
    records = models_records.owned_decisions(study)
    recorded = models_records.owned_decision_claim(study, request_id, entries, records)
    if recorded is not None:
        return decisions.match_recorded_decision(prepare, request_id, recorded), True
    if read_sequence < len(entries):
        raise write_journal.study_changed(read_sequence, len(entries), entries[read_sequence:])
    write.require_current()
    spec, pause, evidence = _current_model_offer(study, step, selected, entries=entries)
    answer = _model_answer(pause, selected if step == _MODEL_CHOICE else None, step)
    wanted = prepare(None, pause)
    if not pause or pause["id"] != step:
        raise study_write.invalid_arguments("--question-id must name the current journey step", study_write.DECIDE)
    if pause["kind"] != "decision":
        raise study_write.invalid_arguments("--option-id must name a recordable option of the current journey pause", study_write.DECIDE)
    if (
        evidence is None or answer is None or wanted["question_id"] != f"journey:{step}"
        or any(wanted[field] != answer[field] for field in ("question", "option", "option_id"))
        or wanted["author"] not in decisions.AUTHORS
    ):
        raise study_write.invalid_arguments("The answer must match the current model proposal.", study_write.DECIDE)
    citations = evidence.citations
    if (
        None in citations or len(set(citations)) != len(citations) or wanted["cited_ids"] != sorted(citations)
        or answer["cited_ids"] != list(citations) or evidence.sequence != read_sequence
        or canonical.digest(entries) != evidence.journal_digest
    ):
        raise study_write.invalid_arguments("--artifact must cite the current journey proposal", study_write.DECIDE)
    record = decisions.decision_record(spec, wanted, request_id, read_sequence, len(entries) + 1)
    write.begin()
    position = layout.next_position(study, decisions.DECISIONS_DIR)
    identifier = record["decision_id"]
    artifacts.publish_record(study, f"{decisions.DECISIONS_DIR}/{position:06d}-{identifier}.json", record, role="decision")
    write.wrote(study_write.DECISION, identifier)
    return record, False


def _current_model_offer(study, step, selected, *, entries=None, preflight=False):
    from ...core import study as layout

    spec = layout.read_owned_spec(study)
    workload = layout.tabular_workload_ref(spec)
    bound = []
    if workload is None:
        raise study_write.invalid_arguments("--question-id must name the current journey step", study_write.DECIDE)
    if workload["path"] != "artifacts/workload.json" or workload["media_type"] != "application/json":
        raise study_write.invalid_arguments("The current model proposal requires the frozen Workload.", study_write.DECIDE)
    if step == _SUCCESS_CRITERION:
        declaration = canonical.loads(models_records.read_owned_verified(study, workload))
        records = list(models_records.verified_decision_index(study, entries).values())
        pause = _reviewed_criterion_offer(spec["revision"], declaration, records, selected)
        return spec, pause, _DecisionEvidence(len(entries), canonical.digest(entries), (spec["revision"],))
    view = read(
        study, spec, workload, part="pause", since=None, language="en", capture_model_proposal=bound.append,
        model_decision_step=step, value=selected, model_preflight=preflight,
    )
    evidence = None
    if len(bound) == 1:
        (models, citations), = bound
        evidence = _DecisionEvidence(models.sequence, models.journal_digest, citations)
    return spec, view["pause"], evidence


def _reviewed_criterion_offer(revision, declaration, records, selected):
    """Bind an explicit review to the latest adopted criterion and its original measure."""
    invalid = study_write.invalid_arguments("The review requires an adopted success criterion on the current error measure.", study_write.DECIDE)

    def latest(step):
        rows = decisions.history_in_scope(records, f"journey:{step}", revision)
        if not rows:
            raise invalid
        row = max(rows, key=lambda item: item["write_sequence"])
        if (
            not row["applies"] or row["cited_ids"] != [revision]
            or row["read_sequence"] not in (None, row["write_sequence"] - 1)
        ):
            raise invalid
        return row

    measure, criterion = latest(_ERROR_METRIC), latest(_SUCCESS_CRITERION)
    if measure["write_sequence"] >= criterion["write_sequence"] or measure["option_id"] not in declaration["error_metrics"]:
        raise invalid
    choices = {criterion_id(choice["value"]): choice["id"] for choice in criterion_choices(declaration, measure["option_id"])}
    if criterion["option_id"] not in choices or selected not in choices:
        raise invalid

    def proposal(step, context_and_templates):
        context, templates = context_and_templates
        review = {"current": {"step": step, "n": _REVIEW_POSITIONS[step]}, "list": [], "total": 14}
        return guide.enrich(guide.pause(review, revision, context), templates, lambda *_: None)

    original_measure = proposal(_ERROR_METRIC, _measure_review(declaration, measure["option_id"]))
    prior = proposal(_SUCCESS_CRITERION, _criterion_pause(declaration, measure["option_id"], choices[criterion["option_id"]]))
    for row, pause in ((measure, original_measure), (criterion, prior)):
        if row["question"] != pause["question"] or row["option"] != pause["options"][0]["label"]:
            raise invalid
    return proposal(_SUCCESS_CRITERION, _criterion_pause(declaration, measure["option_id"], choices[selected]))


def _feature_review(spec, workload, value: str | None = None) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    kept, uncertain = feature_availability(workload)
    if (
        spec["workload"] != "auto_mpg" or set(kept) != {"cylinders", "displacement", "horsepower", "weight", "origin"}
        or uncertain != ("acceleration",)
        or workload["prediction_moment"] != "When technical characteristics are fixed, before measuring fuel efficiency"
    ):
        return {"availability": "blocked"}, {}
    copy = _catalog("texts")["python"]
    default = feature_choice_id(workload, ())
    default_proposal = copy["feature_and_measure_proposals"][_FEATURE_AVAILABILITY]
    if value in (None, default):
        value, proposal = default, default_proposal
    elif value == feature_choice_id(workload, uncertain):
        known, _, _ = default_proposal.partition(";")
        limitation = copy["defensibility"]["limits"]["uncertain_features_included"].format(features=", ".join(uncertain))
        proposal = f"{known}. {limitation}"
    else:
        raise study_write.invalid_arguments("That value is unavailable for feature availability.", study_write.JOURNEY)
    return {"restatement": proposal}, {"value": {"id": value, "words": proposal}}


def _feature_digest(study, spec, declaration, guide_copy) -> tuple[list[str], dict[str, NamedValue]]:
    expected = feature_availability_snapshot(declaration)
    record_id = feature_availability_source(study, spec, expected)
    values: dict[str, NamedValue] = {"doubtful_columns": ", ".join(expected["doubtful_columns"][:8])}
    if record_id is not None:
        values.update({
            key: CitedValue(expected[key], key, record_id, "int")
            for key in ("available", "unavailable", "uncertain")
        })
    summary = guide_copy["decision_summary"]
    recommendation = guide_copy["recommendation"].format(reason=guide_copy["recommendation_reasons"][_FEATURE_AVAILABILITY])
    return [
        summary[_FEATURE_AVAILABILITY], recommendation, summary["availability_counts"],
        summary["doubtful_columns"],
    ], values


def _measure_review(workload, selected) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    if selected is not None and selected not in workload["error_metrics"]:
        return {"availability": "blocked"}, {}
    measure = error_measure(workload, selected)
    copy = _catalog("texts")["python"]
    term = copy["criterion"][f"{measure}_term"]
    proposal = copy["feature_and_measure_proposals"][_ERROR_METRIC].format(
        measure=term[0].lower() + term[1:], unit=workload["target_unit"],
    )
    return {"restatement": proposal}, {"value": {"id": measure, "words": proposal}}


def _preparation_review(
    study, spec, workload, journal, selected, *, marked_only=False,
) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    pin = os.environ.get(PIN_ENV)
    distribution_columns = workload.get("preparation", {}).get("log_transform", ())
    evidence = preparation_evidence(
        study, spec, journal, development_sha256=pin, distribution_columns=distribution_columns, marked_only=marked_only,
    ) if pin else None
    if evidence is None:
        return {"availability": "blocked"}, {}
    return _preparation_pause(study, spec, workload, evidence, selected)


def _preparation_draft(study, spec, workload, evidence, feature_history):
    quality, distributions = evidence
    sample = next((entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == SAMPLING_ROLE), None)
    order = canonical.loads(artifacts.read_verified(study, sample))["columns"] if sample is not None else None
    if feature_history is None:
        feature_history = decisions.history(study, question_id=f"journey:{_FEATURE_AVAILABILITY}")
    kept_uncertain = applied_uncertain_features(workload, feature_history)
    draft = preprocessing_draft(workload, quality, distributions, kept_uncertain=kept_uncertain, column_order=order)
    return draft, kept_uncertain


def _quality_unavailable() -> InvalidInputError:
    return InvalidInputError(
        "NO_PREPARATION_QUALITY", "The current Preparation pause has no Quality fold.", stage="journey",
    )


def _read_preparation_quality(study, spec, workload, evidence, sequence, part, copy, *, feature_history) -> dict:
    (identifier, record), _ = evidence
    profile = record["values"]
    if "preparation_rules" not in profile:
        raise _quality_unavailable()
    draft, kept_uncertain = _preparation_draft(study, spec, workload, evidence, feature_history)
    reasons = draft["reasons"]
    if len(reasons) != 1 or reasons[0]["rule"] != "signed_log":
        raise _quality_unavailable()
    kept, _ = feature_availability(workload, kept_uncertain=kept_uncertain)
    lines = quality_fold_lines(identifier, profile, draft, kept, copy["preparation"])
    first, second = quality_fold_parts(lines)
    return {
        "schema_version": "journey-preparation-quality/1",
        "write_sequence": sequence,
        "part": part,
        "title": copy["preparation"]["quality_fold_title"],
        "segments": first if part == "first" else second,
    }


def _preparation_pause(
    study, spec, workload, evidence, selected, *, include_digest: bool = False, feature_history=None,
) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    quality, distributions = evidence
    draft, _ = _preparation_draft(study, spec, workload, evidence, feature_history)
    copy = _catalog("texts")["python"]
    decision_id = selected or ("draft" if draft["drafted"] else "default")
    reasons = draft["reasons"]
    if decision_id == "default":
        proposal = draft["alternatives"][0]["why"]
    elif len(reasons) == 1 and reasons[0]["rule"] == "signed_log":
        proposal = copy["preparation"]["signed_log_proposal"].format(feature=reasons[0]["column"])
    else:
        return {"availability": "blocked"}, {}
    cited_ids = [quality[0], *(identifier for identifier, _ in distributions.values())]
    templates: guide.PauseTemplates = {"value": {"id": decision_id, "words": proposal}}
    if include_digest and decision_id == "draft":
        alternative, = draft["alternatives"]
        templates["comparison_option"] = copy["preparation"]["comparison_option"].format(
            label=alternative["label"], why=alternative["why"],
        )
        summary = copy["guide"]["decision_summary"]
        templates["digest"] = [
            summary["preprocessing"].format(training_population=summary["training_folds"]),
            copy["guide"]["recommendation"].format(**guide_recommendation_fields(draft)),
            copy["preparation"]["pipeline"].format(inactive=0, active=1),
        ]
    return {"restatement": proposal, "cited_ids": cited_ids}, templates


def _model_choice_options(variants: Sequence[str], copy: Mapping) -> list[guide.Choice]:
    trials = copy["trials"]
    picker = copy["pickers"]["model_variant"]
    models = copy["audience"]["model_words"]
    options = [{"id": "fit.linear", "label": models["fit.linear"].capitalize(), "recommended": False}]
    changes = {
        "ridge_nested_cv": trials["tuned"], "ridge_weaker": trials["regularisation"]["weak"],
        "ridge_stronger": trials["regularisation"]["strong"], **trials["family"],
    }
    for index, name in enumerate(variants):
        label = picker["single"] if len(variants) == 1 else picker["ordered"][index]
        change = (trials["drop_group"].format(group=name.removeprefix("drop_group:"))
                  if name.startswith("drop_group:") else changes[name])
        options.append({
            "id": "fit.variant" if index == 0 else f"fit.variant:{index + 1}",
            "label": picker["detail"].format(label=label, change=change), "recommended": False,
        })
    options.append({"id": "fit.baseline", "label": models["fit.baseline"].capitalize(), "recommended": False})
    return options


def _model_choice_picker(checked: Mapping, selected: str | None = None) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    """Present the checked candidates in their recorded order before asking for adoption."""
    copy = _catalog("texts")["python"]
    variants = [name for name in checked["configurations"] if name != "linear"]
    options = _model_choice_options(variants, copy)
    citations = list(checked["comparison_ids"])
    if selected is not None:
        restatement = None
        configuration = None
        for option, name in zip(options, ("linear", *variants, "mean_baseline"), strict=True):
            if option["id"] == selected:
                configuration = name
                restatement = copy["model_choice_proposals"].get(name, option["label"])
                break
        if configuration == "linear":
            assessment = checked["criterion"]["assessment"]
            if (checked["one_se"] or {}).get("pick") != "linear" or assessment["status"] != "met" or assessment["business_met"] is False:
                restatement = option["label"]
        if restatement is None:
            raise study_write.invalid_arguments("That model choice has no available proposal.", study_write.JOURNEY)
        return {"restatement": restatement, "cited_ids": citations}, {
            "value": {"id": selected, "words": restatement}, "proposal": _guided_proposal(_MODEL_CHOICE, restatement, copy),
        }
    guide_copy = copy["guide"]
    summary = guide_copy["decision_summary"]["model_choice"]
    status = checked["criterion"]["assessment"]["status"]
    if status != "not_assessed":
        summary = f'{summary} {_criterion_status_sentence(copy, status, "development")}'
    return {
        "question": copy["pickers"]["questions"]["model_choice"], "choice_options": options,
        "cited_ids": citations,
    }, {"digest": [summary]}


def _criterion_status_sentence(copy: Mapping, status: str, population: str) -> str:
    wording = copy["guide"]["criterion_status"]
    outcome = copy["legacy_zero_copy"]["uncertain"] if status == "uncertain" else wording[status]
    return wording["line"].format(status=outcome, population=wording[population])


def _model_choice_explanation(checked: Mapping, declaration: Mapping, *, workload_id: str):
    """Fill the frozen Step 12 explanation from the authenticated linear Comparison."""
    reference = checked["verified_comparison"]
    copy = _catalog("steps")["steps"]["model_choice"]
    concept = _catalog("glossary")["terms"][copy["concept"]]
    example = concept["cited_example"].replace("<unit>", declaration["target_unit"])
    templates = [f'**{concept["term"]}**: {concept["definition"]} {example}']
    intent = declaration["brief"]["objective"]
    if (
        workload_id == "auto_mpg" and declaration.get("data_source") == _AUTO_MPG_DATA_SOURCE
        and declaration["prediction_moment"] == _AUTO_MPG_PREDICTION_MOMENT
    ):
        intent = "Exercise: estimate a future model fuel efficiency from technical characteristics"
    if intent and not any(character in "{}" or character.isnumeric() for character in intent):
        templates.append(copy["context"])
    templates.extend(copy[key] for key in ("method", "interpretation", "consequence"))
    paths = {
        "models.[fit.linear].mae": "tabular.models.candidate.mae",
        "models.[fit.baseline].mae": "tabular.models.control.mae",
        "models.[fit.linear].mean_residual": "tabular.models.candidate.mean_residual",
        **{f"deltas.[fit.linear].mae.{key}": f"tabular.differences.mae.{key}" for key in ("point", "low", "high")},
    }

    def resolve(kind, name, source):
        path = paths.get(source) if (kind, name) == ("slot", "evaluate.regression") else None
        if path is None:
            return Unavailable.MISSING
        value = reference
        for key in parse_path(path):
            value = value[key]
        return CitedValue(value, path, reference["comparison_id"], "f2")

    return templates, {"intended_use": intent.removesuffix(".")}, resolve


def _linear_conclusion_copy(
    declaration: Mapping, workload_id: str, opening: models_records.CompletedFinal,
    criterion: _CriterionValue, assessment: _CriterionAssessment, comparison: Mapping,
) -> tuple[list[Segment], list[Segment]] | None:
    """Render the approved adoption proposal from already verified final evidence."""
    comparison_id = opening.citations[2]
    if (
        declaration.get("data_source") != _AUTO_MPG_DATA_SOURCE
        or declaration.get("target_column") != "mpg" or declaration.get("target_unit") != "mpg"
        or criterion["metric"] != "mae_reduction" or assessment["status"] != "met"
        or assessment["result_id"] != comparison_id or comparison.get("comparison_id") != comparison_id
    ):
        return None
    sealed = declaration["memberships"][PUBLIC_CHECK]
    tabular = comparison.get("tabular")
    if tabular is None:
        return None
    models = tabular["models"]
    candidate = models["candidate"]
    mae = candidate.get("mae")
    if (
        type(sealed) not in (int, float) or not isfinite(sealed) or sealed <= 0 or int(sealed) != sealed
        or models["control"]["configuration"] != "mean_baseline" or candidate["configuration"] != "linear"
        or type(mae) not in (int, float) or not isfinite(mae) or mae < 0
    ):
        return None

    values: dict[str, NamedValue] = {
        "sealed": CitedValue(sealed, f"memberships.{PUBLIC_CHECK}", workload_id, "int"),
        "mae": CitedValue(mae, "tabular.models.candidate.mae", comparison_id, "f2"),
    }
    # The restatement and option text come from the approved v2 Step 14 reproduction.
    restatement = (
        "You adopt the linear model: on the final test it is off by {mae} mpg on average "
        "and the criterion fixed in advance is met, with its limits."
    )
    option = (
        "On the {sealed} rows of the final test, set aside before any look, the linear model is off by {mae} mpg "
        "on average. The criterion fixed in advance is met. The study says nothing about cars more recent than "
        "these data, nor about why: weight is associated with fuel efficiency, nothing more."
    )

    def resolve(*_):
        return Unavailable.MISSING

    return fill(restatement, resolve, values=values), fill(option, resolve, values=values)


def _variant_review(study, spec, workload) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    from .variants import read_selection

    return _variant_proposal(workload, read_selection(study, spec, workload))


def _variant_proposal(workload: Mapping, read: Mapping) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    from .variants import variant_choice_id
    draft = read["draft"]
    if not draft:
        return {"availability": "blocked"}, {}
    copy = _catalog("texts")["python"]
    identifier = variant_choice_id(workload, draft)
    features = read["nonlinear_features"]
    cited_ids = list(read["cited_ids"])
    if draft == ("ridge_nested_cv", "ebm") and features:
        last = copy["trials"]["last_separator"]
        names = last.join((", ".join(features[:-1]), features[-1])) if len(features) > 1 else features[0]
        proposal = copy["trials"]["tuned_ebm_proposal"].format(features=names)
        return {"restatement": proposal, "cited_ids": cited_ids}, {"value": {"id": identifier, "words": proposal}}
    if draft != ("ridge_nested_cv",):
        return {"availability": "blocked"}, {}
    option = {"id": identifier, "label": copy["trials"]["tuned"], "value": draft, "recommended": True}
    return {"question": copy["pickers"]["questions"][_MODEL_VARIANT], "choice_options": [option], "cited_ids": cited_ids}, {}


def _variant_signal(flags: Sequence[Mapping], copy: Mapping[str, str]) -> str:
    """Render the diagnostic signals in the pinned draft's order."""
    parts = []
    for check, kind in (("nonlinearity", "shape_signal"), ("interaction", "interaction_signal")):
        features = [flag["feature"] for flag in flags if flag["check"] == check and flag.get("feature")][:3]
        if features:
            parts.append(copy[kind].format(features=_join_guide_words(features)))
    if any(flag["check"] == "calibration_slope" for flag in flags):
        parts.append(copy["calibration_signal"])
    return _join_guide_words(parts)


def _selected_variant_offer(context, templates, selected, copy):
    offered = next((item for item in context.get("choice_options", ()) if item["id"] == selected), None)
    if offered is None:
        raise study_write.invalid_arguments("That variant is unavailable at the current pause.", study_write.JOURNEY)
    # The pinned value_words for a single tuned variant is its picker label.
    words = offered["label"]
    return {"restatement": words, "cited_ids": context["cited_ids"]}, {
        **templates, "value": {"id": selected, "words": words}, "proposal": _guided_proposal(_MODEL_VARIANT, words, copy),
    }


def _current_variant_pause(
    workload: Mapping, read: Mapping, recorded_questions: set[str], *, selected: str | None = None,
) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    from .variants import variant_choice_id

    if selected is not None and (read["adopted"] or read["draft"] != ("ridge_nested_cv",)):
        raise study_write.invalid_arguments("That variant is unavailable at the current pause.", study_write.JOURNEY)
    if read["adopted"]:
        # The selection is recorded. The step still needs fit or Assessment receipts.
        return {"availability": "blocked", "cited_ids": [*read["cited_ids"], read["decision"]["decision_id"]]}, {}

    copy = _catalog("texts")["python"]
    if read["draft"] == ("ridge_nested_cv", "ebm"):
        preparation = copy["preparation"]
        signal = _variant_signal(read["diagnostic_flags"], preparation)
        if not signal:
            return {"availability": "blocked"}, {}
        identifier = variant_choice_id(workload, read["draft"])
        proposal = copy["trials"]["tuned_ebm_signal_proposal"].format(signal=signal)
        context = {"restatement": proposal, "cited_ids": list(read["cited_ids"])}
        templates = {
            "value": {"id": identifier, "words": proposal},
            "proposal": _guided_proposal(_MODEL_VARIANT, proposal, copy),
        }
        why = " ".join((
            preparation["ebm_recommendation"].format(signal=signal), preparation["family_summary"],
            copy["trials"]["advice"]["shortlist.try_nonlinear"],
        ))
    else:
        context, templates = _variant_proposal(workload, read)
        if context.get("availability") == "blocked":
            return context, templates
        identifier = context["choice_options"][0]["id"]
        why = copy["guide"]["recommendation_reasons"][_MODEL_VARIANT]
    recorded, applying = guide.step_decisions(read.get("decision_history", ()))
    previous = applying.get(_MODEL_VARIANT) or recorded.get(_MODEL_VARIANT)
    if previous and previous["option_id"] == identifier:
        if "restatement" not in context:
            context, templates = _selected_variant_offer(context, templates, identifier, copy)
        context["value_unchanged"] = True
        context["reconfirm_question"] = copy["pickers"]["questions"]["reconfirm"].format(
            **remedy_decision_fields(_MODEL_VARIANT, copy["audience"]),
        )
    if selected is not None:
        context, templates = _selected_variant_offer(context, templates, selected, copy)
    templates["digest"] = [copy["guide"]["decision_summary"][_MODEL_VARIANT]]
    templates["recommended"] = {"value_id": identifier, "why": why}

    audience = copy["audience"]
    pending = [
        _guide_decision_words(step, audience) for step in (_MODEL_VARIANT, "model_choice", "final_test", "conclusion")
        if f"journey:{step}" not in recorded_questions
    ]
    limits = []
    if pending:
        limits.append({
            "code": "unconfirmed_decisions", "text": audience["guide_status"]["unconfirmed"].format(decisions=_join_guide_words(pending)),
        })
    wording = copy["defensibility"]["limits"]
    limits.append({"code": "validation_is_not_independent", "text": wording["validation_is_not_independent"]})
    if workload.get("data_source") == _AUTO_MPG_DATA_SOURCE:
        limits.append({"code": "public_data_already_explored", "text": wording["public_data_already_explored"]})
    templates["limitations"] = limits
    return context, templates


def duplicate_counts(out: Mapping[str, int]) -> dict[str, int]:
    """Bind the duplicate row and group counts from a quality result."""
    return {"rows": out["n_rows"], "groups": out["n_groups"]}


def path_citable_headline(item: Mapping | None) -> tuple[Mapping, str] | None:
    """Select a current, verified record and keep its evidence identifier."""
    if item and item.get("current") and item.get("integrity") == "ok" and isinstance(item.get("values"), Mapping):
        return item["values"], item["result_id"]
    return None


def _headline_number(value: object, fmt: str = "auto") -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and (
        not isinstance(value, float) or isfinite(value)
    ):
        return fmt_number(value, fmt)
    return None


def path_quality_headline_fields(values: Mapping) -> dict[str, str] | None:
    """Bind the checked development count and duplicate count."""
    rows = _headline_number(values.get("n_rows"), "int")
    duplicates = _headline_number((values.get("duplicates") or {}).get("n_rows"), "int")
    return {"rows": rows, "duplicates": duplicates} if rows is not None and duplicates is not None else None


def path_target_headline_fields(values: Mapping) -> dict[str, str] | None:
    """Bind the recorded development target mean and its optional unit."""
    mean = _headline_number(values.get("mean"))
    unit = f' {values["unit"]}' if values.get("unit") else ""
    return {"value": f"{mean}{unit}"} if mean is not None else None


def path_model_headline_fields(values: Mapping, model: str | None, metric: str) -> dict[str, str] | None:
    """Bind the chosen model's MAE and the baseline MAE from the same evidence."""
    if not model or model == "fit.baseline":
        return None
    models = values.get("models") or {}
    chosen = _headline_number((models.get(model) or {}).get("mae"))
    baseline = _headline_number((models.get("fit.baseline") or {}).get("mae"))
    unit = f' {values["unit"]}' if values.get("unit") else ""
    if chosen is None or baseline is None:
        return None
    return {"metric": metric, "value": f"{chosen}{unit}", "baseline": f"{baseline}{unit}"}


def path_headline_line_fields(value: str | None, figures: str | None, separator: str) -> dict[str, str] | None:
    """Bind the headline with its opening capital and available recorded parts."""
    if value is None and figures is None:
        return None
    text = separator.join(part for part in (value, figures) if part)
    return {"text": text[:1].upper() + text[1:] if text[:1].islower() else text}


def path_quoted_decision_fields(value: str) -> dict[str, str]:
    """Bind a free-text Decision's words unchanged."""
    return {"value": value}


def guide_recommended_option_note(template: str, value: str, reason: str | None) -> str:
    """Join the recommendation and its optional rationale in the original order."""
    return " ".join(filter(None, (template.format(value=value), str(reason or "").strip())))


def development_row_count(value: object) -> int | None:
    """Choose the data-card count branch when the Study supplies an integer."""
    return value if isinstance(value, int) else None


def metric_claim_fields(
    statement: Mapping[str, str], metric: str, shown: str,
) -> dict[str, str]:
    """Bind the metric identifier, population wording, and formatted evidence."""
    return {
        "metric": metric,
        "population": statement.get("population", "the stated population"),
        "shown": shown,
    }


def comparison_claim_fields(
    statement: Mapping[str, str], shown: str,
) -> dict[str, str | None]:
    """Bind the reference model and formatted paired difference."""
    return {"reference_model": statement.get("reference_model"), "shown": shown}


def criterion_claim_fields(
    statement: Mapping[str, str], shown: str,
) -> dict[str, str]:
    """Bind the assessment status and formatted criterion evidence."""
    return {"status": statement.get("status", "undetermined"), "shown": shown}


def folds_aria_variant(sealed: str) -> str:
    return "with_sealed" if sealed else "without_sealed"


def summary_axis_variant(target: str, unit: str) -> str:
    return "with_unit" if unit and unit != target else "without_unit"


def trend_axis_variant(k: str) -> str:
    return "with_bins" if k else "without_bins"


def page_progress_variant(moment: str | None) -> str:
    """Choose the progress wording for an available phase label."""
    return "with_phase" if moment else "without_phase"


def page_since_count_variant(n: int) -> str:
    """Choose the singular wording for a single change."""
    return "one" if n == 1 and not isinstance(n, bool) else "several"


def page_journey_variant(looks: int | None, openings: int | None) -> str:
    """Choose the legacy path summary branches from the recorded counts."""
    look = "without_looks" if looks is None else "with_looks"
    opening = "without_openings" if openings is None else "opened_once" if openings == 1 else "not_opened"
    return f"{look}_{opening}"


def evidence_currency_variant(current: bool) -> str:
    return "current" if current else "stale"


def evidence_impact_variant(kept: str) -> str:
    return "with_kept" if kept else "without_kept"


def evidence_interval_title_variant(level: str | None) -> str:
    return "with_level" if level else "without_level"


def evidence_feature_count_variant(excluded: Sequence[str]) -> str:
    return "with_exclusions" if excluded else "without_exclusions"


def evidence_feature_count_fields(count: str, excluded: Sequence[str]) -> dict[str, str]:
    """Bind the formatted feature count and the ordered excluded columns."""
    return {"count": count, "excluded_features": ", ".join(excluded)}


def evidence_exposure_text(purpose: str, partition: str, rows: str, separator: str) -> str:
    """Join the available exposure labels in the display order."""
    return separator.join(filter(None, (purpose, partition, rows)))


def lesson_interval_conclusion_variant(low: int | float | None, high: int | float | None) -> str:
    """Select the chart's interval wording from its recorded bounds."""
    if not all(type(bound) in (int, float) and (not isinstance(bound, float) or isfinite(bound))
               for bound in (low, high)):
        return "none"
    if low > 0:
        return "above"
    return "below" if high < 0 else "across"


def final_evidence_opened_variant(time: str | None) -> str:
    """Select the opening line according to the displayed time."""
    return "with_time" if time else "without_time"


def sealed_final_test_variant(method: str | None) -> str:
    """Name the quantile method when the recorded metadata supplies it."""
    return "quantile_stratified" if method == "quantile_stratified" else "without_method"


def development_variant_description(kind: str | None, strength: str | None) -> str:
    """Choose the wording for the compared variant's declared kind and strength."""
    if kind == "regularisation":
        return "weaker_penalty" if strength == "weak" else "stronger_penalty"
    return "without_group" if kind == "drop_group" else "other"


def panel_variant_card_description(kind: str | None, strength: str | None) -> str:
    """Select the wording for the change explained on the variant card."""
    if kind == "tuned" or kind == "family":
        return kind
    return development_variant_description(kind, strength)


def sample_note_fields(sample_rows_in_words: str, discover_step: int) -> dict[str, str | int]:
    """Bind the displayed sample count and the position of its journey step."""
    return {"sample_rows_in_words": sample_rows_in_words, "discover_step": discover_step}


def automatic_review_fields(what: str, words: str) -> dict[str, str]:
    """Bind the decision label and recorded value wording."""
    return {"decision": what, "value": words}


def automatic_named_fields(named: str) -> dict[str, str]:
    """Bind a reviewed phrase naming the findings."""
    return {"names": named}


def automatic_availability_fields(kept: Sequence[str], named: Sequence[str]) -> dict[str, str]:
    """Bind the kept and excluded columns from an availability Decision."""
    return {"kept_columns": _join_guide_words(kept), "excluded_columns": _join_guide_words(named)}


def automatic_availability_reason_fields(c: str, s: str, reasons: Mapping[str, str]) -> dict[str, str]:
    """Bind a recorded exclusion and its English reason, with the status as fallback."""
    return {"column": c, "reason": reasons.get(s, s)}


def automatic_listed_fields(listed: Sequence[str]) -> dict[str, str]:
    """Bind the ordered descriptions of the compared configurations."""
    return {"comparisons": "; ".join(listed)}


def automatic_advice_fields(advice: str) -> dict[str, str]:
    """Bind the derived comparison advice."""
    return {"advice": advice}


def automatic_programme_fields(titles: Sequence[str]) -> dict[str, str]:
    """Bind the ordered titles of the automatic steps."""
    return {"steps": "; ".join(titles)}


def automatic_model_fields(name: str, rule: str) -> dict[str, str]:
    """Bind the model label and optional rule suffix."""
    return {"model": name, "rule": rule}


def automatic_reference_fields(base: tuple[str, str]) -> dict[str, str]:
    """Bind the formatted reference figure."""
    return {"reference_figure": base[1]}


def _automatic_model_label(label: str) -> str:
    first = label[:2]
    if len(first) != 2 or not first.isalpha() or not first.isupper():
        label = label[:1].lower() + label[1:]
    return label.replace(" · ", ", ")


def automatic_comparison_fields(m: Mapping[str, float], values: Mapping[str, str], label: str) -> dict[str, str]:
    """Bind the formatted comparison evidence and model label for one Configuration."""
    return {
        "mae": fmt_number(m["mae"], "f2"),
        "unit": f' {values["unit"]}' if values.get("unit") else "",
        "model": _automatic_model_label(label),
    }


def _guide_model_words(slot: str | None, audience: Mapping[str, Mapping[str, str]]) -> str:
    return audience["model_words"].get(str(slot), " ".join(str(slot).replace("fit.", "").split("_")))


def automatic_one_se_fields(one_se: Mapping[str, str], audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the model retained by the rule and the best model on average."""
    return {
        "picked_model": _guide_model_words(one_se["pick"], audience),
        "best_model": _guide_model_words(one_se.get("best"), audience),
    }


def automatic_one_se_variant(one_se: Mapping[str, str]) -> str:
    """Show a distinct best model when the selection record names one."""
    return "with_best" if one_se.get("best") and one_se["best"] != one_se["pick"] else "picked_only"


def automatic_best_fields(label: str, other: tuple[str, str]) -> dict[str, str]:
    """Bind the competing model label and formatted figure."""
    return {"model": _automatic_model_label(label), "figure": other[1]}


def automatic_next_review_fields(first: str) -> dict[str, str]:
    """Bind the first decision waiting for review."""
    return {"first_decision": first}


def automatic_next_fields(message: str) -> dict[str, str]:
    """Bind the next action's own wording."""
    return {"message": message}


def automatic_run_context_fields(payload: Mapping[str, object]) -> dict[str, object]:
    """Bind the recorded revision and selected Study label."""
    return {"revision": payload.get("revision"), "study": payload.get("study")}


def automatic_sealed_count_fields(final: Mapping[str, int]) -> dict[str, str]:
    """Bind the recorded size of the sealed Partition."""
    return {"sealed_rows": fmt_number(final["rows"], "int")}


def automatic_fold_range_fields(low: int, high: int) -> dict[str, str]:
    """Bind the smallest and largest recorded fold sizes."""
    return {"low_rows": fmt_number(low, "int"), "high_rows": fmt_number(high, "int")}


def automatic_split_count_fields(folds: int, kind: str, each: str, total: int, sealed: str) -> dict[str, str]:
    """Bind fold counts and wording from a recorded split."""
    return {
        "folds": fmt_number(folds, "int"),
        "method_suffix": f" {kind}" if kind else "",
        "rows_per_fold": each,
        "development_rows": fmt_number(total, "int"),
        "sealed_suffix": sealed,
    }


def _automatic_rows(count: int, copy: Mapping[str, str]) -> str:
    label = copy["row" if count == 1 else "rows"]
    return f'{fmt_number(count, "int")} {label}'


def automatic_missing_fields(
    with_missing: int, n: int, missing_cols: Sequence[str], copy: Mapping[str, str],
) -> dict[str, str]:
    """Bind the recorded missing-cell counts and affected columns."""
    return {
        "missing_rows": fmt_number(with_missing, "int"),
        "rows": _automatic_rows(n, copy),
        "columns": _join_guide_words(missing_cols),
    }


def automatic_quality_row_fields(count: int, copy: Mapping[str, str]) -> dict[str, str]:
    """Bind a structural quality count with its singular or plural label."""
    return {"rows": _automatic_rows(count, copy)}


def automatic_outside_fields(outside: int) -> dict[str, str]:
    """Bind the observed count outside the declared ranges."""
    return {"outside": fmt_number(outside, "int")}


def _automatic_flag_count(flags: Sequence[Mapping], copy: Mapping[str, str]) -> str:
    count = len(flags)
    label = copy["flag" if count == 1 else "flags"]
    return f'{fmt_number(count, "int")} {label}'


def automatic_diagnostic_fields(
    flags: Sequence[Mapping], parts: Sequence[str], copy: Mapping[str, str],
) -> dict[str, str]:
    """Bind the count of recorded diagnostic flags and their descriptions."""
    return {"count": _automatic_flag_count(flags, copy), "details": "; ".join(parts)}


def automatic_refusal_fields(stopped: str, audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the Decision that paused automatic mode."""
    return {"decision": _guide_decision_words(stopped, audience)}


def automatic_review_queue_fields(
    queue: Sequence[Mapping[str, str]], audience: Mapping[str, Mapping[str, str]],
) -> dict[str, str]:
    """Bind the count and labels of recorded Decisions awaiting review."""
    return {
        "count": fmt_number(len(queue), "int"),
        "decisions": _join_guide_words([_guide_decision_words(item.get("decision_id"), audience) for item in queue]),
    }


def automatic_run_count_fields(steps: Sequence[Mapping[str, str]]) -> dict[str, str]:
    """Bind counts derived from the recorded automatic run actions."""
    return {
        "decisions": fmt_number(sum(step.get("kind") == "await_user_words" for step in steps), "int"),
        "computations": fmt_number(sum(step.get("kind") == "run" for step in steps), "int"),
    }


def _k_folds(action: Mapping[str, object]) -> int | None:
    recommended = action.get("recommended")
    for value in (action.get("default_value"), recommended.get("value") if isinstance(recommended, Mapping) else None):
        folds = value.get("folds") if isinstance(value, Mapping) else None
        if isinstance(folds, int) and not isinstance(folds, bool) and folds > 1:
            return folds
    return None


def split_question_fields(action: Mapping[str, object]) -> dict[str, int | None]:
    """Bind the fold count in the proposed cross-validation question."""
    return {"folds": _k_folds(action)}


def question_follow_up_fields(junior_message: str) -> dict[str, str]:
    """Bind the original question that follows computation."""
    return {"question": junior_message}


def dropped_group_fields(variant: Mapping[str, str]) -> dict[str, str | None]:
    """Bind the group named in the variant's recorded options."""
    return {"group": variant.get("group")}


def eda_rare_category_variant(displayed_count: str) -> str:
    """Use the singular wording when the displayed count is one."""
    return "one" if displayed_count == "1" else "several"


def eda_request_question_variant(activity: str) -> str:
    """Choose the wording for a distribution or target mean request."""
    return "distribution" if activity == "eda.distribution" else "mean_by"


def _guide_decision_words(decision: str, audience: Mapping[str, Mapping[str, str]]) -> str:
    return (audience["decision_words"].get(decision) or audience["step_words"].get(decision)
            or " ".join(str(decision).split("_")))


def _join_guide_words(words: Sequence[str]) -> str:
    if len(words) < 2:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def guide_requires_fields(action: Mapping[str, Sequence[str]], audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the labels of Decisions still required for the current step."""
    return {"required_decisions": _join_guide_words([
        _guide_decision_words(decision, audience) for decision in action.get("requires") or []
    ])}


def guide_hold_fields(action: Mapping[str, str], audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the pending Decision and display wording of its recorded hold condition."""
    return {
        "decision": _guide_decision_words(action.get("decision"), audience),
        "condition": str(action.get("user_words") or "").strip(),
    }


def guide_interruption_fields(action: Mapping[str, str], audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the described activity from the interrupted action."""
    return {"activity": _guide_activity_words(action.get("activity"), audience)}


def guide_acknowledgement_fields(named: str) -> dict[str, str]:
    """Bind the named or unnamed interruption label to the acknowledgement."""
    return {"interruption": named}


def guide_limit_fields(item: Mapping[str, Sequence[str]], audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the Decisions listed on a recorded limit."""
    return {"decisions": _join_guide_words([
        _guide_decision_words(decision, audience) for decision in item.get("decisions") or []
    ])}


def guide_decision_reason_fields(
    decision: str, suffix: str, audience: Mapping[str, Mapping[str, str]],
) -> dict[str, str]:
    """Bind the upstream Decision label and the recorded remainder of its reason."""
    return {"decision": _guide_decision_words(decision, audience), "suffix": suffix}


def guide_reconfirmation_text(template: str, fields: Mapping[str, str]) -> str:
    """Apply the original sentence capitalization after binding the reason."""
    text = template.format_map(fields)
    return text[:1].upper() + text[1:]


def state_uncertain_feature_fields(availability: Mapping[str, str]) -> dict[str, str]:
    """Bind recorded uncertain features kept by the availability Decision."""
    return {"features": ", ".join(sorted(name for name, status in availability.items() if status == "uncertain_included"))}


def activity_label_fields(
    spec: Mapping[str, str], base: str, column: str, ordinals: Mapping[str, str],
) -> dict[str, str | None]:
    """Bind an activity label and the suffix named by its slot."""
    return {
        "label": spec.get("label", base),
        "ordinal": ordinals.get(column) if base == "fit.variant" else None,
        "column": column,
    }


def opening_configuration_fields(before: str, now: str) -> dict[str, str]:
    """Bind the confirmed and currently chosen Configuration names."""
    return {"confirmed_configuration": before, "current_configuration": now}


def opening_result_fields(words: str, why: Sequence[str], sealed: str) -> dict[str, str]:
    """Bind labels of outdated results, their reasons, and the sealed-state wording."""
    return {"results": words, "reasons": "; ".join(why), "sealed_notice": sealed}


def opening_reconfirmation_fields(
    again: Sequence[str], audience: Mapping[str, Mapping[str, str]],
) -> dict[str, str]:
    """Bind the ordered labels of Decisions that need reconfirmation."""
    return {"decisions": _join_guide_words([_guide_decision_words(decision, audience) for decision in again])}


def automatic_decision_fields(decision: str, audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the Decision label shown when an automatic value is recorded."""
    return {"decision": _guide_decision_words(decision, audience)}


def _guide_activity_words(activity: str | None, audience: Mapping[str, Mapping[str, str]]) -> str:
    base, separator, column = str(activity or "").partition(":")
    variants = audience["activity_variants"]
    if base == "fit.variant" and column in ("2", "3"):
        return variants[column]
    words = audience["activity_words"].get(base, variants["fallback"])
    return f"{words} ({column})" if separator and column else words


def companion_figure_fields(name: str, column: str) -> dict[str, str]:
    """Bind the displayed figure label and its column."""
    return {"figure": name, "column": column}


def companion_figure_label(slot: str, copy: Mapping) -> str:
    """Name an EDA card or the figure of a known activity."""
    activity, _, column = str(slot).partition(":")
    if activity.startswith("eda."):
        name = copy["eda_card_labels"].get(activity, activity)
        return copy["column_figure"].format_map(companion_figure_fields(name, column)) if column else name
    group = {"split": "split", "fit.variant": "variants", "final_test.evaluation": "final_test"}.get(activity)
    return copy["figure_labels"][group or ("diagnostics" if activity.startswith("diag.") else "models")]


def remedy_activity_fields(activity: str, audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the activity a prerequisite calls for."""
    return {"activity": _guide_activity_words(activity, audience)}


def remedy_decision_fields(decision: str, audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the Decision named in a prerequisite or proposal."""
    return {"decision": _guide_decision_words(decision, audience)}


def remedy_action_fields(goal_words: str, does: str, reason: str) -> dict[str, str]:
    """Bind a required activity and its reason before the planned action."""
    return {"goal": goal_words[:1].upper() + goal_words[1:], "action": does, "reason": reason}


def remedy_prompt_fields(goal_words: str, words: str, lead: str, out: Mapping[str, str]) -> dict[str, str]:
    """Bind a prerequisite Decision and the original question that follows it."""
    return {
        "goal": goal_words[:1].upper() + goal_words[1:],
        "decision": words,
        "lead": lead,
        "question": out["junior_message"],
        "initial_decision": words[:1].upper() + words[1:],
    }


def guide_proposal_fields(decision: str, label: str, audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the Decision and its recorded restatement to the proposal wording."""
    return {"decision": _guide_decision_words(decision, audience), "restatement": label}


def _guided_proposal(decision: str, restatement: str, copy: Mapping) -> str:
    guide_copy = copy["guide"]
    proposal = guide_copy["proposal"].format(**guide_proposal_fields(decision, restatement, copy["audience"]))
    return f'{proposal} {guide_copy["guided_proposal_tail"]}'


def guide_recommendation_fields(rec: Mapping[str, str]) -> dict[str, str]:
    """Bind the reason for the Track's recommendation."""
    return {"reason": rec["why"]}


def recommendation_fold_fields(value: Mapping[str, int]) -> dict[str, int]:
    """Bind the recorded fold count in the proposed split."""
    return {"folds": value["folds"]}


def recommendation_error_unit_fields(unit: str | None) -> dict[str, str]:
    """Bind the Workload unit used to explain the error measure."""
    return {"unit": unit or "the unit of the target"}


def recommendation_minimum_fields(value: Mapping[str, float | str]) -> dict[str, int]:
    """Present the proposed relative minimum as a whole percentage."""
    return {"minimum": round(100 * float(value["min_share"]))}


def guide_run_fields(activity: str | None, audience: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Bind the wording of the tabular activity scheduled before the next pause."""
    return {"activity": _guide_activity_words(activity, audience), "on": ""}


def guide_sealed_count_fields(holdout: int) -> dict[str, str]:
    """Bind the formatted size of the sealed Partition without reading its rows."""
    return {"sealed_rows": f"{holdout:,}"}


def data_drawer_partition_fields(final: Mapping[str, int]) -> dict[str, int | None]:
    """Bind the declared Partition count shown in the data drawer."""
    return {"sealed_rows": final.get("rows")}


def card_twins_fields(duplicates: Mapping[str, int]) -> dict[str, int | None]:
    """Bind the count of development rows sharing all feature values."""
    return {"rows": duplicates.get("identical_feature_rows")}


def card_group_fields(g: Mapping[str, int | str]) -> dict[str, int | str | None]:
    """Bind the structural counts for a declared grouping column."""
    return {"column": g["column"], "groups": g.get("groups"), "rows": g.get("rows_in_repeated_groups")}


def card_target_fields(target: Mapping[str, str], labels: Mapping[str, str]) -> dict[str, str]:
    """Bind the regression target and its declared description."""
    return {
        "target_label": labels["target"], "unit_label": labels["in"], "column": target["column"],
        "unit": target["unit"], "description": target["description"],
    }


def card_variable_fields(v: Mapping[str, str]) -> dict[str, str]:
    """Bind a variable from the declared card dictionary."""
    return {
        "name": v["name"], "type": v["type"], "role": v["role"],
        "unit_suffix": f', {v["unit"]}' if v["unit"] else "", "description": v["description"],
    }


def _card_english(node: Mapping, fallback: object) -> object:
    return (node.get("texts") or {}).get("en") or fallback


def card_observation_fields(unit: Mapping, labels: Mapping[str, str]) -> dict[str, object]:
    """Bind the declared observation unit or the legacy fallback wording."""
    return {"label": labels["one_row"], "observation": _card_english(unit, unit.get("value")) or labels["not_stated"]}


def card_development_fields(dev: Mapping[str, int]) -> dict[str, int]:
    """Bind the development Partition and dictionary sizes."""
    return {"rows": dev["rows"], "columns": dev["columns"]}


def card_dictionary_group_fields(g: Mapping) -> dict[str, object]:
    """Bind the declared title of a group of variables."""
    return {"group": _card_english(g, g["group"])}


def card_availability_fields(a: Mapping, labels: Mapping[str, str]) -> dict[str, object]:
    """Bind the Workload's availability statement and its provenance."""
    return {"label": labels["availability"], "value": a["value"], "status": a["status"],
            "source": _card_english(a, a["source"])}


def card_special_fields(s: Mapping, labels: Mapping[str, str]) -> dict[str, object]:
    """Bind a declared special value and its measured development count."""
    return {"label": labels["special"], "value": s["value"], "meaning": _card_english(s, s["meaning"]),
            "rows": s["n_rows"], "rows_label": labels["rows"]}


def card_statistics_fields(v: Mapping) -> dict[str, object]:
    """Bind the column's recorded development counts and examples."""
    return {"missing": v["n_missing"], "distinct": v["n_distinct"],
            "examples": ", ".join(repr(x) for x in v["examples"])}


def card_sample_caption_variant(rows: Mapping) -> str:
    """Select the caption matching the recorded target visibility."""
    if rows.get("target_shown"):
        return "first"
    return "withheld" if (rows.get("exposure") or {}).get("withheld") else "hidden"


def card_sample_caption_fields(rows: Mapping) -> dict[str, object]:
    """Bind the size and seed of the recorded development sample."""
    return {"n": rows["n_rows"], "seed": rows.get("seed")}


def card_sample_header(columns: Sequence[str], row_label: str, separator: str) -> str:
    """Join the recorded sample columns in display order."""
    return separator.join([row_label, *columns])


def card_sample_row(row: Mapping, columns: Sequence[str], separator: str) -> str:
    """Format a supplied development sample row in the recorded column order."""
    return separator.join([row["row_key"], *(str(row["values"][column]) for column in columns)])


def guide_prediction_time_fields(fact: Mapping[str, str]) -> dict[str, str]:
    """Bind the prediction time stated by the Workload."""
    return {"prediction_time": fact["value"]}


def guide_availability_fields(draft: Mapping[str, str]) -> dict[str, str | int]:
    """Bind the availability counts and first eight doubtful columns of a draft."""
    return {
        "available": sum(value == "available_at_prediction" for value in draft.values()),
        "unavailable": sum(value == "not_available" for value in draft.values()),
        "uncertain": sum(value == "uncertain_excluded" for value in draft.values()),
        "doubtful_columns": ", ".join(sorted(column for column, value in draft.items()
                                             if value == "uncertain_excluded")[:8]),
    }


def guide_cv_fields(dev: int | None, folds: int) -> dict[str, str | int | None]:
    """Bind the proposed fold count and the development size when known."""
    return {"development_rows": f"{dev:,}" if isinstance(dev, int) else None, "folds": folds}


def guide_preprocessing_fields(where: str) -> dict[str, str]:
    """Bind the population used to learn preparation parameters."""
    return {"training_population": where}


def guide_variant_count_fields(trials: int) -> dict[str, int]:
    """Bind the count of recorded comparisons of configurations."""
    return {"trials": trials}


def guide_model_variant_fields(head: str, change: str) -> dict[str, str]:
    """Bind the variant's label and the description of its recorded change."""
    return {"label": head, "change": change}


def guide_target_fields(target: str, unit: str | None) -> dict[str, str]:
    """Bind the target and optional unit from the Workload."""
    return {"target": target, "target_suffix": f" ({unit})" if unit else ""}


def guide_criterion_status_fields(words: str, where: str) -> dict[str, str]:
    """Bind the recorded criterion status with its evaluation population."""
    return {"status": words, "population": where}


def report_model_fields(model_label: str) -> dict[str, str]:
    """Bind the report's displayed model name before HTML escaping."""
    return {"model": model_label}


def report_citation_fields(result_id: str, path: str) -> dict[str, str]:
    """Bind a citation's full locator and its display identifier."""
    return {"result_id": result_id, "short_id": result_id[:12], "path": path}


def report_document_title_fields(labels: Mapping[str, str], workload_id: str) -> dict[str, str]:
    """Bind the report title and identifier of its Workload."""
    return {"title": labels["title"], "workload_id": workload_id}


def report_trial_budget_fields(
    label: str, description: str, budget: Mapping[str, int],
) -> dict[str, str | int | None]:
    """Bind the label and counts from a recorded variant budget."""
    return {"label": label, "description": description, "used": budget.get("used"), "maximum": budget.get("max")}


def report_trial_feature_flag_fields(
    label: str, check: Mapping[str, str], p_value: str,
) -> dict[str, str]:
    """Bind a diagnostic label, feature name, and formatted evidence."""
    return {"label": label, "feature": check.get("feature", ""), "p_value": p_value}


def report_trial_calibration_flag_fields(label: str, slope: str) -> dict[str, str]:
    """Bind a calibration flag label and formatted evidence."""
    return {"label": label, "slope": slope}


def report_trial_pick_fields(
    rule_label: str, pick_label: str, picked_configuration: str, best_label: str,
    best_configuration: str, rule_text: str, one_se_source: Sequence[Segment],
) -> dict[str, str | Sequence[Segment]]:
    """Bind the selected configurations and the rule's cited source."""
    return {
        "rule_label": rule_label,
        "pick_label": pick_label,
        "picked_configuration": picked_configuration,
        "best_label": best_label,
        "best_configuration": best_configuration,
        "rule_text": rule_text,
        "one_se_source": one_se_source,
    }


def report_trial_optimism_fields(
    optimism_label: str, estimate: CitedSegment, optimism_text: str, optimism_source: Sequence[Segment],
) -> dict[str, str | CitedSegment | Sequence[Segment]]:
    """Bind the cited estimate and its separate methodological source."""
    return {
        "optimism_label": optimism_label,
        "estimate": estimate,
        "optimism_text": optimism_text,
        "optimism_source": optimism_source,
    }


def report_trial_exclusion_fields(excluded_label: str, family: Mapping[str, str]) -> dict[str, str]:
    """Bind the explanation for excluding a family from the shortlist."""
    return {"excluded_label": excluded_label, "excluded_reason": family.get("excluded_reason") or ""}


def variant_contingency_fields(
    families: Sequence[str], flags: Sequence[Mapping[str, object]],
) -> dict[str, str]:
    """Bind the proposed families and recorded diagnostic flags."""
    return {
        "families": ", ".join(families),
        "flags": ", ".join(f"{f.get('check')} ({f.get('feature') or 'all rows'})" for f in flags),
    }


def feature_availability(
    workload: Mapping, *, kept_uncertain: Sequence[str] = (), column_order: Sequence[str] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return kept features in the verified source order, or the frozen declaration's order."""
    target = workload["target_column"]
    declared = workload["columns"]
    order = tuple(declared) if column_order is None else tuple(column_order)
    if column_order is not None and (
        isinstance(column_order, str) or len(order) != len(declared)
        or not all(isinstance(name, str) for name in order) or set(order) != declared.keys()
    ):
        raise ValueError("The source order must contain each declared column exactly once.")
    columns = {
        name: declared[name]["availability"]["value"]
        for name in order if name != target and declared[name]["role"] == "feature"
    }
    uncertain = tuple(
        name for name in workload.get("uncertain_columns", ()) if columns.get(name) in ("uncertain", "unknown")
    )
    selected = set(kept_uncertain)
    if not selected.issubset(uncertain):
        raise ValueError("Only a declared uncertain feature can be added to the available features.")
    kept = tuple(name for name, status in columns.items() if status == "available_at_prediction" or name in selected)
    return kept, uncertain


def feature_choice_id(workload: Mapping, kept_uncertain: Sequence[str]) -> str:
    """Encode the chosen subset of the declared uncertain features."""
    _, uncertain = feature_availability(workload, kept_uncertain=kept_uncertain)
    selected = [name for name in uncertain if name in kept_uncertain]
    return f'keep:{canonical.dumps(selected).decode("utf-8")}'


def applied_uncertain_features(workload: Mapping, history: Sequence[dict]) -> tuple[str, ...]:
    """Read the current uncertain-feature subset from the applicable Decision."""
    _, applicable = guide.step_decisions(history)
    choice = applicable.get("feature_availability")
    if choice is None:
        return ()
    option_id = choice["option_id"]
    error = "The Decision must name a declared uncertain feature selection."
    if not isinstance(option_id, str) or not option_id.startswith("keep:"):
        raise ValueError(error)
    try:
        selected = json.loads(option_id.removeprefix("keep:"))
    except ValueError:
        raise ValueError(error) from None
    if not isinstance(selected, list) or not all(isinstance(name, str) for name in selected):
        raise ValueError(error)
    if option_id != feature_choice_id(workload, selected):
        raise ValueError(error)
    return tuple(selected)


def error_measure(workload: Mapping, adopted: str | None = None) -> str:
    """Resolve the adopted measure or the suggested measure from the declaration."""
    declared = workload["error_metrics"]
    if adopted is None:
        return "mae" if "mae" in declared else declared[0]
    if adopted not in declared:
        raise ValueError("The Decision must name a declared error measure.")
    return adopted


def error_measure_options(workload: Mapping) -> list[guide.Choice]:
    """Offer only the measures this Workload declares, using the pinned terms."""
    recommended = error_measure(workload)
    words = _catalog("texts")["python"]["criterion"]
    return [
        {"id": measure, "label": words[f"{measure}_term"], "recommended": measure == recommended}
        for measure in workload["error_metrics"]
    ]


def criterion_options(workload: Mapping, adopted_measure: str | None = None) -> list[_CriterionCandidate]:
    """Offer the fixed minimums on the chosen measure and the brief's current-method bar."""
    measure = error_measure(workload, adopted_measure)
    business = workload["brief"]["current_method_error"]
    unit = workload["target_unit"]
    template = _catalog("texts")["python"]["criterion"]["candidate"]
    options = []
    for share in _CRITERION_SHARES:
        value: _CriterionValue = {"metric": f"{measure}_reduction", "min_share": share}
        if business["measure"] == measure and business["unit"] == unit and business["value"] > 0:
            value["business_max_error"] = float(business["value"])
        options.append({
            "value": value,
            "per_1000": None,
            "text": template.format(**criterion_option_fields(share, unit)),
        })
    return options


def criterion_id(value: _CriterionValue) -> str:
    """Return the persisted identity of a criterion and its measure."""
    return f'{value["metric"]}:{value["min_share"]}'


def criterion_choices(workload: Mapping, adopted_measure: str | None = None) -> list[guide.Choice]:
    """Offer the approved picker IDs separately from the persisted criterion identity."""
    return [
        {
            "id": str(choice["value"]["min_share"]), "label": choice["text"],
            "value": choice["value"], "recommended": choice["value"]["min_share"] == 0.1,
        }
        for choice in criterion_options(workload, adopted_measure)
    ]


def _criterion_pause(
    workload: Mapping, measure: str, selected: str | None,
) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    copy = _catalog("texts")["python"]
    if selected is None:
        return {
            "question": copy["pickers"]["questions"][_SUCCESS_CRITERION],
            "choice_options": criterion_choices(workload, measure),
        }, {}
    value = next(choice["value"] for choice in criterion_options(workload, measure) if str(choice["value"]["min_share"]) == selected)
    words = copy["criterion"]
    metric = words[f"{measure}_term"].split(" (", 1)[0].lower()
    proposal = "default_proposal" if value["min_share"] == 0.1 else "alternate_proposal"
    bar = value.get("business_max_error")
    business = "" if bar is None else words[f"{proposal}_business"].format(
        business_bar=fmt_number(bar, "f1"), unit=workload["target_unit"],
    )
    restatement = words[proposal].format(
        metric=metric, minimum_percent=round(100 * value["min_share"]), business=business,
    )
    return {"restatement": restatement}, {"value": {"id": criterion_id(value), "words": restatement}}


def _criterion_picker_copy(
    workload: Mapping, measure: str, choices: Sequence[guide.Choice], copy: Mapping,
) -> guide.PauseTemplates:
    guide_copy = copy["guide"]
    reasons = guide_copy["recommendation_reasons"]
    recommended = next(choice for choice in choices if choice["recommended"])
    value = recommended["value"]
    why = reasons["criterion_minimum"].format(**recommendation_minimum_fields(value))
    bar = value.get("business_max_error")
    if bar is not None:
        why += reasons["criterion_business_bar"].format(**criterion_bar_fields(bar))
    digest = [guide_copy["decision_summary"][_SUCCESS_CRITERION], guide_copy["recommendation"].format(reason=why)]
    if measure == "mae":
        digest.append(copy["criterion"]["lead"].format(**criterion_unit_fields(workload["target_unit"])))
    digest.extend(choice["label"] for choice in choices)
    return {"digest": digest, "recommended": {"value_id": recommended["id"], "why": why}}


def _criterion_explanation(measure: str, step: Mapping, term: Mapping) -> list[str]:
    explain = [f'**{term["term"]}**: {term["definition"]}', step["context"]]
    # The captured method explains MAE. Other measures share the remaining text.
    if measure == "mae":
        explain.append(step["method"])
    return [*explain, step["interpretation"], step["consequence"]]


def recorded_criterion(study: Path, step_name: str, record: Mapping) -> str:
    """Render a criterion receipt using the Workload pinned by its Decision."""
    from ...core import revisions, study as layout

    original_spec = layout.read_spec(study)
    if original_spec["revision"] != record["revision"]:
        original_spec = next(spec for spec in revisions.revision_specs(study) if spec["revision"] == record["revision"])
    workload = canonical.loads(artifacts.read_verified(study, layout.tabular_workload_ref(original_spec)))
    metric = record["option_id"].split(":", 1)[0].removesuffix("_reduction")
    value = next(
        choice["value"] for choice in criterion_options(workload, metric)
        if criterion_id(choice["value"]) == record["option_id"]
    )
    return guide.recorded_decision(step_name, record, value, _catalog("texts")["python"]["recorded_decision"])


def recorded_proposal(study: Path, step_name: str, record: Mapping) -> str:
    """Render the receipt from the adopted text and the ledger at the time of the Decision."""
    copy = _catalog("texts")["python"]["recorded_decision"]
    step = record["question_id"].removeprefix("journey:")
    if step in (_PREDICTION_TIME, _MODEL_CHOICE):
        value = record["question"].rsplit("\n\n", 1)[0]
    elif step == _SPLIT:
        value = _LEGACY_SPLIT_RECEIPT
    elif step == _ERROR_METRIC:
        value = {"metric": record["option_id"]}
    else:
        value = copy["evidence_values"][step]
    if step == _PREPARATION and record["words"]["channel"] != "chat_choice":
        prior_writes = write_journal.entries(study)[:record["write_sequence"] - 1]
        looks_before = target_looks(study, prior_writes)
        value = {
            **value, "rare_category_min_rows": 0,
            "data_contingent": looks_before > 0, "target_looks_before": looks_before,
        }
    return guide.recorded_decision(step_name, record, value, copy)


def applied_criterion(workload: Mapping, step_view: Mapping) -> _CriterionValue | None:
    """Resolve the applicable criterion from the core's read-time step view."""
    selected = {
        step["step"]: step["decision"]["option_id"]
        for step in step_view["list"] if step["decision"] is not None
    }
    chosen = selected.get("success_criterion")
    if chosen is None:
        return None
    measure = error_measure(workload, selected.get("error_metric"))
    for choice in criterion_options(workload, measure):
        value = choice["value"]
        if criterion_id(value) == chosen:
            return value
    # A change of measure reopens the criterion. The old minimum stays on its original scale.
    if any(chosen == f"{other}_reduction:{share}" for other in workload["error_metrics"] for share in _CRITERION_SHARES):
        return None
    raise ValueError("The Decision must name a declared success criterion.")


def criterion_assessment(
    criterion: _CriterionValue | None, comparison: Mapping | None, *, configuration: str, final: bool = False,
) -> _CriterionAssessment:
    """Judge a criterion from a verified Comparison using its population's interval rule."""
    result: _CriterionAssessment = {
        "status": "not_assessed", "result_id": None, "gain": None,
        "low": None, "high": None, "business_met": None,
    }
    if criterion is None or comparison is None or (tabular := comparison.get("tabular")) is None:
        return result
    models = tabular["models"]
    candidate = models["candidate"]
    if models["control"]["configuration"] != "mean_baseline" or candidate["configuration"] != configuration:
        return result

    metric = criterion["metric"].removesuffix("_reduction")
    bar = criterion.get("business_max_error")
    error = candidate.get(metric)
    if bar is not None and type(error) in (int, float) and isfinite(error):
        result.update(business_met=error <= bar + 1e-12, result_id=comparison["comparison_id"])

    interval = tabular["relative_reductions"].get(metric)
    if interval is None:
        return result
    gain, low, high = (interval[key] for key in ("point", "low", "high"))
    # The legacy final criterion uses the point estimate when a bound is missing.
    bounds = (low, high) if not final else tuple(bound for bound in (low, high) if bound is not None)
    if (
        not all(type(value) in (int, float) and isfinite(value) for value in (gain, *bounds))
        or (low is not None and high is not None and low > high)
    ):
        return result
    if gain < criterion["min_share"] - 1e-12:
        result["status"] = "not_met"
    elif low is not None and high is not None and low <= 0 <= high:
        result["status"] = "uncertain"
    else:
        result["status"] = "met"
    result.update(gain=gain, low=low, high=high, result_id=comparison["comparison_id"])
    return result


def criterion_value_fields(error: str, value: Mapping[str, float]) -> dict[str, str | int]:
    """Bind the error label and the rounded minimum reduction."""
    return {"error": error, "minimum_percent": round(100 * value["min_share"])}


def criterion_option_fields(f: float, unit: str | None) -> dict[str, str | int]:
    """Bind the relative threshold and unit of a candidate criterion."""
    return {
        "minimum_percent": round(100 * f),
        "unit_suffix": f" {unit}" if unit else "",
        "maximum_ratio": fmt_number(1 - f, "f2"),
    }


def criterion_bar_fields(bar: float) -> dict[str, str]:
    """Bind the formatted business bar from the Workload."""
    return {"business_bar": fmt_number(bar, "f1")}


def criterion_metric_fields(name: str) -> dict[str, str]:
    """Bind the selected error measure to its population-specific label."""
    return {"metric": name}


def criterion_unit_fields(unit: str | None) -> dict[str, str]:
    """Bind the unit of the target in the default criterion explanation."""
    return {"unit": unit or "the unit of the target"}


_STRUCTURAL_BASIS = ("study_revision", "membership_sha256", "development_sha256")
_CAP_QUANTILES = (0.005, 0.995)
_RARE_MIN_SHARE = 0.01
_RARE_MIN_DISTINCT = 20


def _structural_values(record: Mapping, analysis: str, column: str | None, basis: tuple) -> Mapping:
    values = record["values"]
    if (
        record["analysis"] != analysis or record["column"] != column
        or record["partition"] != DEV or values["partition"] != DEV
        or record["reads_target"] is not False or values.get("target_read", False) is not False
        or tuple(record[key] for key in _STRUCTURAL_BASIS) != basis
    ):
        raise ValueError("Preparation requires target-free development results from the same Study and input.")
    return values


def preprocessing_draft(
    workload: Mapping, quality: tuple[str, Mapping],
    distributions: Mapping[str, tuple[str, Mapping]] | None = None, *,
    kept_uncertain: Sequence[str] = (), column_order: Sequence[str] | None = None,
) -> dict:
    """Compose preparation options from resolved, verified structural results."""
    quality_id, quality_record = quality
    basis = tuple(quality_record[key] for key in _STRUCTURAL_BASIS)
    profile = _structural_values(quality_record, "quality", None, basis)
    by_column = {
        name: (result_id, _structural_values(record, "distribution", name, basis))
        for name, (result_id, record) in (distributions or {}).items()
    }
    keep, _ = feature_availability(workload, kept_uncertain=kept_uncertain, column_order=column_order)
    numeric = {name for name in keep if workload["columns"][name]["type"] in ("numeric", "integer")}
    copy = _catalog("texts")["python"]["preparation"]
    reasons = []

    def reason(parameter, column, rule, path, template, fields, *, result_id=quality_id):
        reasons.append({
            "parameter": parameter, "column": column, "rule": rule,
            "evidence": {"result_id": result_id, "path": path}, "text": copy[template].format_map(fields),
        })

    count = profile["n_rows"]
    rare = {}
    for index, item in enumerate(profile.get("cardinality", ())):
        name = item["column"]
        rare_rows = sum(row["n_rows"] for row in item["rare"])
        threshold = item["rare_rows"]
        if (
            name in keep and count and item["n_distinct"] >= _RARE_MIN_DISTINCT
            and threshold > 0 and rare_rows / count >= _RARE_MIN_SHARE
        ):
            rare[name] = threshold
            reason("rare_category_min_rows", name, "rare_categories", f"cardinality.{index}.rare",
                   "rare_categories", draft_group_fields(name, item, threshold))

    missing = {}
    for index, item in enumerate(profile.get("missing", ())):
        name, cells = item["column"], item["n_missing"]
        if name in keep and count and cells / count >= MISSING_MIN_SHARE:
            missing[name] = "indicator"
            reason("missing", name, "missing_indicator", f"missing.{index}.n_missing",
                   "missing_indicator", draft_imputation_fields(name, cells, count))

    ranges = profile.get("ranges", ())
    caps = {}
    for index, item in enumerate(ranges):
        name = item["column"]
        if name not in numeric:
            continue
        above, below = item.get("n_above"), item.get("n_below")
        top, q99 = item.get("max"), (item.get("quantiles") or {}).get(str(EXTREME_TAIL_QUANTILE))
        if above or below:
            caps[name] = list(_CAP_QUANTILES)
            path = "n_above" if above else "n_below"
            reason("caps", name, "cap_declared_range", f"ranges.{index}.{path}",
                   "outside_range", draft_range_cap_fields(name, *_CAP_QUANTILES))
        elif top is not None and q99 is not None and q99 > 0 and top > EXTREME_TAIL_RATIO * q99:
            caps[name] = list(_CAP_QUANTILES)
            reason("caps", name, "cap_extreme_tail", f"ranges.{index}.max",
                   "extreme_tail", draft_tail_cap_fields(name, top, q99, EXTREME_TAIL_QUANTILE, *_CAP_QUANTILES))

    logs = []
    for index, item in enumerate(ranges):
        name, skew = item["column"], item.get("skewness")
        if name in numeric and name not in caps and skew is not None and skew >= SKEW_LOG_MIN:
            logs.append(name)
            reason("log_transform", name, "signed_log", f"ranges.{index}.skewness",
                   "strong_skew", draft_column_fields(name))
    motivated = [quality_id]
    for name in keep:
        if name not in numeric or name in logs or name not in by_column:
            continue
        result_id, distribution = by_column[name]
        motivated.append(result_id)
        if (distribution.get("numeric") or {}).get("skewed") is True:
            logs.append(name)
            reason("log_transform", name, "signed_log", "numeric.skewed",
                   "skewed_distribution", draft_column_fields(name), result_id=result_id)

    motivated = list(dict.fromkeys(motivated))
    return {
        "value": {
            "rare_category_min_rows": rare or 0, "missing": missing or "none", "caps": caps,
            "log_transform": logs, "motivated_by": motivated.copy(),
        },
        "reasons": reasons, "drafted": bool(reasons), "motivated_by": motivated.copy(),
        "why": (
            copy["prepared_recommendation"].format_map(draft_summary_fields({"reasons": reasons}, copy["summary"]))
            if reasons else copy["unchanged_reason"]
        ),
        "alternatives": [{
            "label": copy["without_transformation"], "why": copy["comparison_reason"],
            "value": {
                "rare_category_min_rows": 0, "missing": "none", "caps": {}, "log_transform": [],
                "motivated_by": motivated,
            },
        }],
    }


def draft_range_cap_fields(column: str, lower: float, upper: float) -> dict[str, str | float]:
    """Bind the column and its effective cap quantiles."""
    return {"column": column, "cap_lower": lower, "cap_upper": upper}


def draft_tail_cap_fields(
    column: str, top: float, q99: float, tail_quantile: float, lower: float, upper: float,
) -> dict[str, str | int | float]:
    """Bind an extreme-tail reason to the profile and preparation rule."""
    return {
        "column": column,
        "maximum": top,
        "quantile_value": q99,
        "tail_percent": round(100 * tail_quantile),
        "cap_lower": lower,
        "cap_upper": upper,
    }


def _draft_number(value: int | float, format_name: str) -> str:
    return fmt_number(value, format_name).rstrip("0").rstrip(".")


def draft_missing_rule_fields(
    k: int, n: int, share: float, minimum_share: float,
) -> dict[str, str | int]:
    """Bind the profile counts and effective missing-cell threshold."""
    return {
        "missing": k,
        "rows": n,
        "share_percent": _draft_number(100 * share, "f1"),
        "comparison": "≥" if share >= minimum_share else "<",
        "minimum_share_percent": round(100 * minimum_share),
    }


def draft_skew_rule_fields(skew: float, skew_limit: float) -> dict[str, str | float]:
    """Bind the measured skewness and recorded threshold."""
    return {
        "skewness": _draft_number(float(skew), "f2"),
        "comparison": "≥" if skew >= skew_limit else "<",
        "skew_limit": skew_limit,
    }


def draft_tail_rule_fields(
    top: float, bound: float, tail_multiplier: float, tail_quantile: float,
) -> dict[str, str | float | int]:
    """Bind the observed range and the effective extreme-tail rule."""
    return {
        "maximum": _draft_number(float(top), "f2"),
        "comparison": ">" if top > bound else "≤",
        "tail_multiplier": tail_multiplier,
        "tail_percent": round(100 * tail_quantile),
        "bound": _draft_number(float(bound), "f2"),
    }


def draft_group_fields(column: str, item: Mapping[str, int], threshold: int) -> dict[str, str | int]:
    """Bind the observed category count and the effective group threshold."""
    return {"column": column, "distinct": item["n_distinct"], "threshold": threshold}


def draft_imputation_fields(column: str, k: int, n: int) -> dict[str, str | int]:
    """Bind the column and its observed missing-cell counts."""
    return {"column": column, "missing": k, "rows": n}


def draft_rare_fields(count: int, threshold: int) -> dict[str, int]:
    """Bind the observed rare-category count and the effective threshold."""
    return {"count": count, "threshold": threshold}


def draft_column_fields(column: str) -> dict[str, str]:
    """Bind the profiled column named in the preparation explanation."""
    return {"column": column}


def draft_outside_fields(outside: int) -> dict[str, int]:
    """Bind the measured count of values outside the declared range."""
    return {"outside": outside}


def draft_summary_column_fields(columns: str) -> dict[str, str]:
    """Bind the columns grouped under a preparation rule."""
    return {"columns": columns}


def _draft_quality_verdict_fields(column: str, words: str, outcome: str) -> dict[str, str]:
    return {"column": column, "checks": words, "outcome": outcome}


def draft_quality_verdict_line(
    column: str, checks: Sequence[Mapping[str, str]], parameters: Sequence[str], copy: Mapping,
) -> str:
    """Fill a column verdict from its checked evidence and drafted parameters."""
    verdict = copy["quality_verdict"]
    words = verdict["check_separator"].join(check["words"] for check in checks)
    outcome = copy["no_change"]
    if parameters:
        labels = verdict["parameter_words"]
        named = (labels.get(parameter, parameter) for parameter in dict.fromkeys(parameters))
        outcome = copy["drafted_prefix"] + verdict["parameter_separator"].join(named)
    return verdict["line"].format_map(_draft_quality_verdict_fields(column, words, outcome))


def _draft_summary(reasons: Sequence[Mapping[str, str]], summary_copy: Mapping[str, str]) -> str:
    by_rule: dict[str, list[str]] = {}
    for reason in reasons:
        by_rule.setdefault(reason["rule"], []).append(reason["column"])
    parts = []
    for rule, template in summary_copy.items():
        columns = list(dict.fromkeys(by_rule.get(rule, [])))
        if columns:
            names = _join_guide_words(columns)
            parts.append(template.format_map(draft_summary_column_fields(names)))
    return "; ".join(parts)


def draft_summary_fields(
    draft: Mapping[str, Sequence[Mapping[str, str]]], summary_copy: Mapping[str, str],
) -> dict[str, str]:
    """Bind the ordered explanation of the proposed preparation."""
    return {"summary": _draft_summary(draft["reasons"], summary_copy)}


def draft_pipeline_code_fields(levels: Mapping[str, int]) -> dict[str, int]:
    """Bind the indicator values used by the recorded categorical encoder."""
    return {"inactive": levels["inactive"], "active": levels["active"]}


def draft_look_fields(looks: int, named: str) -> dict[str, str | int]:
    """Bind the recorded Exposure look count and named activities."""
    return {"looks": looks, "activities": named}


def draft_motivating_fields(motivating: int) -> dict[str, int]:
    """Bind the number of motivating analyses that read the target."""
    return {"motivating": motivating}


def draft_signal_fields(signal: str) -> dict[str, str]:
    """Bind the diagnostic finding in the source wording."""
    return {"signal": signal}


def draft_exploration_fields(
    activity: str, column: str | None, audience: Mapping[str, Mapping[str, str]],
) -> dict[str, str]:
    """Bind the next exploration activity and its optional column."""
    return {"activity": _guide_activity_words(f"{activity}:{column}" if column else activity, audience)}


def draft_interaction_fields(interaction: Sequence[str]) -> dict[str, str]:
    """Bind the features named by the recorded interaction diagnostic."""
    return {"features": _join_guide_words(interaction)}


def draft_variant_name_fields(words: str) -> dict[str, str]:
    """Bind the displayed variant label at the start of its explanation."""
    return {"variant": words[:1].upper() + words[1:]}


def handoff_title_fields(case: Mapping[str, str]) -> dict[str, str]:
    """Bind the identifier shown in the handoff title."""
    return {"case_id": case.get("id", "study")}


def handoff_decision_fields(decision_id: str, label: str, status: str) -> dict[str, str]:
    """Bind the decision label, identifier and status from the Study."""
    return {"decision_id": decision_id, "label": label, "status": " ".join(status.split("_"))}


def handoff_decision_label(decision_id: str, labels: Mapping[str, str]) -> str:
    """Choose the original handoff label for a Decision identifier."""
    return labels.get(decision_id, decision_id).capitalize()


def _handoff_availability_fields(status: str, names: Sequence[str]) -> dict[str, str]:
    return {"status": " ".join(status.split("_")).capitalize(), "columns": ", ".join(names)}


def _handoff_model_value_fields(value: str, model_words: Mapping[str, str]) -> dict[str, str]:
    return {"model": value, "label": model_words.get(value, value)}


def _handoff_verdict_fields(value: Mapping) -> dict[str, object]:
    return {"verdict": " ".join(str(value.get("verdict", "")).split("_")), "text": value.get("text")}


def _handoff_structured_value_fields(value: Mapping | list) -> dict[str, str]:
    return {"value": json.dumps(value, sort_keys=True, ensure_ascii=False)}


def _handoff_plain_value_fields(value: object) -> dict[str, object]:
    return {"value": value}


def handoff_value_lines(decision_id: str, value: object, copy: Mapping) -> list[str]:
    """Fill the handoff value lines from one recorded Decision value."""
    if value is None:
        return []
    if decision_id == "feature_availability" and isinstance(value, Mapping):
        groups: dict[str, list[str]] = {}
        for feature, status in sorted(value.items()):
            groups.setdefault(str(status), []).append(str(feature))
        return [copy["availability_value"].format_map(_handoff_availability_fields(status, names))
                for status, names in sorted(groups.items())]
    if decision_id == "model_choice" and isinstance(value, str):
        return [copy["model_value"].format_map(_handoff_model_value_fields(value, copy["model_words"]))]
    if decision_id == "conclusion" and isinstance(value, Mapping):
        fields = _handoff_verdict_fields(value)
        lines = [copy["conclusion_verdict"].format_map(fields)]
        if isinstance(value.get("text"), str):
            lines.append(copy["conclusion_text"].format_map(fields))
        return lines
    if isinstance(value, (Mapping, list)):
        return [copy["structured_value"].format_map(_handoff_structured_value_fields(value))]
    return [copy["plain_value"].format_map(_handoff_plain_value_fields(value))]


def handoff_confirmation_fields(conf: Mapping[str, str], basis: str) -> dict[str, str | None]:
    """Bind the recorded words and concern verbatim, with basis and channel."""
    return {"words": conf.get("user_words"), "basis": basis, "channel": conf["channel"],
            "concern": conf.get("agent_concern")}


def _handoff_delegation_fields(conf: Mapping[str, str]) -> dict[str, str]:
    return {"scope": " ".join(conf["delegation_scope"].split("_"))}


def handoff_confirmation_details(conf: Mapping[str, str], basis: str, copy: Mapping[str, str]) -> list[str]:
    """Fill the basis with optional delegation scope and a retained concern."""
    if conf.get("delegation_scope"):
        basis += copy["delegation_scope"].format_map(_handoff_delegation_fields(conf))
    fields = handoff_confirmation_fields(conf, basis)
    lines = [copy["decision_basis"].format_map(fields)]
    if conf.get("agent_concern"):
        lines.append(copy["agent_concern"].format_map(fields))
    return lines


def handoff_cited_fields(slot: str, text: str, record_id: str) -> dict[str, str]:
    """Bind the evidence heading and displayed prefix of its record identifier."""
    return {"slot": slot, "text": text, "record_prefix": record_id[:8]}


def panel_sample_caption_fields(n: str, total: str, unit: str | None) -> dict[str, str]:
    """Bind the displayed preview and development counts and the optional row unit."""
    return {"n": n, "total": total, "unit": unit or "rows"}


def panel_folds_title_variant(ordered: bool) -> str:
    """Choose the diagram title from the split's ordering."""
    return "ordered" if ordered else "unordered"


def panel_refused_title_variant(reason: str | None) -> str:
    """Include the parentheses in a refusal title when it has a reason."""
    return "with_reason" if reason else "without_reason"


def panel_about_line_variant(label: str | None) -> str:
    """Include the optional label in the description of an ask target."""
    return "with_label" if label else "without_label"


def panel_decision_basis_variant(basis: str, scope: str | None) -> str:
    """Select the history label for a recorded basis and delegation scope."""
    if basis == "delegated_default":
        return scope if scope in ("standing", "this_decision") else "delegated"
    return "explicit" if basis == "explicit" else "other"


def panel_superseded_variant(rev: int | None) -> str:
    """Select the source hover form when a superseding record is available."""
    return "without_revision" if rev is None else "with_revision"


def panel_proposal_status_variant(status: str, reason: str | None) -> str:
    """Include a closure reason only when it adds words to the status."""
    return "with_reason" if reason and reason != status else "status_only"


def panel_proposal_status_fields(status: str, reason: str | None) -> dict[str, str]:
    """Bind a proposal's recorded status and readable closure reason."""
    return {"status": status, "reason_words": (reason or "").replace("_", " ")}
