"""Named text bindings for the tabular Study journey."""

from collections.abc import Collection, Mapping, Sequence
import json
from math import isfinite
import os
import re
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from ...core import artifacts, canonical, decisions, deliverables as delivery, deviations, explorations, journey as guide, study_write, write_journal
from ...core.cite import CitedSegment, CitedValue, NamedValue, Segment, Unavailable, fill, fmt_number, parse_path
from ...core.errors import IntegrityError, InvalidInputError
from ..partitions import DEV, PUBLIC_CHECK
from . import card_fold, claims, final_test, handle
from .development import PIN_ENV
from .exploration_records import (
    TRAIN_EXPLORATIONS, current_split, journal_before_training, preparation_evidence, target_looks, training_progress,
)
from .preparation_rules import EXTREME_TAIL_QUANTILE, EXTREME_TAIL_RATIO, MISSING_MIN_SHARE, SKEW_LOG_MIN
from .quality_fold import quality_fold_lines, quality_fold_parts
from .study import SAMPLING_ROLE, feature_availability_snapshot, feature_availability_source


_CONTENT = Path(__file__).with_suffix("")
_DISCOVER_DATA = "discover_data"
_PREDICTION_TIME = "prediction_time"
_AUTO_MPG_PREDICTION_MOMENT = "When technical characteristics are fixed, before measuring fuel efficiency"
AUTO_MPG_DATA_SOURCE = {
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
DATA_CARD_PART = "data-card"
STEP_CARD_PART = "step-card"
QUALITY_PARTS = ("first", "second")
_TRAIN_EDA = "train_eda"
_MODELS = "models"
_MODEL_VARIANT = "model_variant"
_MODEL_CHOICE = "model_choice"
_FINAL_TEST = "final_test"
_CONCLUSION = "conclusion"
_VERDICTS = ("adopt_model", "keep_baseline", "inconclusive")
FINAL_TEST_VALUE = "open"
_REVIEW_POSITIONS = {
    _FEATURE_AVAILABILITY: 3, _ERROR_METRIC: 5, _SUCCESS_CRITERION: 6, _PREPARATION: 8, _MODEL_VARIANT: 11,
}
# The choices whose current pause, read with a picked value, is the proposal of that value.
WHOLE_READ_CHOICES = (_SUCCESS_CRITERION, _MODEL_CHOICE, _CONCLUSION)
_CRITERION_SHARES = (0.05, 0.1, 0.2)
_CRITERION_PICKER_IDS = tuple(str(share) for share in _CRITERION_SHARES)
# Typed value from the approved 04-split-pause.change capture, used only for receipt classification.
_LEGACY_SPLIT_RECEIPT = {"method": "temporal_folds", "folds": 5, "seed": 20261017}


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


def _catalog(kind: str) -> dict:
    return json.loads((_CONTENT / f"{kind}.json").read_bytes())["data"]


def lesson_catalog() -> dict:
    """The pinned report and lesson words for rendering a Journey."""
    verdict = _catalog("texts")["python"]["conclusion_work"]["conclusion"]["text"]
    return {**_catalog("lesson"), "conclusion_verdict": verdict}


def _panel_catalogs() -> dict:
    """The content the panel parts read: the texts, the step cards, the lesson's report words, the glossary, the step
    explanations and the predictions."""
    texts = _catalog("texts")
    return {
        "python": texts["python"], "panel": texts["panel"], "step_cards": _catalog("step_cards"),
        "lesson": _catalog("lesson"), "glossary": _catalog("glossary"), "steps": _catalog("steps"),
        "learn": _catalog("learn"), "case_display": _catalog("case_display"),
    }


def step_name(step: str) -> str:
    """Return the English name of a Track journey step."""
    return _catalog("texts")["python"]["companion"]["step_names"][step]


def _exploration_read(steps: Mapping) -> dict:
    """The step view once the twelve explorations are recorded: Exploration is done and Models is current.

    The reference reads this state with Models current (position 10, nine steps completed) while its picker
    asks whether to move on; the Continue it records is the Exploration step's Decision.
    """
    current = steps["current"]
    return {
        **steps, "current": {"step": _MODELS, "n": current["n"] + 1},
        "list": [
            {**row, "state": "done"} if row["step"] == _TRAIN_EDA
            else {**row, "state": "current"} if row["step"] == _MODELS else row
            for row in steps["list"]
        ],
    }


def argument_error(step: str, value: str | None, *, part: str) -> str | None:
    """Explain which explicit review or current-step selector is unavailable."""
    if part in ("cards", "data", "evidence"):
        steps = [entry["step"] for entry in json.loads((_CONTENT / "step_order.json").read_bytes())]
        if value is not None:
            return "This pause has no choice value"
        if part != "cards" and step != "current" or step not in ("current", *steps):
            return "That step is unavailable in this journey"
        return None
    if step == _SUCCESS_CRITERION and part == "pause":
        if value is not None and value not in _CRITERION_PICKER_IDS:
            return "That value is unavailable for the success criterion"
        return None
    if step == "current" and part == "pause" and value in _CRITERION_PICKER_IDS:
        return None
    if step == "current" and part == "all" and value is not None:
        return None  # the caller checks the value against the waiting choice
    if step == _FEATURE_AVAILABILITY and part == "pause":
        return None
    if step == _STRUCTURAL_EDA and part == "pause" and value is None:
        return None
    if step == _TRAIN_EDA and part == "pause" and value is None:
        return None
    if step == _ERROR_METRIC and part == "pause" and value in (None, "mae", "rmse"):
        return None
    if step == _PREPARATION and part == "pause" and value in (None, "draft", "default"):
        return None
    if step == _MODEL_VARIANT and part == "pause":
        return None
    if step in (_MODEL_CHOICE, _CONCLUSION) and part == "pause":
        return None
    if step not in ("current", _DISCOVER_DATA):
        return "That step is unavailable in this journey"
    if value is not None:
        return "This pause has no choice value"
    return None


def declared_choice(pause: Mapping, option_id: str) -> dict | None:
    """Resolve the declared prediction moment or split from the current Decision pause."""
    if (
        pause["id"] not in (_PREDICTION_TIME, _SPLIT, _FINAL_TEST) or pause["kind"] != "decision"
        or option_id != (FINAL_TEST_VALUE if pause["id"] == _FINAL_TEST else "declared")
        or (pause.get("value") or {}).get("id") != option_id
    ):
        return None
    adopt = next((option for option in pause["options"] if option["id"] == "adopt"), None)
    if adopt is None:
        return None
    return {
        "question": pause["question"], "option": adopt["label"], "cited_ids": pause["cited_ids"], "option_id": option_id,
        "restatement_by": pause.get("restatement_by"),
    }


def _steps_after_data_card(
    status: Mapping, content: Mapping, copy: Mapping, *, split_result: str | None = None, criterion_ready: bool = False,
    structural_results: Sequence[str] = (), preparation_ready: bool = False, training_results: Sequence[str] = (),
    late_completion: Mapping[str, guide.Completion] | None = None, skipped: Sequence[str] = (),
) -> dict:
    order = [
        {
            **entry,
            # A step the Study's choices leave out waits for no Decision (the final test after choosing the reference).
            **({"decision": False} if entry["step"] in skipped else {}),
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
    completion.update(late_completion or {})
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


def _completed_training_decision(study, spec, journal, request, question):
    finished = next(
        index for index, entry in enumerate(journal, 1)
        if entry["request_id"] == request and entry.get("outcome") == write_journal.COMPLETED
    )
    latest, adopted = decisions.latest_applicable(study, f"journey:{_TRAIN_EDA}", verify_explorations=lambda _: set())
    if (
        adopted is not None and adopted is latest and finished < adopted["write_sequence"] < len(journal)
        and adopted["option_id"] == "continue" and adopted["question"] == question
        and adopted["option"] == "Let's continue" and adopted["cited_ids"] == [spec["revision"]]
    ):
        return {**adopted, "applies": True, "level": decisions.level(adopted)}
    return None


def _criterion_after_opening(
    study: Path, declaration: Mapping, sequence: int, opening: int,
) -> tuple[str | None, str | None]:
    """Find the criterion in force at first access and any applicable change to it."""
    if not _approved_error_metric(declaration):
        return None, None
    history = [
        row for step in (_ERROR_METRIC, _SUCCESS_CRITERION)
        for row in decisions.history(study, question_id=f"journey:{step}") if row["write_sequence"] <= sequence
    ]
    recorded, applicable = guide.step_decisions([row for row in history if row["write_sequence"] < opening])
    metric = applicable.get(_ERROR_METRIC)
    original = applicable.get(_SUCCESS_CRITERION)
    if (
        metric is None or metric is not recorded[_ERROR_METRIC] or metric["option_id"] not in declaration["error_metrics"]
        or original is None or original is not recorded[_SUCCESS_CRITERION]
        or original["write_sequence"] <= metric["write_sequence"]
    ):
        return None, None
    offered = {
        criterion_id(choice["value"]): choice["label"] for choice in criterion_choices(declaration, metric["option_id"])
    }
    if original["option_id"] not in offered:
        return None, None
    changes = [
        row for row in history if row["write_sequence"] > opening and row["question_id"] == f"journey:{_SUCCESS_CRITERION}"
        and row["author"] == "human" and row["applies"] and row["option_id"] in offered
        and row["option_id"] != original["option_id"]
    ]
    latest, applied = guide.step_decisions(history)
    current = applied.get(_SUCCESS_CRITERION)
    revised = offered[changes[-1]["option_id"]] if changes else None
    if (
        latest.get(_ERROR_METRIC) is not metric or current is None or current is not latest[_SUCCESS_CRITERION]
        or current["option_id"] not in offered
    ):
        return None, revised
    return current["option_id"], offered[current["option_id"]] if changes else None


def _native_criterion_history(
    study: Path, declaration: Mapping, sequence: int, *, criterion_sequence: int,
) -> tuple[list[dict], str | None, tuple[str, ...]]:
    if not _approved_error_metric(declaration):
        return [], None, ()
    measured = [row for row in decisions.history(study, question_id=f"journey:{_ERROR_METRIC}") if row["write_sequence"] <= sequence]
    latest, applicable = guide.step_decisions(measured)
    measure = applicable.get(_ERROR_METRIC)
    if measure is None or measure is not latest[_ERROR_METRIC] or measure["option_id"] not in declaration["error_metrics"]:
        return measured, None, ()
    criteria = [row for row in decisions.history(study, question_id=f"journey:{_SUCCESS_CRITERION}") if row["write_sequence"] <= criterion_sequence]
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


def _applied_preparation(study, spec, declaration, evidence, steps, sequence):
    quality, distributions = evidence
    current_ids = {quality[0], *(identifier for identifier, _ in distributions.values())}
    latest, adopted = decisions.latest_applicable(
        study, f"journey:{_PREPARATION}", verify_explorations=current_ids.intersection,
    )
    if (
        adopted is None or adopted is not latest or adopted["option_id"] not in ("draft", "default")
        or adopted["write_sequence"] > sequence
    ):
        return None
    context, _ = _preparation_pause(study, spec, declaration, evidence, adopted["option_id"])
    offered = guide.pause(steps, spec["revision"], context)
    question = adopted["question"]
    if offered.get("restatement_by") == "guide":
        # The guide's restatement precedes the closed question the guided pause asks.
        if adopted["source"] != decisions.GUIDE_RESTATEMENT_SOURCE:
            return None
        question = question.rsplit("\n\n", 1)[-1]
    if (
        offered["kind"] == "decision" and question == offered["question"]
        and adopted["option"] == offered["options"][0]["label"] and set(adopted["cited_ids"]) == set(offered["cited_ids"])
    ):
        return {**adopted, "applies": True, "level": decisions.level(adopted)}
    return None


def read(
    study: Path, spec: Mapping, workload: Mapping, *, part: str, since: int | None, language: str,
    step: str = "current", value: str | None = None, marked_preparation: bool = False, training_execution: bool = False,
    quality_part: str | None = None, at_sequence: int | None = None, opening_history: bool = False,
    automatic_progress: bool = False, delegation: bool = False,
) -> dict:
    """Read the framing pause from the frozen declaration and the Study's Write journal."""
    card_step = None
    step_card_read = part == STEP_CARD_PART
    if step_card_read:
        if at_sequence is None or step != "current" or value is not None:
            raise study_write.invalid_arguments("Give the pause sequence of the step card.", study_write.JOURNEY)
        # The fold is the current pause's: it is read as that pause, then served alone.
        part = "pause"
    if part == "cards":
        # A cards read selects one card; the pause is always read at the current step.
        card_step, step = step, "current"
    quality_read = part == PREPARATION_QUALITY_PART
    if quality_read and (at_sequence is None or quality_part not in QUALITY_PARTS):
        raise study_write.invalid_arguments("Select a Quality part and the pause sequence.", study_write.JOURNEY)
    card_read = part == DATA_CARD_PART
    if card_read and at_sequence is None:
        raise study_write.invalid_arguments("Give the pause sequence of the data card.", study_write.JOURNEY)
    requested_sequence = at_sequence if quality_read or card_read or step_card_read else since
    sequence, journal = write_journal.since(study, requested_sequence or 0, include_previous=True)
    if (quality_read or card_read or step_card_read) and at_sequence != sequence:
        raise write_journal.study_changed(at_sequence, sequence, journal[at_sequence:])
    if quality_read:
        if journal and journal[-1]["phase"] == write_journal.BEGIN:
            raise _quality_unavailable()
    if card_read and journal and journal[-1]["phase"] == write_journal.BEGIN:
        raise _data_card_unavailable()
    if step_card_read and journal and journal[-1]["phase"] == write_journal.BEGIN:
        raise _step_card_unavailable()
    declaration = canonical.loads(artifacts.read_verified(study, workload))
    event = final_test.recorded_opening(journal)
    opening_position = event[0] if event else (
        final_test.legacy_opening_position(study, journal) if final_test.declared(declaration) else None
    )
    current_criterion, revised_criterion = (
        _criterion_after_opening(study, declaration, sequence, opening_position) if opening_position is not None else (None, None)
    )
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
    first_decisions = decisions.history(study, question_id=f"journey:{_DISCOVER_DATA}")
    steps = guide.steps({"decisions": first_decisions}, order, [moment], {_DISCOVER_DATA: {"complete": True, "results": []}})
    criterion_measure = None
    structural_evidence = None
    structural_completed = None
    training_preparation = None
    training_results = ()
    training_summary = None
    comparison = None
    native = step in ("current", _STRUCTURAL_EDA, _TRAIN_EDA, _MODEL_CHOICE, _CONCLUSION)
    if native and steps["current"] is not None:
        steps = _steps_after_data_card({"decisions": first_decisions}, content, copy["companion"])
    elif native:
        prediction_decisions = decisions.history(study, question_id=f"journey:{_PREDICTION_TIME}")
        framing_decisions = [*first_decisions, *prediction_decisions]
        _, applicable = guide.step_decisions(prediction_decisions)
        if _PREDICTION_TIME in applicable:
            framing_decisions.extend(decisions.history(study, question_id=f"journey:{_FEATURE_AVAILABILITY}"))
        steps = _steps_after_data_card({"decisions": framing_decisions}, content, copy["companion"])
        if steps["current"]["step"] == _SPLIT and _approved_split(spec, declaration):
            split_decisions = decisions.history(study, question_id=f"journey:{_SPLIT}")
            framing_decisions.extend(split_decisions)
            latest, applicable = guide.step_decisions(split_decisions)
            adopted = applicable.get(_SPLIT)
            if adopted is not None and adopted is latest[_SPLIT] and adopted["option_id"] == "declared":
                pin = os.environ.get(PIN_ENV)
                if not pin and any(True for _ in explorations.completed_writes(journal)):
                    # Once explorations are recorded, the steps past the split are known only from evidence
                    # of the pinned Development export: refuse rather than show the split as pending again.
                    raise IntegrityError("DATA_MISSING", "The pinned development export was not supplied.", stage="integrity")
                # Keep the criterion in force when the final test opened as the basis of its existing results.
                criterion_sequence = opening_position - 1 if revised_criterion is not None else sequence
                criterion_history, observed_measure, preparation_columns = _native_criterion_history(
                    study, declaration, sequence, criterion_sequence=criterion_sequence,
                )
                framing = journal
                if not quality_read and pin and preparation_columns:
                    framing = journal_before_training(study, spec, journal, development_sha256=pin)
                result = current_split(
                    study, spec, declaration, framing, development_sha256=pin, preparation_columns=preparation_columns,
                    selected_only=quality_read,
                ) if pin else None
                if result is not None:
                    framing_decisions.extend(criterion_history)
                    criterion_measure = observed_measure
                structural_results = []
                if result is not None and preparation_columns:
                    available = preparation_evidence(
                        study, spec, framing, development_sha256=pin,
                        distribution_columns=preparation_columns, marked_only=True, allow_partial=True,
                        selected_only=quality_read,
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
                        confirmed = _applied_preparation(study, spec, declaration, structural_evidence, steps, sequence)
                        if confirmed is not None:
                            if quality_read:
                                raise _quality_unavailable()
                            framing_decisions.append(confirmed)
                            progress = training_progress(study, spec, journal, confirmed, development_sha256=pin)
                            training_results = progress.results
                            training_summary = progress.target_summary
                            if len(training_results) == len(TRAIN_EXPLORATIONS):
                                continued = _completed_training_decision(
                                    study, spec, journal, progress.requests[-1], copy["training_work"]["read_question"],
                                )
                                if continued is not None:
                                    framing_decisions.append(continued)
                                    comparison = _comparison_steps(
                                        study, spec, declaration, journal, continued, criterion_measure, copy,
                                    )
                                    framing_decisions.extend(comparison["decisions"])
                            steps = _steps_after_data_card(
                                {"decisions": framing_decisions}, content, copy["companion"], split_result=result,
                                criterion_ready=True, structural_results=structural_results, preparation_ready=True,
                                training_results=training_results,
                                late_completion=comparison["completion"] if comparison else None,
                                skipped=comparison.get("skipped", ()) if comparison else (),
                            )
                            if comparison:
                                for row in steps["list"]:
                                    if row["step"] in comparison["panel"] and row["state"] == "done":
                                        row["panel_line"] = [{"text": comparison["panel"][row["step"]]}]
                                if steps["current"] and steps["current"]["step"] in comparison["work"]:
                                    steps["current"]["work"] = comparison["work"][steps["current"]["step"]]
                            if len(training_results) < len(TRAIN_EXPLORATIONS):
                                start = 0 if training_execution else len(training_results)
                                steps["current"]["work"] = _training_work(copy["training_work"], start)
                                training_preparation = confirmed
                    split = next(row for row in steps["list"] if row["step"] == _SPLIT)
                    split["panel_line"] = [{"text": copy["split_work"]["panel"]}]
                    if structural_results:
                        structural = next(row for row in steps["list"] if row["step"] == _STRUCTURAL_EDA)
                        structural["panel_line"] = [{"text": copy["structural_work"]["panel"]}]
                    elif preparation_columns and steps["current"]["step"] == _STRUCTURAL_EDA:
                        start = 0 if training_execution else structural_completed or 0
                        steps["current"]["work"] = _structural_work(copy["structural_work"], start)
    current = steps["current"]
    if card_read:
        if current is None or current["step"] != _DISCOVER_DATA:
            raise _data_card_unavailable()
        facts = {"observation_unit": copy["feature_and_measure_proposals"]["feature_observation_unit"]} if (
            declaration["data_source"] == AUTO_MPG_DATA_SOURCE
        ) else None
        fold = _data_card_fold(spec, workload, declaration, copy, facts)
        return {"schema_version": "journey-data-card/1", "write_sequence": sequence, "title": fold["title"], "segments": fold["text"]}
    if quality_read:
        if current is None or current["step"] != _PREPARATION or structural_evidence is None:
            raise _quality_unavailable()
        quality = _read_preparation_quality(study, spec, declaration, structural_evidence, sequence, quality_part, copy)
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
    if step == _STRUCTURAL_EDA:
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
                review = _exploration_read(steps)
                question = approved["read_question"]
            pause = guide.enrich(guide.pause(review, spec["revision"], {"question": question}), {}, lambda *_: None)
            pause["id"] = _TRAIN_EDA
    elif step == _CONCLUSION:
        row = next(item for item in steps["list"] if item["step"] == _CONCLUSION)
        # A recorded conclusion is read with another verdict for its review, which may come after the end of the journey.
        reviewed = value is not None and row["state"] == "done"
        if (current and current["step"] == _CONCLUSION or reviewed) and comparison and comparison["conclusion"]:
            context, templates, values, conclusion_text = _conclusion_pause(
                study, spec, workload, declaration, steps, comparison["conclusion"], value, copy, glossary, content,
            )
            view = steps if current and current["step"] == _CONCLUSION else {**steps, "current": {"step": _CONCLUSION, "n": row["n"]}}
            pause = guide.enrich(guide.pause(view, spec["revision"], context), templates, lambda *_: None, values=values)
            if conclusion_text is not None:
                pause["conclusion_text"] = conclusion_text
            pause["evidence"] = []
    elif step == _MODEL_CHOICE:
        if current and current["step"] == _MODEL_CHOICE and "work" in current:
            # Like the Quality check, the comparison's run is described by an action frame and waits for no answer.
            context = {"question": content["engine"][_MODEL_CHOICE]["question"]}
            pause = guide.enrich(guide.pause(steps, spec["revision"], context), {}, lambda *_: None)
        elif current and current["step"] == _MODEL_CHOICE and comparison and comparison["choice"]:
            context, templates = _model_choice_pause(study, declaration, steps, comparison["choice"], value, criterion_measure, copy)
            resolver = templates.pop("_resolver")
            pause = guide.enrich(guide.pause(steps, spec["revision"], context), templates, resolver)
        if pause is not None:
            pause["evidence"] = []
    elif step in _REVIEW_POSITIONS:
        review = {**steps, "current": {"step": step, "n": _REVIEW_POSITIONS[step]}, "total": len(content["engine"])}
        if step == _SUCCESS_CRITERION:
            context, templates = _criterion_pause(declaration, _review_measure(study, declaration), value)
        elif step == _FEATURE_AVAILABILITY:
            context, templates = _feature_review(spec, declaration, value)
        elif step == _ERROR_METRIC:
            context, templates = _measure_review(declaration, value)
        elif step == _MODEL_VARIANT:
            context, templates = _variant_review(study, spec, declaration, value)
        templates = {key: entry for key, entry in templates.items() if not key.startswith("_")}
        frame = guide.pause(review, spec["revision"], context)
        pause = guide.enrich(frame, templates, lambda *_: None)
        pause["evidence"] = []
    elif part in ("pause", "glossary", "all") and (current is None or "work" not in current):
        resolver = lambda *_: None
        conclusion_text = None
        data_card_fold = None
        facts = None
        values = None
        if current is None and comparison and comparison["conclusion"]:
            context = {}
            templates = {"digest": [_finished_digest(study, declaration, steps, comparison["conclusion"], copy)]}
        elif current is None or current["step"] == _DISCOVER_DATA:
            term = glossary["development_rows"]
            explanation = content["steps"][_DISCOVER_DATA]
            context = {"question": copy["pickers"]["questions"]["data_card"]}
            templates = {
                "digest": _discover_digest(declaration, copy),
                "explain": [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(explanation[key] for key in ("context", "method", "interpretation", "consequence")),
                ],
                "then": {"text": card_copy["next"]["en"], "commands": []},
            }
            if declaration["data_source"] == AUTO_MPG_DATA_SOURCE:
                facts = {"observation_unit": copy["feature_and_measure_proposals"]["feature_observation_unit"]}
            values = _declared_counts(spec, workload, declaration)
            # The card itself is read with `--part data-card`: within its byte bound, the pause read carries only where to find it.
            data_card_fold = {"title": copy["data_card_text"]["fold_title"], "write_sequence": sequence}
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
                if declaration["data_source"] == AUTO_MPG_DATA_SOURCE:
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
                # Spec v2 §4.1: "Only the split has no alternative in the chat: the guide relays `pause.change_note`".
                "change_note": copy["split_pause"]["change_note"],
                "explain": [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(explanation[key] for key in ("context", "method", "consequence")),
                ],
            }
            values = _declared_counts(spec, workload, declaration)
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
            context, templates = _preparation_pause(study, spec, declaration, structural_evidence, None, include_digest=True)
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
                    look_count = target_looks(study, journal)
                    if look_count == 0:
                        digest.append(copy["guide"]["decision_summary"]["preparation_without_target_look"])
        elif current["step"] == _MODEL_VARIANT and comparison and comparison["variant_offer"]:
            context, templates = _variant_review(study, spec, declaration)
            private = {key: templates.pop(key) for key in ("_draft", "_signal") if key in templates}
            if "restatement" in context:
                templates.update(_variant_templates({**context, **private}, comparison["variant_offer"], copy))
            elif not context.get("choice_options"):
                # Only the drafted pair has an approved restatement; another draft cannot be answered here.
                context, templates = {"availability": "blocked"}, {}
        elif current["step"] == _MODEL_CHOICE and comparison and comparison["choice"]:
            context, templates = _model_choice_pause(study, declaration, steps, comparison["choice"], value, criterion_measure, copy)
            resolver = templates.pop("_resolver")
        elif current["step"] == _FINAL_TEST and comparison and comparison["final_offer"]:
            context, templates, values = _final_test_pause(spec, workload, declaration, comparison["final_offer"], copy)
        elif current["step"] == _CONCLUSION and comparison and comparison["conclusion"]:
            context, templates, values, conclusion_text = _conclusion_pause(
                study, spec, workload, declaration, steps, comparison["conclusion"], value, copy, glossary, content,
            )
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
            steps = _exploration_read(steps)
            current = steps["current"]
        else:
            context = {"availability": "blocked"}
            templates = {}
        pause = guide.enrich(guide.pause(steps, spec["revision"], context), templates, resolver, facts=facts, values=values)
        if steps["current"] is not None and steps["current"]["step"] == _MODELS and context.get("question"):
            # The Continue that answers the exploration read is the Exploration step's Decision.
            pause["id"] = _TRAIN_EDA
        if quality_locator is not None:
            pause["quality_fold"] = quality_locator
        if data_card_fold is not None:
            pause["data_card_fold"] = data_card_fold
        if conclusion_text is not None:
            # The conclusion's text is recorded as the Decision's option (spec v2 §4.2), beside the restatement.
            pause["conclusion_text"] = conclusion_text
        if automatic_progress and value is None and pause.get("id") == _CONCLUSION and pause.get("kind") == "choice":
            # Only the automation's own read carries it; no read a person sees does.
            pause["automatic_value"] = _automatic_verdict(study, declaration, steps, comparison["conclusion"])
        pause["evidence"] = []
    from . import step_cards

    applied = applied_criterion(declaration, steps)
    workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
    looks = target_looks(study, journal) if look_count is None else look_count
    evidence = step_cards.Evidence(
        study, spec, declaration, workload_id, steps, journal, comparison, criterion_measure, applied, looks,
        _panel_catalogs(),
    )
    if part == "whatif":
        from . import whatif

        models = evidence.models_assessments() or {}
        assessed = {name: model["id"] for name, model in models.items()}
        choice = (comparison or {}).get("choice") or {}
        compared = {}
        if assessed and choice.get("by_candidate"):
            current_fits = comparison["development_assessments"]
            if all(current_fits.get(name) == identifier for name, identifier in assessed.items()):
                compared = whatif.from_comparisons(study, choice["by_candidate"], current_fits, journal)
                assessed.update(current_fits)
        replay = whatif.read(study, assessed, unit=declaration["target_unit"])
        if replay:
            for fit in replay["models"]:
                name = fit["configuration"]
                if name in compared:
                    fit["comparison"] = whatif.comparison_summary(compared[name])
                elif name == "mean_baseline" and "linear" in compared:
                    fit["comparison"] = whatif.comparison_summary(compared["linear"], reference=True)
                if "linear" in compared:
                    fit["draft"] = whatif.draft(compared["linear"], name, declaration["target_unit"])
        return {"schema_version": "journey/1", "language": language, "write_sequence": sequence, "whatif": replay}
    if part in ("path", "cards", "glossary", "data", "evidence", "all"):
        # The panel's path lines (D-627 item 2); the chat's pause read keeps the recorded option, within its byte bound.
        step_cards.path_words(evidence)
    if part == "data":
        return {"schema_version": "journey/1", "language": language, "write_sequence": sequence, **step_cards.data(evidence)}
    if part == "evidence":
        return {"schema_version": "journey/1", "language": language, "write_sequence": sequence, **step_cards.evidence(evidence)}
    final_pill = _final_test_pill(study, declaration, comparison)
    if opening_history:
        if event is not None:
            position, opening = event
            changes = handle.changes_after_opening(study, journal, steps, position, (comparison or {}).get("fit_slots", {}))
            own_opening = _applicable_final_test_openings(study) == [opening["decision_id"]]
            final_pill.update(
                state="changed" if changes or final_pill["state"] == "changed" or not own_opening else "opened",
                opened_at=opening["opened_at"], changed_after=changes,
            )
        elif (pending_opening := (comparison or {}).get("opened")) is not None:
            if not pending_opening["attempts"] and not final_pill["exposures"]:
                final_pill["state"] = "sealed"
    look_count = looks
    deliverables = delivery.states(study, journal)
    path_read = part in ("path", "all")
    handoff = next((entry for entry in deliverables if entry["name"] == "handoff"), None)
    delivery_empty = (
        {"deliverables_empty": evidence.copy["panel"]["page"]["notGeneratedYet"]}
        if opening_history and not deliverables else {}
    )
    cards = {"schema_version": step_cards.SCHEMA, "current": None, "total": steps["total"], "steps": []}
    if part in ("cards", "all"):
        row_card = {"columns": declaration["columns"], "target": declaration["target_column"]}
        select = card_step if part == "cards" else None if step == "current" else step
        cards = step_cards.build(evidence, select=select, data_card=row_card)
    else:
        cards["current"] = step_cards.build(evidence, select="none")["current"]
    screen_glossary = step_cards.glossary(evidence, pause) if part in ("glossary", "all") else {}
    claim = claims.claims(study, steps, declaration, comparison, workload_id) if path_read else None
    revision = {}
    if path_read and revised_criterion is not None:
        revision["criterion_revision"] = {
            "note": "criterion revised after the final test was opened", "status": "exploratory",
            "criterion": revised_criterion,
        }
        if claim is not None:
            claim = {**claim, "conclusion": {**claim["conclusion"], "status": "exploratory"}}
    automation = {}
    review_message = None
    mode = guide.automation_mode(study, spec) if not automatic_progress and part in ("pause", "path", "all") else None
    if mode is None and not automatic_progress and part in ("pause", "path", "all") and any(
        record["author"] == "proxy" and record.get("source") == guide.AUTOMATION_SOURCE for record in decisions.records(study)
    ):
        # Defaults the automation recorded after the person handed the decisions back, in a Study created without an automation.
        mode = guide.AUTOMATION_MODE
    if mode is not None:
        waiting = guide.automation_review_queue(decisions.history(study))
        step_ids = [record["question_id"].removeprefix("journey:") for record in waiting]
        if waiting:
            words = copy["audience"]["guide_status"]
            names = copy["audience"]["decision_words"]
            review_message = words["automatic_to_review"].format(decisions=", ".join(names.get(item, item) for item in step_ids))
            if step == "current" and part in ("pause", "all"):
                review_step = step_ids[0]
                review_row = next(row for row in steps["list"] if row["step"] == review_step)
                proxy = waiting[0]
                revision_id = spec["revision"]
                alternatives = _automatic_review_alternatives(
                    study, spec, declaration, journal, proxy, copy, step_done=review_row["state"] == "done",
                )
                review = {
                    "restatement": words["automatic_review"].format(decision=names.get(review_step, review_step)),
                    "review": True, "cited_ids": [proxy["decision_id"]], **alternatives,
                }
                recorded = proxy["question"].rsplit("\n\n", 1)[0]
                if proxy["option"] != guide.adoption_label():
                    recorded = proxy["option"]
                templates = {"value": {"id": proxy["option_id"], "words": recorded}}
                pause = guide.enrich(guide.pause({**steps, "current": review_row}, revision_id, review), templates, lambda *_: None)
                pause["automatic_review"] = True
                pause["review_queue"] = {"count": len(waiting), "line": review_queue_line(waiting)}
                pause["review_reason"] = ((proxy.get("rationale") or {}).get("texts") or [None])[0]
                if review_step == _FINAL_TEST:
                    pause["change_note"] = FINAL_TEST_REVIEW_NOTE
                if proxy["decision_id"] not in guide.held_decisions(steps["list"], decisions.history(study)):
                    # Its step no longer holds it (the audit's `step_applies` false): it still waits, and the pause says so.
                    pause["no_longer_applies"] = REVIEW_NO_LONGER_APPLIES
            elif part == "pause" and step == step_ids[0] and value is not None:
                proxy = waiting[0]
                if step == _MODEL_CHOICE:
                    alternatives = _automatic_review_alternatives(study, spec, declaration, journal, proxy, copy)
                    choice = next((option for option in alternatives.get("alternatives", ()) if option["id"] == value), None)
                    pause = None
                    if choice is not None:
                        if restatement := choice.get("review_restatement"):
                            context = {"restatement": restatement, "review": True, "cited_ids": proxy["cited_ids"]}
                            templates = {"value": {"id": value, "words": restatement}}
                        else:
                            context, templates = _guide_restated(value, proxy["cited_ids"])
                        row = next(step_row for step_row in steps["list"] if step_row["step"] == step)
                        pause = guide.enrich(guide.pause({**steps, "current": row}, spec["revision"], context), templates, lambda *_: None)
                if pause and pause["kind"] == "decision":
                    pause["automatic_review"] = True
                    pause["cited_ids"] = list(dict.fromkeys([*pause["cited_ids"], proxy["decision_id"]]))
                    for option in pause["options"]:
                        option["recommended"] = False
        automation["automation"] = {"mode": mode, "to_review": [
            {"step": item, "decision_id": record["decision_id"]} for item, record in zip(step_ids, waiting)
        ], "message": review_message}
    hold_message = None
    if part in ("path", "all", "pause"):
        delegated = {record["decision_id"] for record in decisions.records(study) if record.get("source") == guide.DELEGATED_SOURCE}
        holds = {}
        for item in deviations.in_force(study):
            if item.get("source") == guide.CONDITION_SOURCE:
                holds.setdefault(item["cited_ids"][0], []).append({
                    "label": "your condition on hold", "text": item["text"],
                    "declared_deviation_id": item["declared_deviation_id"],
                })
        held_names = []
        for row in steps["list"]:
            decision = row.get("decision") or {}
            identifier = decision.get("decision_id")
            if identifier in delegated:
                decision["basis"] = "delegated"
            if identifier in holds:
                row["holds"] = holds[identifier]
                held_names.append(row["name"])
        if held_names:
            hold_message = copy["audience"]["guide_status"]["open_holds"].format(decisions=", ".join(held_names))
            if step == "current" and part in ("pause", "all"):
                frame = guide.pause(steps, spec["revision"], {"availability": "blocked"})
                pause = guide.enrich(frame, {"digest": [hold_message]}, lambda *_: None)
    in_progress = bool(journal) and journal[-1]["phase"] == write_journal.BEGIN
    fold_key = card_fold.pause_key(pause) if step == "current" and value is None and part in ("pause", "all") and not in_progress else None
    fold_lines = card_fold.fold_lines(evidence, fold_key) if fold_key in card_fold.STEPS_BY_PAUSE else []
    if fold_lines:
        # Like the data card, the card is read with `--part step-card`: the pause read carries only where to find it.
        pause["card_fold"] = {"title": card_fold.TITLE, "write_sequence": sequence}
    if step_card_read:
        if not fold_lines:
            raise _step_card_unavailable()
        current_sequence, updates = write_journal.since(study, sequence)
        if current_sequence != sequence:
            raise write_journal.study_changed(sequence, current_sequence, updates)
        return {"schema_version": card_fold.SCHEMA, "write_sequence": sequence, "title": card_fold.TITLE,
                "segments": card_fold.segments(fold_lines)}
    if delegation and pause is not None:
        pause["delegable"] = step == "current" and value is None and guide.can_delegate(pause)
    if pause is not None and decisions.axes_in_force(study, spec)["guidance_depth"] == decisions.SENIOR:
        pause = _senior(pause)
    return {
        "schema_version": "journey/1",
        "language": language,
        "write_sequence": sequence,
        **automation,
        "steps": steps,
        **({"path_records": step_cards.path_records(evidence)} if part in ("path", "all") else {}),
        "pause": pause,
        **({"revisable_criterion": current_criterion} if part == "pause" and step == _SUCCESS_CRITERION and current_criterion else {}),
        **revision,
        **({"structural_completed": structural_completed} if training_execution and structural_completed else {}),
        **({"training_preparation": training_preparation} if training_execution and training_preparation else {}),
        "cards": cards,
        "todo": handle.todo(study, steps, deliverables, copy),
        # "Since your last visit" comes with the path's parts; the chat's read keeps its bound.
        "since": handle.since(
            study, journal, since if part in ("path", "all") else None, steps,
            json.loads((_CONTENT / "step_order.json").read_bytes()), copy, _catalog("texts")["yaml"]["digest"],
        ),
        # The ledger line is drawn at the foot of the path: it comes with the path's parts.
        "ledger": {"target_looks": look_count, "lines": handle.ledger_lines(
            study, journal, steps, final_pill, look_count, bool(declaration["memberships"].get(PUBLIC_CHECK)),
        ) if part in ("path", "all") else [], **({
            "variants": step_cards.variants(evidence),
            "marks": handle.ledger_marks(study, journal, steps, opening_position if final_pill["state"] != "sealed" else None),
        } if part in ("path", "all") else {})},
        "deliverables": deliverables if path_read else [],
        **delivery_empty,
        "pills": {
            # The chat's read (`--part pause`) keeps its bound: the limits and points come with the path's parts.
            "defensible": claims.defensible(steps, declaration, final_pill, copy, detailed=part in ("path", "all"),
                                            automatic_review=review_message, held_conditions=hold_message),
            "mode": "guided",
            "final_test": final_pill,
        },
        "glossary": screen_glossary,
        **({"notions": step_cards.notions(evidence, screen_glossary)} if part == "all" and opening_history else {}),
        "predictions": step_cards.predictions(evidence) if part == "all" else [],
        **({"brief": step_cards.brief(evidence) if step_cards.now_step(steps) == _DISCOVER_DATA else None} if part == "all" else {}),
        "whatif": None,
        # The old engine said what comes next once every step was done (`next_action.after_study`).
        "after": {"text": copy["after_study"]["handoff"], "handoff": handoff} if path_read and (handoff or steps["current"] is None) else None,
        "claims": claim,
    }


def _guide_restated(value_id: str, cited_ids: Sequence[str] = ()) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    """A value with no fixed old text: the guide writes its restatement in the chat, and the person confirms it.

    Owner decision "A" on chadlis/hypotrail#75 (comment 7282959254), as the old engine's `decide --restatement` took the
    sentence from its caller. The read holds no restatement; `journey answer --restatement` records the guide's.
    """
    return {"restatement_by": "guide", "cited_ids": list(cited_ids)}, {"value": {"id": value_id, "words": ""}}


def _review_measure(study, declaration) -> str:
    history = decisions.history(study, question_id=f"journey:{_ERROR_METRIC}")
    _, applied = guide.step_decisions(history)
    spoken = applied.get(_ERROR_METRIC)
    return error_measure(declaration, spoken["option_id"] if spoken is not None else None)


def _automatic_review_alternatives(study, spec, declaration, journal, proxy, copy, *, step_done: bool = True) -> guide.PauseContext:
    step = proxy["question_id"].removeprefix("journey:")
    selected = proxy["option_id"]
    if step == _MODEL_CHOICE:
        from . import comparison_steps as late

        # A previous review may reopen Development work. The original Model choice
        # can still be reviewed against the comparisons actually cited by the proxy.
        comparisons = {
            entry["tabular"]["models"]["candidate"]["configuration"]
            for entry in late_records(study)
            if entry["comparison_id"] in proxy["cited_ids"]
            and entry.get("tabular", {}).get("models", {}).get("control", {}).get("configuration") == late.BASELINE
        }
        if late.LINEAR not in comparisons:
            return {}
        variants = [kind for kind in declaration["variant_kinds"] if kind in comparisons]
        restatements = copy["comparison_work"]["model_choice"]["restatements"]
        return {"alternatives": [
            {
                "id": name, "label": choice_label(name, variants, copy), "value": name,
                **({"review_restatement": restatements[name]} if name in restatements and name != late.LINEAR else {}),
            }
            for name in (late.LINEAR, *variants, late.BASELINE) if name != selected
        ]}
    if step == _CONCLUSION:
        if not step_done:
            return {}  # another verdict is read back only while the conclusion step is done
        from . import comparison_steps as late

        # After the reference was chosen, the adopting verdict is not offered, as at the conclusion's own pause.
        _, applied = guide.step_decisions(decisions.history(study, question_id=f"journey:{_MODEL_CHOICE}"))
        chosen = applied.get(_MODEL_CHOICE)
        verdicts = _VERDICTS[1:] if chosen is not None and chosen["option_id"] == late.BASELINE else _VERDICTS
        labels = copy["pickers"]["verdicts"]
        return {"alternatives": [
            {"id": verdict, "label": labels[verdict], "value": verdict} for verdict in verdicts if verdict != selected
        ]}
    if step == _SUCCESS_CRITERION:
        measure = _review_measure(study, declaration)
        return {"alternatives": [
            choice for choice in criterion_choices(declaration, measure) if criterion_id(choice["value"]) != selected
        ]}
    if step == _ERROR_METRIC:
        context, _ = _measure_review(declaration, selected)
    elif step == _FEATURE_AVAILABILITY:
        context, _ = _feature_review(spec, declaration)
    elif step == _PREPARATION:
        context, _ = _preparation_review(study, spec, declaration, journal, None, marked_only=True)
    elif step == _MODEL_VARIANT:
        context, _ = _variant_review(study, spec, declaration)
    else:
        return {}
    return {
        "alternatives": [choice for choice in context.get("alternatives", []) if choice["id"] != selected],
        **({"choice_max": context["choice_max"]} if "choice_max" in context else {}),
    }


def _feature_review(spec, workload, value: str | None = None) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    kept, uncertain = feature_availability(workload)
    if (
        spec["workload"] != "auto_mpg" or set(kept) != {"cylinders", "displacement", "horsepower", "weight", "origin"}
        or uncertain != ("acceleration",)
        or workload["prediction_moment"] != "When technical characteristics are fixed, before measuring fuel efficiency"
    ):
        return {"availability": "blocked"}, {}
    proposal = _catalog("texts")["python"]["feature_and_measure_proposals"][_FEATURE_AVAILABILITY]
    default = feature_choice_id(workload, ())
    if value is not None and value != default:
        # Keeping the uncertain column has no fixed old text (D-620): the guide restates it.
        if value != feature_choice_id(workload, uncertain):
            raise study_write.invalid_arguments("That value is unavailable for the available variables.", study_write.JOURNEY)
        return _guide_restated(value)
    words = _catalog("texts")["panel"]["junior"]["value"][_FEATURE_AVAILABILITY]["uncertain_kept"]["template"]
    alternative = {
        "id": feature_choice_id(workload, uncertain), "value": list(uncertain),
        "label": words.format(count=len(uncertain), columns=", ".join(uncertain)),
    }
    return {"restatement": proposal, "alternatives": [alternative]}, {"value": {"id": default, "words": proposal}}


def _declared_counts(spec, workload, declaration) -> dict[str, NamedValue]:
    """The frozen declaration's counts, available before the split or the final test runs."""
    workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
    counts = declaration["memberships"]
    return {
        "development_rows": CitedValue(counts[DEV], f"memberships.{DEV}", workload_id, "int"),
        "folds": CitedValue(counts["folds"], "memberships.folds", workload_id, "int"),
        "sealed_rows": CitedValue(counts[PUBLIC_CHECK], f"memberships.{PUBLIC_CHECK}", workload_id, "int"),
    }


def _discover_digest(declaration, copy) -> list[str]:
    """The old step-0 digest of the data card: the development rows, the sealed final test, the target, what the card shows."""
    from .explore import SAMPLE_ROWS

    zero = copy["legacy_zero_copy"]
    card = copy["guide"]["data_card"]
    # The "int" format groups thousands, as the old `{development_rows:,}` did; a slot takes a bare name.
    counted = zero["discover_with_count"].replace("{development_rows:,}", "{development_rows}")
    target = card["target"].format(target=declaration["target_column"], target_suffix=f' ({declaration["target_unit"]})')
    # The old digest wrote the sample's size in words: "eight development rows".
    rows_in_words = {8: "eight"}[SAMPLE_ROWS]
    return [
        zero["discover_prefix"] + counted, card["sealed"], target,
        card["explanation"].format(sample_rows_in_words=rows_in_words),
    ]


def _senior(pause: dict) -> dict:
    """The pause as the senior guidance depth serves it: without the data card fold and without "Explain first" among its options,
    each removed whole, every other text the junior's unchanged; `guidance_depth` tells the guide to leave out its own teaching texts."""
    kept = {key: value for key, value in pause.items() if key != "data_card_fold"}
    kept["options"] = [option for option in pause["options"] if option["id"] != "explain"]
    return {**kept, "guidance_depth": decisions.SENIOR}


def _data_card_fold(spec, workload, declaration, copy, facts) -> dict:
    """Step 1's data card, as the old `data --format text` laid it out: the frozen Workload's counts and columns, and the
    ported "One row" sentence of the Auto MPG data source.

    No record holds the development rows' per-column counts, repeated groups or sample before the step's Continue, and
    the Workload declares no column description: the card leaves out those lines and the descriptions after each name.
    """
    from .step_cards import column_count

    card = copy["data_card_text"]
    labels = card["labels"]
    columns = declaration["columns"]
    target = declaration["target_column"]
    workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
    values = {
        **_declared_counts(spec, workload, declaration),
        "columns": column_count(declaration, workload_id),
    }
    unit = {"value": facts["observation_unit"]} if facts else {}
    lines: list[list[Segment]] = [
        [{"text": card["observation"].format_map(card_observation_fields(unit, labels))}],
        fill(labels["development"].replace("{rows}", "{development_rows}"), lambda *_: None, values=values),
        [{"text": card["target"].removesuffix(": {description}").format(
            target_label=labels["target"], column=target, unit_label=labels["in"], unit=declaration["target_unit"],
        )}],
        fill(card["sealed_partition"], lambda *_: None, values=values),
    ]
    groups: dict[str, list[str]] = {}
    for name, column in columns.items():
        groups.setdefault(column.get("group") or copy["data_drawer"]["ungrouped"], []).append(name)
    for group, names in groups.items():
        lines += [[], [{"text": card["dictionary_group"].format_map(card_dictionary_group_fields({"group": group}))}]]
        for name in names:
            column = columns[name]
            unit_suffix = f', {column["unit"]}' if column.get("unit") else ""
            text = [card["variable"].removesuffix(": {description}").format(
                name=name, type=column["type"], unit_suffix=unit_suffix, role=column["role"],
            )]
            if column["role"] == "feature":
                text.append(card["availability"].format_map(card_availability_fields(column["availability"], labels)))
            if special := column.get("special_missing"):
                fields = card_special_fields({**special, "n_rows": None}, labels)
                text.append(card["special"].removesuffix(" ({rows} {rows_label})").format_map(fields))
            lines.append([{"text": "\n".join(text)}])
    segments: list[Segment] = []
    for index, line in enumerate(lines):
        for segment in [{"text": "\n"}] * bool(index) + line:
            if segments and "record_id" not in segment and "record_id" not in segments[-1]:
                segments[-1] = {"text": segments[-1]["text"] + segment["text"]}
            else:
                segments.append(segment)
    return {"title": card["fold_title"], "text": segments}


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
    # The other declared measures, labelled with the old panel's value words: what "Change something" offers.
    words = _catalog("texts")["panel"]["junior"]["value"]["measure"]
    alternatives = [
        {"id": other, "label": words[other], "value": other} for other in workload["error_metrics"] if other != measure
    ]
    return {"restatement": proposal, "alternatives": alternatives}, {"value": {"id": measure, "words": proposal}}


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


def _preparation_draft(study, spec, workload, evidence):
    quality, distributions = evidence
    sample = next((entry["ref"] for entry in spec["artifacts"] if entry["ref"]["role"] == SAMPLING_ROLE), None)
    order = canonical.loads(artifacts.read_verified(study, sample))["columns"] if sample is not None else None
    feature_history = decisions.history(study, question_id=f"journey:{_FEATURE_AVAILABILITY}")
    kept_uncertain = applied_uncertain_features(workload, feature_history)
    draft = preprocessing_draft(workload, quality, distributions, kept_uncertain=kept_uncertain, column_order=order)
    return draft, kept_uncertain


def _data_card_unavailable() -> InvalidInputError:
    return InvalidInputError("NO_DATA_CARD", "The current pause has no data card fold.", stage="journey")


def _step_card_unavailable() -> InvalidInputError:
    return InvalidInputError("NO_STEP_CARD", "The current pause has no step card fold.", stage="journey")


def _quality_unavailable() -> InvalidInputError:
    return InvalidInputError(
        "NO_PREPARATION_QUALITY", "The current Preparation pause has no Quality fold.", stage="journey",
    )


def _read_preparation_quality(study, spec, workload, evidence, sequence, part, copy) -> dict:
    (identifier, record), _ = evidence
    profile = record["values"]
    if "preparation_rules" not in profile:
        raise _quality_unavailable()
    draft, kept_uncertain = _preparation_draft(study, spec, workload, evidence)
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
    study, spec, workload, evidence, selected, *, include_digest: bool = False,
) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    quality, distributions = evidence
    draft, _ = _preparation_draft(study, spec, workload, evidence)
    copy = _catalog("texts")["python"]
    # The fixed preparation is the comparison option. The reference has no restatement that adopts it.
    decision_id = "draft"
    reasons = draft["reasons"]
    if not draft["drafted"]:
        return {"availability": "blocked"}, {}
    if len(reasons) == 1 and reasons[0]["rule"] == "signed_log":
        proposal = copy["preparation"]["signed_log_proposal"].format(feature=reasons[0]["column"])
    else:
        return {"availability": "blocked"}, {}
    cited_ids = [quality[0], *(identifier for identifier, _ in distributions.values())]
    if selected == "default":
        # The old engine has no restatement that adopts the default (its comparison option): the guide restates it.
        return _guide_restated("default", cited_ids)
    if selected not in (None, decision_id):
        raise study_write.invalid_arguments("That value is unavailable for the preparation.", study_write.JOURNEY)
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
    # The default, without transformation, is what "Change something" offers instead (OD-1, option A′).
    alternative, = draft["alternatives"]
    choice = {"id": "default", "label": alternative["label"], "value": "default"}
    return {"restatement": proposal, "cited_ids": cited_ids, "alternatives": [choice]}, templates


def _variant_review(study, spec, workload, value: str | None = None) -> tuple[guide.PauseContext, guide.PauseTemplates]:
    from .variants import MAX_VARIANTS, read_selection, variant_choice_id

    read = read_selection(study, spec, workload)
    draft = read["draft"]
    if not draft:
        return {"availability": "blocked"}, {}
    copy = _catalog("texts")["python"]
    identifier = variant_choice_id(workload, draft)
    features = read["nonlinear_features"]
    cited_ids = list(read["cited_ids"])
    composed = draft == ("ridge_nested_cv", "ebm") and features
    if value is not None and (draft != ("ridge_nested_cv",) or value != identifier) and not composed:
        raise study_write.invalid_arguments("That value is unavailable for the variants.", study_write.JOURNEY)
    if composed:
        if value is not None and value != identifier:
            _composed_variants(workload, _used_variants(study, spec), value)
            # A set other than the draft has no fixed old text: the guide restates it.
            return _guide_restated(value, cited_ids)
        last = copy["trials"]["last_separator"]
        names = last.join((", ".join(features[:-1]), features[-1])) if len(features) > 1 else features[0]
        proposal = copy["trials"]["tuned_ebm_proposal"].format(features=names)
        # The declared kinds, from which the person composes another set of at most three (OD-1, option A′).
        alternatives = [
            {"id": kind, "label": variant_change(kind, copy), "value": kind}
            for kind in workload["variant_kinds"] if variant_change(kind, copy) is not None
        ]
        return {"restatement": proposal, "cited_ids": cited_ids, "alternatives": alternatives, "choice_max": MAX_VARIANTS}, {
            "value": {"id": identifier, "words": proposal}, "_draft": tuple(draft), "_signal": names,
        }
    if draft != ("ridge_nested_cv",):
        return {"availability": "blocked"}, {}
    if value is not None:
        # The tuned ridge alone has no fixed old text (D-620): the guide restates it.
        return _guide_restated(identifier, cited_ids)
    option = {"id": identifier, "label": copy["trials"]["tuned"], "value": draft, "recommended": True}
    return {"question": copy["pickers"]["questions"][_MODEL_VARIANT], "choice_options": [option], "cited_ids": cited_ids}, {}


def _used_variants(study, spec) -> frozenset[str]:
    from ...core import study as layout
    from .variants import used_variants

    return used_variants(spec, (layout.read_manifest(study, identifier) for identifier in layout.attempt_ids(study)))


def _composed_variants(workload: Mapping, used: Collection[str], value: str) -> tuple[str, ...]:
    """The variant set a value names: one to three distinct declared kinds, in the declared order, within this revision's slots."""
    from .variants import MAX_VARIANTS, variant_choice_id

    unavailable = study_write.invalid_arguments("That set is not one of the declared variants.", study_write.JOURNEY)
    try:
        selection = json.loads(value.removeprefix("variants:")) if value.startswith("variants:") else None
        if not isinstance(selection, list) or variant_choice_id(workload, selection) != value:
            raise unavailable
    except ValueError:
        raise unavailable from None
    declared = list(workload["variant_kinds"])
    if [declared.index(kind) for kind in selection] != sorted(declared.index(kind) for kind in selection):
        raise study_write.invalid_arguments("Give the variants in the declared order.", study_write.JOURNEY)
    if len(set(used) | set(selection)) > MAX_VARIANTS:
        raise study_write.invalid_arguments(
            "That set is over the variant limit for this revision: choose fewer new variants.", study_write.JOURNEY,
        )
    return tuple(selection)


def _late_decision(study, step: str, after: int, cited: Sequence[str]) -> dict | None:
    """The applicable Decision of `step` recorded after `after` and citing every record in `cited`, as the latest one."""
    history = [row for row in decisions.history(study, question_id=f"journey:{step}") if row["write_sequence"] > after]
    latest, applicable = guide.step_decisions(history)
    adopted = applicable.get(step)
    if adopted is None or adopted is not latest[step] or not set(cited) <= set(adopted["cited_ids"]):
        return None
    return {**adopted, "applies": True, "level": decisions.level(adopted)}


def _comparison_steps(study, spec, declaration, journal, continued, measure, copy) -> dict:
    """Steps 10 to 12 once the Exploration's Continue applies: completion, Decisions, pending work and panel lines.

    Models fit and score the reference and the linear model after that Continue. Variants waits for its Decision, then
    fits and scores the adopted variants after it. Model choice compares each candidate with the reference after the
    Variants Decision, then waits for its own Decision, which must cite every one of those development Comparisons.
    """
    from . import comparison_steps as late
    from .variants import applied_variants

    work = copy["comparison_work"]
    found = {
        "decisions": [], "completion": {}, "work": {}, "panel": {}, "variant_offer": None, "choice": None,
        "final_offer": None, "conclusion": None, "opened": None, "fit_slots": {},
    }
    if measure is None:
        return found

    def pending(commands, lines):
        return {"text": [{"text": late.as_text(lines)}], "commands": commands}

    recorded = late.written_after(journal, continued["write_sequence"])
    models = late.fit_progress(
        study, spec, late.MODELS, recorded, measure, {late.BASELINE: ("", ""), late.LINEAR: tuple(work["models"]["progress"])},
    )
    found["fit_slots"].update(
        (slot, models.fitted[name].attempt_id) for name, slot in ((late.BASELINE, "fit.baseline"), (late.LINEAR, "fit.linear"))
        if name in models.fitted
    )
    scored = [models.fitted[name].assessment_id for name in late.MODELS if name in models.fitted and models.fitted[name].assessment_id]
    found["completion"][_MODELS] = {"complete": models.complete, "results": scored}
    if not models.complete:
        found["work"][_MODELS] = pending(models.commands, models.lines)
        return found
    found["panel"][_MODELS] = work["models"]["panel"]
    models_written = max(recorded[identifier] for identifier in scored)
    adopted = _late_decision(study, _MODEL_VARIANT, models_written, scored)
    selected = applied_variants(declaration, [adopted]) if adopted is not None else ()
    if not selected:
        found["variant_offer"] = {"measure": measure, "lines": work["variants"]["progress"]}
        return found
    found["decisions"].append(adopted)
    after_variants = late.written_after(journal, adopted["write_sequence"])
    lines = _variant_progress(copy, len(selected))
    variants = late.fit_progress(
        study, spec, selected, after_variants, measure,
        {name: ("", lines[index]) for index, name in enumerate(selected)},
    )
    found["fit_slots"].update(
        ("fit.variant" if index == 1 else f"fit.variant:{index}", variants.fitted[name].attempt_id)
        for index, name in enumerate(selected, 1) if name in variants.fitted
    )
    variant_results = [variants.fitted[name].assessment_id for name in selected if name in variants.fitted and variants.fitted[name].assessment_id]
    found["completion"][_MODEL_VARIANT] = {"complete": variants.complete, "results": variant_results}
    if not variants.complete:
        found["work"][_MODEL_VARIANT] = pending(variants.commands, variants.lines)
        return found
    found["panel"][_MODEL_VARIANT] = work["variants"]["panel"]
    baseline = models.fitted[late.BASELINE].assessment_id
    candidates = {late.LINEAR: models.fitted[late.LINEAR].assessment_id, **{name: variants.fitted[name].assessment_id for name in selected}}
    compared = late.comparisons(study, baseline, candidates, after_variants)
    commands = late.comparison_commands(baseline, candidates, compared)
    ordered = [compared[name] for name in candidates if name in compared]
    found["completion"][_MODEL_CHOICE] = {"complete": not commands, "results": ordered}
    if commands:
        progress = work["model_choice"]["progress"]
        every = [progress[0], *([""] * (len(candidates) - 2)), progress[-1]] if len(candidates) > 1 else [progress[0]]
        remaining = [every[index] for index, name in enumerate(candidates) if name not in compared]
        found["work"][_MODEL_CHOICE] = pending(commands, remaining)
        return found
    found["choice"] = {"comparisons": ordered, "by_candidate": compared, "variants": selected}
    found["development_assessments"] = {late.BASELINE: baseline, **candidates}
    chosen = _late_decision(study, _MODEL_CHOICE, max(after_variants[identifier] for identifier in ordered), ordered)
    if chosen is not None and chosen["option_id"] == late.BASELINE:
        # Choosing the reference opens nothing: the old engine's final test is optional, and a study that keeps the
        # reference concludes `keep_baseline` or `inconclusive` without it (`preconditions.adoption_missing`).
        found["decisions"].append(chosen)
        found["skipped"] = (_FINAL_TEST,)
        found["completion"][_FINAL_TEST] = {"complete": True, "results": []}
        found["completion"][_CONCLUSION] = {"complete": True, "results": list(ordered)}
        found["conclusion"] = {"configuration": late.BASELINE, "assessments": [], "comparison": None, "cited": list(ordered)}
        concluded = _late_decision(study, _CONCLUSION, chosen["write_sequence"], ordered)
        if concluded is not None and concluded["option_id"] in _VERDICTS[1:]:
            found["decisions"].append(concluded)
        return found
    if chosen is None or chosen["option_id"] not in (late.LINEAR, *selected):
        return found
    found["decisions"].append(chosen)
    configuration = chosen["option_id"]
    development = {**models.fitted, **variants.fitted}[configuration].attempt_id
    found["final_offer"] = {"configuration": configuration, "attempt": development, "measure": measure}
    opening = final_test.opening(study, spec, declaration)
    opened = _late_decision(study, _FINAL_TEST, chosen["write_sequence"], [development])
    if opening is None or opened is None or opened["decision_id"] != opening.decision_id:
        return found
    found["decisions"].append(opened)
    after_opening = late.written_after(journal, opened["write_sequence"])
    pair = (late.BASELINE, configuration)
    final = late.fit_progress(
        study, spec, pair, after_opening, measure, {configuration: ("", ""), late.BASELINE: ("", "")}, partition=PUBLIC_CHECK,
    )
    assessed = [final.fitted[name].assessment_id for name in pair if name in final.fitted and final.fitted[name].assessment_id]
    commands = list(final.commands)
    if not assessed:
        commands.append({"command": "compare", "arguments": []})  # the two Assessments this advance makes
    compared = {}
    if final.complete:
        baseline_final = final.fitted[late.BASELINE].assessment_id
        compared = late.comparisons(study, baseline_final, {configuration: final.fitted[configuration].assessment_id}, after_opening)
        commands = late.comparison_commands(baseline_final, {configuration: final.fitted[configuration].assessment_id}, compared)
    results = [*assessed, *compared.values()]
    found["opened"] = {"attempts": [final.fitted[name].attempt_id for name in pair if name in final.fitted], "results": results}
    found["completion"][_FINAL_TEST] = {"complete": not commands, "results": results}
    if commands:
        progress = copy["conclusion_work"]["final_test"]["progress"]
        found["work"][_FINAL_TEST] = pending(commands, [*([""] * (len(commands) - 1)), progress])
        return found
    found["panel"][_FINAL_TEST] = copy["conclusion_work"]["final_test"]["panel"]
    found["completion"][_CONCLUSION] = {"complete": True, "results": results}
    found["conclusion"] = {
        "configuration": configuration, "assessments": assessed, "comparison": compared[configuration],
        "cited": [*assessed, compared[configuration]],
    }
    concluded = _late_decision(study, _CONCLUSION, max(after_opening[identifier] for identifier in results), results)
    if concluded is not None and concluded["option_id"] in _VERDICTS:
        found["decisions"].append(concluded)
    return found


def _variant_progress(copy: Mapping, count: int) -> list[str]:
    """The progress line of each variant's fit. The twin has the first two; a third is the second's line with the old
    engine's words for the third variant model (`audience.activity_words`)."""
    lines = list(copy["comparison_work"]["variants"]["progress"])
    ordinals = copy["audience"]["activity_variants"]
    while len(lines) < count:
        lines.append(lines[1].replace(ordinals["2"], ordinals[str(len(lines) + 1)], 1))
    return lines[:max(count, len(lines))]


def _variant_templates(context, offer, copy) -> dict:
    """The Variants digest, proposal and the fits the adoption starts, for the drafted pair (state 12 of the approved twin)."""
    from . import comparison_steps as late

    guide_copy = copy["guide"]
    preparation = copy["preparation"]
    signal = copy["comparison_work"]["variants"]["signal"].format(features=context.pop("_signal", ""))
    draft = context.pop("_draft", ())
    reason = preparation["ebm_recommendation"].format(signal=signal)
    lines = _variant_progress(copy, len(draft))
    scoring = [f"--scorer={late.scorer_id(offer['measure'])}", f"--references={late.assess.REFERENCES_ID}"]
    commands, shown = [], []
    for index, name in enumerate(draft):
        commands += [
            {"command": "run", "arguments": ["ml", f"--config={name}", f"--partition={DEV}"]},
            {"command": "assess", "arguments": list(scoring)},
        ]
        shown += ["", lines[index]]
    return {
        "digest": [
            guide_copy["decision_summary"][_MODEL_VARIANT], guide_copy["recommendation"].format(reason=reason),
            preparation["family_summary"], copy["trials"]["advice"]["shortlist.try_nonlinear"],
        ],
        "proposal": _guided_proposal(_MODEL_VARIANT, context["restatement"], copy),
        "then": {"text": late.as_text(shown), "commands": commands},
    }


def _applicable_final_test_openings(study) -> list[str]:
    return [
        row["decision_id"] for row in decisions.history(study, question_id=final_test.QUESTION_ID)
        if row["applies"] and row["author"] == "human"
    ]


def _final_test_pill(study, declaration, comparison) -> dict:
    """G-7: "opened" while one opening applies and every Exposure is one of its writes; "changed" otherwise once opened."""
    from ...core import exposure

    entries = exposure.entries(study)
    state = "sealed"
    opened = (comparison or {}).get("opened")
    if opened is not None:
        own = {*opened["attempts"], *opened["results"]}
        written = all(
            set(entry["attempt_ids"]) | set(entry["assessment_ids"]) | set(entry["comparison_ids"]) <= own for entry in entries
        )
        state = "opened" if len(_applicable_final_test_openings(study)) == 1 and written else "changed"
    elif entries:
        state = "changed"
    return {"state": state, "rows": declaration["memberships"][PUBLIC_CHECK], "exposures": len(entries)}


def _sealed_value(spec, workload, declaration) -> CitedValue:
    """The declared count of final-test rows, a frozen fact of the Workload, citable before the opening."""
    workload_id = next(entry["artifact_id"] for entry in spec["artifacts"] if entry["ref"] == workload)
    return CitedValue(declaration["memberships"][PUBLIC_CHECK], f"memberships.{PUBLIC_CHECK}", workload_id, "int")


def _final_test_pause(spec, workload, declaration, offer, copy):
    """Step 13: the proposal to open the final test once, for the chosen model (state 16 of the approved twin).

    The approved restatement names the linear model; another chosen model is restated by the guide (owner decision "A").
    The proposal cites the chosen Configuration's development run, which is how the opening names it (T18).
    """
    from . import comparison_steps as late

    approved = copy["conclusion_work"]["final_test"]
    guide_copy = copy["guide"]
    values = {"sealed_rows": _sealed_value(spec, workload, declaration)}
    restatement = approved["restatement"]
    reason = f'{guide_copy["recommendation_reasons"][_FINAL_TEST]} {guide_copy["decision_summary"]["final_count"]}'
    scoring = [f"--scorer={late.scorer_id(offer['measure'])}", f"--references={late.assess.REFERENCES_ID}"]
    # The reference first, so that the comparison of the two Assessments just made takes it as Control.
    commands = [
        {"command": "run", "arguments": ["ml", f"--config={late.BASELINE}", f"--partition={PUBLIC_CHECK}"]},
        {"command": "assess", "arguments": list(scoring)},
        {"command": "run", "arguments": ["ml", f"--config={offer['configuration']}", f"--partition={PUBLIC_CHECK}"]},
        {"command": "assess", "arguments": list(scoring)},
        {"command": "compare", "arguments": []},
    ]
    templates = {
        "digest": [guide_copy["decision_summary"][_FINAL_TEST], guide_copy["recommendation"].format(reason=reason)],
        "value": {"id": FINAL_TEST_VALUE, "words": restatement},
        "proposal": _guided_proposal(_FINAL_TEST, restatement, copy),
        "then": {"text": late.as_text(["", "", "", "", approved["progress"]]), "commands": commands},
    }
    if offer["configuration"] != late.LINEAR:
        # The fixed sentence names the linear model: another chosen model is restated by the guide (owner decision "A").
        context, guided = _guide_restated(FINAL_TEST_VALUE, [offer["attempt"]])
        return context, {**templates, **guided, "proposal": None}, values
    return {"restatement": restatement, "cited_ids": [offer["attempt"]]}, templates, values


def _final_records(study, conclusion) -> tuple[dict, dict]:
    from ...core import study as layout

    record = next(item for item in layout.comparison_records(study) if item["comparison_id"] == conclusion["comparison"])
    return record, record["tabular"]["models"]["candidate"]


def _final_criterion(study, declaration, steps, conclusion) -> str:
    record, _ = _final_records(study, conclusion)
    criterion = applied_criterion(declaration, steps)
    return criterion_assessment(criterion, record, configuration=conclusion["configuration"])["status"]


def _criterion_line(state: str, population: str, copy) -> str:
    status = copy["guide"]["criterion_status"]
    return status["line"].format(status=status[state], population=status[population]) if state in ("met", "not_met") else ""


def _conclusion_pause(study, spec, workload, declaration, steps, conclusion, value, copy, glossary, content):
    """Step 14: the verdict picker, or the proposal for one verdict, from the final Assessments and Comparison.

    After the reference was chosen the final test stays sealed: only `keep_baseline` and `inconclusive` are offered, as
    the old engine's adopting verdict needs a chosen model and the opened final test (`preconditions`).
    """
    approved = copy["conclusion_work"]["conclusion"]
    sealed = conclusion["comparison"] is None
    cited = list(conclusion["cited"])
    values = {"sealed_rows": _sealed_value(spec, workload, declaration)}
    state, metric = None, None
    if not sealed:
        record, candidate = _final_records(study, conclusion)
        state = _final_criterion(study, declaration, steps, conclusion)
        metric = next(row for row in steps["list"] if row["step"] == _ERROR_METRIC)["decision"]["option_id"]
        values["final_mae"] = CitedValue(candidate[metric], f"tabular.models.candidate.{metric}", record["comparison_id"], "f2")
    verdicts = _VERDICTS[1:] if sealed else _VERDICTS
    if value is None:
        term = glossary["confirmed_decision"]
        explanation = content["steps"][_CONCLUSION]
        digest = copy["guide"]["decision_summary"][_CONCLUSION]
        if not sealed and (line := _criterion_line(state, "final", copy)):
            digest = f"{digest} {line}"
        options = [{"id": verdict, "label": copy["pickers"]["verdicts"][verdict], "value": verdict} for verdict in verdicts]
        return (
            {"question": copy["pickers"]["questions"][_CONCLUSION], "choice_options": options, "cited_ids": cited},
            {
                "digest": [digest],
                "explain": [
                    f'**{term["term"]}**: {term["definition"]}',
                    *(explanation[key] for key in ("context", "method", "interpretation", "consequence")),
                ],
            },
            values, None,
        )
    if value not in verdicts:
        raise study_write.invalid_arguments("That verdict is not offered in this journey.", study_write.JOURNEY)
    template = approved["restatements"][value]
    if value == "adopt_model" and (conclusion["configuration"] != "linear" or state != "met" or metric != "mae"):
        # The fixed sentence names the linear model, its MAE and the criterion met: the guide restates any other
        # adoption (owner decision "A"), and its sentence is then the conclusion's text.
        context, templates = _guide_restated(value, cited)
        return context, templates, values, None
    shown = {name: fmt_number(item.value, item.format) for name, item in values.items()}
    restatement = template.format(**shown)
    text = approved["text"].format(**shown) if value == "adopt_model" else restatement
    return (
        {"restatement": restatement, "cited_ids": cited},
        {
            "value": {"id": value, "words": template},
            "proposal": _guided_proposal(_CONCLUSION, restatement, copy),
        },
        values, text,
    )


def _automatic_verdict(study, declaration, steps, conclusion) -> str | None:
    """The verdict the automation records at the conclusion, from the criterion fixed in advance as the final test assessed it: the
    reference when it was chosen or the criterion is not met, the linear model when the criterion is met and the engine has its sentence,
    inconclusive when the criterion is neither met nor not met; None, where the guide would have to restate an adoption."""
    if conclusion["comparison"] is None:
        return "keep_baseline"
    state = _final_criterion(study, declaration, steps, conclusion)
    metric = next(row for row in steps["list"] if row["step"] == _ERROR_METRIC)["decision"]["option_id"]
    if state == "met":
        return "adopt_model" if conclusion["configuration"] == "linear" and metric == "mae" else None
    return "keep_baseline" if state == "not_met" else "inconclusive"


def _finished_digest(study, declaration, steps, conclusion, copy) -> str:
    """The end: the old engine's closing sentence, then the criterion's state on the final test (state 18)."""
    done = copy["audience"]["guide_status"]["done"]
    if conclusion["comparison"] is None:
        return done
    line = _criterion_line(_final_criterion(study, declaration, steps, conclusion), "final", copy)
    return f"{done} {line}" if line else done


def choice_label(name: str, selected: Sequence[str], copy: Mapping) -> str:
    """A model in the person's words, as the old engine's junior._model_label composes it."""
    from .variants import declared_variant

    words = copy["audience"]["model_words"]
    if name in ("linear", "mean_baseline"):
        text = words["fit.linear" if name == "linear" else "fit.baseline"]
        return text[:1].upper() + text[1:]
    pickers = copy["pickers"]["model_variant"]
    index = selected.index(name)
    head = pickers["ordered"][index] if len(selected) > 1 else pickers["single"]
    change = variant_change(name, copy)
    return pickers["detail"].format(label=head, change=change) if change else head


def variant_change(name: str, copy: Mapping) -> str | None:
    """What a variant kind changes, in the old engine's words, or None for a kind it has no words for."""
    trials = copy["trials"]
    kind = name.split(":", 1)[0]
    change = {
        "ridge_nested_cv": trials["tuned"], "ridge_stronger": trials["regularisation"]["strong"],
        "ridge_weaker": trials["regularisation"]["weak"],
    }.get(kind) or trials["family"].get(kind)
    if change is None and kind == "drop_group":
        change = trials["drop_group"].format(group=name.split(":", 1)[1])
    return change


# The old engine's slots of the step 12 explanation, bound to the development Comparison of the linear model.
_MODEL_CHOICE_SLOTS = {
    "models.[fit.linear].mae": "tabular.models.candidate.mae",
    "models.[fit.baseline].mae": "tabular.models.control.mae",
    "deltas.[fit.linear].mae.point": "tabular.differences.mae.point",
    "deltas.[fit.linear].mae.low": "tabular.differences.mae.low",
    "deltas.[fit.linear].mae.high": "tabular.differences.mae.high",
    "models.[fit.linear].mean_residual": "tabular.models.candidate.mean_residual",
}


def _model_choice_explain(study, choice, declaration) -> tuple[list[str], object]:
    """Step 12's "Explain first": the old engine's fixed text (term, context, method, interpretation, consequence).

    Its figures are cited from the linear model's development Comparison. For the approved Auto MPG Workload, the intended use
    and the interpretation's literal spacing around each figure are the approved twin's (as step 1's observation unit and
    step 9's interpretation are, D-517); any other Workload gets the old text with its own fallback, "not stated by the case".
    """
    from . import comparison_steps as late

    record = next(item for item in late_records(study) if item["comparison_id"] == choice["by_candidate"][late.LINEAR])
    term = _catalog("glossary")["terms"]["mae"]
    explanation = model_choice_explanation(declaration)
    example = term["cited_example"].replace("<unit>", declaration["target_unit"])
    return [
        f'**{term["term"]}**: {term["definition"]} {example}',
        *(explanation[key] for key in ("context", "method", "interpretation", "consequence")),
    ], _model_choice_resolver(record)


def model_choice_explanation(declaration: Mapping) -> dict:
    """Step 12's explanation templates: the twin's intended use and spacing for Auto MPG, the old text elsewhere."""
    explanation = dict(_catalog("steps")["steps"][_MODEL_CHOICE])
    if declaration["data_source"] == AUTO_MPG_DATA_SOURCE:
        approved = _catalog("texts")["python"]["comparison_work"]["model_choice"]
        explanation["context"] = re.sub(r"\{\{fact:intended_use\|[^}]*\}\}", lambda _: approved["intended_use"], explanation["context"])
        explanation["interpretation"] = approved["interpretation"]
    return explanation


def _model_choice_resolver(record):
    def resolve(kind, name, source):
        path = _MODEL_CHOICE_SLOTS.get(source) if kind == "slot" and name == "evaluate.regression" else None
        if path is None:
            return Unavailable.MISSING
        value = record
        for key in path.split("."):
            value = value.get(key) if isinstance(value, Mapping) else None
        if type(value) not in (int, float) or not isfinite(value):
            return Unavailable.MISSING
        return CitedValue(value, path, record["comparison_id"])

    return resolve


def _model_choice_pause(study, declaration, steps, choice, value, measure, copy):
    """The Model choice picker, or the proposal for one picked model, from the recorded development Comparisons."""
    from . import comparison, comparison_steps as late

    selected = choice["variants"]
    names = [late.LINEAR, *selected, late.BASELINE]
    cited = list(choice["comparisons"])
    explain, resolver = _model_choice_explain(study, choice, declaration)
    if value is None:
        criterion = applied_criterion(declaration, steps)
        linear = next(
            (record for record in late_records(study) if record["comparison_id"] == choice["by_candidate"][late.LINEAR]), None,
        )
        state = criterion_assessment(criterion, linear, configuration=late.LINEAR)["status"]
        status = copy["guide"]["criterion_status"]
        digest = copy["guide"]["decision_summary"][_MODEL_CHOICE]
        if state in ("met", "not_met"):
            digest += " " + status["line"].format(status=status[state], population=status["development"])
        options = [{"id": name, "label": choice_label(name, selected, copy), "value": name} for name in names]
        return (
            {"question": copy["pickers"]["questions"][_MODEL_CHOICE], "choice_options": options, "cited_ids": cited},
            {"digest": [digest], "explain": explain, "_resolver": resolver},
        )
    if value not in names:
        raise study_write.invalid_arguments("That model is not offered in this journey.", study_write.JOURNEY)
    restatements = copy["comparison_work"]["model_choice"]["restatements"]
    # The old engine's fixed texts are used word for word; a model without one is restated by the guide in the chat
    # (owner decision "A", chadlis/hypotrail#75 comment 7282959254, which lifts D-630).
    restatement = restatements.get(value)
    picked = None
    if value == late.LINEAR and restatement is not None:
        picked = (comparison.selection(study, cited, metric=measure).get("one_se") or {}).get("pick")
    elif restatement is not None and value != late.BASELINE:
        # Only to know whether the rule picks this model: a read that fails keeps the twin's mark, as before #588.
        try:
            picked = (comparison.selection(study, cited, metric=measure).get("one_se") or {}).get("pick")
        except Exception:
            picked = None
    if value == late.LINEAR and restatement is not None:
        # The approved sentence claims the one-standard-error pick and the criterion met on the development rows.
        criterion = applied_criterion(declaration, steps)
        linear = next(record for record in late_records(study) if record["comparison_id"] == choice["by_candidate"][late.LINEAR])
        if picked != late.LINEAR or criterion_assessment(criterion, linear, configuration=late.LINEAR)["status"] != "met":
            restatement = None
    if restatement is None:
        context, templates = _guide_restated(value, cited)
        return context, {**templates, "explain": explain, "_resolver": resolver}
    # The twin marked "I adopt this decision" recommended for every model; the owner's demo found it marked on a candidate
    # the one-standard-error rule did not pick (#588 item 3). A candidate keeps the mark only when the rule picks it; the
    # mean baseline, which the rule does not rank, keeps the twin's mark.
    unrecommended = value != late.BASELINE and picked is not None and picked != value
    return (
        {"restatement": restatement, "cited_ids": cited, **({"unrecommended": True} if unrecommended else {})},
        {
            "value": {"id": value, "words": restatement}, "proposal": _guided_proposal(_MODEL_CHOICE, restatement, copy),
            "explain": explain, "_resolver": resolver,
        },
    )


def late_records(study) -> list[dict]:
    from ...core import study as layout

    return layout.comparison_records(study)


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
    """Bind the Decision at which the automatic decision authority stopped."""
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


def automatic_decision_rationale() -> str:
    """The engine's reason for a value the automation records, as the ported texts give it."""
    return _catalog("texts")["python"]["automation"]["decision"]["rationale"]


# The opening of the final test is reviewed in the person's words, never undone.
FINAL_TEST_REVIEW_NOTE = ("The final test was opened once, which cannot be undone: you can adopt this decision in your own words, "
                          "not change it. A change of an earlier decision is labelled \"after the final test\".")


# A waiting default whose step no longer holds it, because a later change reopened that step.
REVIEW_NO_LONGER_APPLIES = ("This default no longer applies: a later change reopened its step. "
                            "Adopting it records your words about it and does not make it apply again.")


def review_queue_line(waiting: Sequence[Mapping]) -> str:
    """The ported review-queue line: how many defaults wait for the person's review, and which."""
    words = automation_words()
    steps = [record["question_id"].removeprefix("journey:") for record in waiting]
    names = [words["decision_names"].get(step) or step_name(step) for step in steps]
    return words["review_queue"].format(count=len(waiting), decisions=", ".join(names) or "none")


def automation_words() -> dict:
    """The ported words of the automation, its stop reasons and review queue line among them, with the names of the Decisions."""
    copy = _catalog("texts")["python"]
    return {**copy["automation"], "decision_names": copy["audience"]["decision_words"]}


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
    proposal = "default_proposal" if measure == "rmse" or value["min_share"] == 0.1 else "alternate_proposal"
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
    value = _criterion_value(study, record)
    return guide.recorded_decision(step_name, record, value, _catalog("texts")["python"]["recorded_decision"])


def _criterion_value(study: Path, record: Mapping) -> Mapping:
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
    return value


def recorded_proposal(study: Path, step_name: str, record: Mapping) -> str:
    """Render the receipt from the adopted text and the ledger at the time of the Decision."""
    copy = _catalog("texts")["python"]["recorded_decision"]
    return guide.recorded_decision(step_name, record, proposal_value(study, record, copy), copy)


def proposal_value(study: Path, record: Mapping, copy: Mapping) -> object:
    """The value a recorded journey Decision adopted, as the receipt's basis compares the person's words with it."""
    step = record["question_id"].removeprefix("journey:")
    if step == _SUCCESS_CRITERION:
        return _criterion_value(study, record)
    guided = record.get("source") == decisions.GUIDE_RESTATEMENT_SOURCE and step in (
        _FEATURE_AVAILABILITY, _MODEL_VARIANT, _PREPARATION,
    )
    if step == _PREDICTION_TIME or guided:
        # A guide-restated alternative has no evidence value: its restatement is what the words are read against.
        value = record["question"].rsplit("\n\n", 1)[0]
    elif step == _SPLIT:
        value = _LEGACY_SPLIT_RECEIPT
    elif step == _ERROR_METRIC:
        value = {"metric": record["option_id"]}
    elif step == _MODEL_CHOICE:
        value = record["option_id"]  # the chosen Configuration, as the old engine's model slot
    elif step == _FINAL_TEST:
        value = record["question"].rsplit("\n\n", 1)[0]
    elif step == _CONCLUSION:
        value = {"text": record["option"], "verdict": record["option_id"]}
    else:
        value = copy["evidence_values"][step]
    if step == _PREPARATION and record["words"]["channel"] != "chat_choice" and not guided:
        prior_writes = write_journal.entries(study)[:record["write_sequence"] - 1]
        looks_before = target_looks(study, prior_writes)
        value = {
            **value, "rare_category_min_rows": 0,
            "data_contingent": looks_before > 0, "target_looks_before": looks_before,
        }
    return value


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
    criterion: _CriterionValue | None, comparison: Mapping | None, *, configuration: str,
) -> _CriterionAssessment:
    """Judge a criterion from the current development Comparison's verified aggregate."""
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

    interval = tabular["relative_reductions"][metric]
    gain, low, high = (interval[key] for key in ("point", "low", "high"))
    if not all(type(value) in (int, float) and isfinite(value) for value in (gain, low, high)) or low > high:
        return result
    if gain < criterion["min_share"] - 1e-12:
        result["status"] = "not_met"
    elif low <= 0 <= high:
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


def criterion_words(criterion: _CriterionValue, *, decision_id: str, workload_id: str) -> list[Segment]:
    """The old engine's words for a criterion judged on the final test, its minimum and business bar cited.

    The minimum cites the criterion Decision's derived `min_share`, as the step cards serve it; the bar cites the
    Workload's brief.
    """
    words = _catalog("texts")["python"]["criterion"]
    error = words["final_error"].format(**criterion_metric_fields(criterion["metric"].removesuffix("_reduction").upper()))
    minimum = CitedValue(criterion["min_share"], "derived.min_share", decision_id, "pts0")
    unresolved = lambda *_: Unavailable.MISSING
    segments = fill(words["relative_minimum"], unresolved, values={"error": error, "minimum_percent": minimum})
    bar = criterion.get("business_max_error")
    if bar is not None:
        cited_bar = CitedValue(bar, "brief.current_method_error.value", workload_id, "f1")
        segments += fill(words["business_bar"], unresolved, values={"business_bar": cited_bar})
    merged: list[Segment] = []
    for segment in segments:
        if merged and "record_id" not in merged[-1] and "record_id" not in segment:
            merged[-1] = {"text": merged[-1]["text"] + segment["text"]}
        else:
            merged.append(segment)
    return merged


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
