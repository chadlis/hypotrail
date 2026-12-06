"""To handle, Since your last visit and the ledger line of the journey read (T19d), derived at read from the Study's records.

The contract is `docs/contracts/journey-todo.md`. It ports, from the pinned old engine (`4ef4925`):

- `todo`: the companion's `todoOf` (`lib/models/page.js`) over the old engine's `executions` (`view._executions`): an Attempt
  recorded as running whose writer is gone has an unknown outcome (the old `suspected_interrupted`); one `recover` recorded as
  interrupted stays listed until the same Configuration is fitted again. Spec v2 section 5.1 adds "a decision that came back": a step the journey reads as
  reopened, with the old `guide_status.reconfirm` sentence (`conclusion_outdated` for the conclusion). "Deliverables out of
  date" lists what `journey.deliverables` marks stale or failed (T19e records them).
- `since`: `view.digest` over the Write journal after `--since N` (what `status --since N` lists): one item per write that ended,
  in the old digest's kinds and sentences (`content/digest.yaml`, ported as `texts.json` `yaml.digest`).
- `ledger.lines`: `panel_digest.ledger`, the counts of the path's ledger line: the final test's openings, the looks at the target
  (`governance.ledger`: each exploration that read the target, and each development diagnostic, plus the step-1 sample), the
  configurations tried besides the reference.

Nothing here writes, and no text is composed outside the ported templates.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

from ...core import decisions, explorations, lock, revisions, study_write, write_journal
from ...core import study as layout
from ...core.attempts import observation_set_partition
from ...core.errors import IntegrityError
from ...core.deliverables import MARIMO_KINDS
from ..partitions import PUBLIC_CHECK
from . import final_test
from .exploration_records import legacy_data_card, target_look_sequences

# The old digest lists the newest items only (`view.DIGEST_MAX_ITEMS`).
MAX_SINCE = 50
_BASELINE, _LINEAR = "mean_baseline", "linear"
# The old engine's activity of each exploration analysis (`activities.py`): the slot its digest names.
_EXPLORATION_ACTIVITY = {
    "split": "split", "quality": "eda.quality", "distribution": "eda.distribution", "correlation": "eda.correlation",
    "target_summary": "eda.target_summary", "special_values": "eda.special_values", "mean_by": "eda.mean_by",
}
_SAMPLE = "data_card"


def exploration_headers(study: Path, journal: Sequence[Mapping]) -> dict[str, tuple[str | None, str | None]]:
    """`{exploration id: (analysis, column)}` of the completed explorations of `journal`, read from each record's bounded
    metadata (`explorations.read_header`, which stops before its values), never from its values. An exploration written before
    the journal's access marks reads only whether it is the data card (`legacy_data_card`, its first bytes); one whose metadata cannot
    be verified reads `(None, None)`."""
    specs = {spec["revision"]: spec for spec in revisions.revision_specs(study)}
    found: dict[str, tuple[str | None, str | None]] = {}
    for write in explorations.completed_writes(journal):
        identifier = write.identifier
        if identifier is None or identifier in found:
            continue
        if write.reads_target is None:
            try:
                found[identifier] = (_SAMPLE if legacy_data_card(study, identifier) else None, None)
            except IntegrityError:  # an unreadable legacy header names no analysis
                found[identifier] = (None, None)
            continue
        header = explorations.read_header(study, write, specs, expected_target=write.reads_target)
        found[identifier] = (header.metadata["analysis"], header.metadata["column"]) if header is not None else (None, None)
    return found
# The steps whose development diagnostics the journey reads, once that step holds results: the old `diag.regression`, run after
# the Models' fits and again for the model choice (`governance.ledger` counts each of them as one look).
_DIAGNOSTIC_STEPS = ("models", "model_choice")
_MODEL_STEPS = {_BASELINE: "models", _LINEAR: "models"}
_AFTER_OPENING_DECISIONS = (
    "prediction_time", "feature_availability", "split", "success_criterion",
    "preprocessing", "model_variant", "policy", "model_choice",
)


def _join(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _decision_words(step: str, copy: Mapping, digest: Mapping) -> str:
    """`view._Texts.decision`, with the guide's words for the steps the old digest did not name."""
    audience = copy["audience"]
    return (digest["decisions"].get(step) or audience["decision_words"].get(step) or audience["step_words"].get(step)
            or " ".join(step.split("_")))


def _activity_words(activity: str | None, column: str | None, copy: Mapping, digest: Mapping, *, agent: bool = False) -> str:
    """`view._Texts.slot`: the digest's label, else the guide's words for the person (`activity_fallback` for the agent), with its
    column."""
    audience = copy["audience"]
    if activity is None:  # an activity the read cannot name: the old words for an unnamed one
        return audience["activity_variants"]["fallback"]
    label = digest["activities"].get(activity) or (
        digest["activity_fallback"].format(activity=activity) if agent
        else audience["activity_words"].get(activity) or audience["activity_variants"]["fallback"]
    )
    return digest["slot_with_column"].format(label=label, column=column) if column else label


def _configuration(manifest: Mapping) -> str | None:
    configuration = (manifest.get("effective_config") or {}).get("configuration") or {}
    return configuration.get("id")


def _run_activity(configuration: str | None, partition: str | None) -> tuple[str, str | None]:
    """The old activity and the journey step of a `run ml` Attempt."""
    if partition == PUBLIC_CHECK:
        return "final_test.evaluation", "final_test"
    if configuration is None:
        return "other", None
    if configuration == _BASELINE:
        return "fit.baseline", "models"
    if configuration == _LINEAR:
        return "fit.linear", "models"
    return "fit.variant", "model_variant"


def _partition(study: Path, manifest: Mapping) -> str | None:
    """The Partition an Attempt is evaluated on. Its bounds are recorded from the start: an Attempt of the opened final test fits on
    `dev` and is validated on the final test (`final_test.BOUNDS`), so it is the final test's; any other is its Observation set's,
    else the Partition it fits on."""
    bounds = (manifest.get("effective_config") or {}).get("bounds") or {}
    if bounds.get("validation") == final_test.VALIDATION:
        return PUBLIC_CHECK
    return observation_set_partition(study, dict(manifest)) or bounds.get("fit_partition")


# --- To handle -----------------------------------------------------------------------------------------------------------------------


def todo(study: Path, steps: Mapping, deliverables: Sequence[Mapping], copy: Mapping) -> list[dict]:
    """The items of "To handle", in the order of spec v2 section 5.1: an interrupted Attempt, deliverables out of date, a decision
    that came back. Empty when nothing blocks."""
    items: list[dict] = []
    guide = copy["audience"]["guide_status"]
    stopped = _stopped_attempts(study, copy)
    if stopped:
        items.append({"kind": "execution", "anchor": "todo:execution", "runs": stopped})
    artifacts_out = [
        {key: entry.get(key) for key in ("name", "status", "write_sequence", "message")}
        # The Marimo files (#590) are written at any step and go out of date at the next write: "To handle" keeps to the others.
        for entry in deliverables if entry.get("status") in ("stale", "failed") and entry.get("name") not in MARIMO_KINDS
    ]
    if artifacts_out:
        items.append({"kind": "deliverables", "anchor": "todo:deliverables", "artifacts": artifacts_out})
    # ADR 0010, decision 2: a step is reopened when its Decision no longer applies, or when a Decision of a step it depends on is
    # later than its own. The step view flags the second; the first is read here, from the latest Decision of each journey step.
    latest: dict = {}
    for row in decisions.history(study):
        question = row.get("question_id") or ""
        if question.startswith("journey:"):
            latest[question.split(":", 1)[1]] = row
    withdrawn = {step for step, row in latest.items() if not row["applies"]}
    came_back = [
        {
            "step": row["step"], "n": row["n"], "name": row["name"],
            "text": guide["conclusion_outdated"] if row["step"] == "conclusion" else guide["reconfirm"].format(
                decision=_guide_words(row["step"], copy)),
        }
        for row in steps["list"] if row["reopened"] or row["step"] in withdrawn
    ]
    if came_back:
        items.append({"kind": "reopened", "anchor": "todo:reopened", "decisions": came_back})
    return items


def _guide_words(step: str, copy: Mapping) -> str:
    """The guide's words for a Decision (`audience.decision_words`, then `step_words`), as the guide's sentences use them."""
    audience = copy["audience"]
    return audience["decision_words"].get(step) or audience["step_words"].get(step) or " ".join(step.split("_"))


def _stopped_attempts(study: Path, copy: Mapping) -> list[dict]:
    """The Attempts to handle, as the old `executions` listed them: `suspected` for an Attempt recorded running whose writer is gone,
    `interrupted` for one `recover` recorded, until a later Attempt runs the same Configuration on the same Partition again or
    names it as `retry_of` (the old engine kept it until `run.acknowledge` or a new reservation)."""
    guide, audience = copy["audience"]["guide_status"], copy["audience"]
    manifests = {attempt_id: layout.read_manifest(study, attempt_id) for attempt_id in layout.attempt_ids(study)}
    if any(manifest["technical_status"] == "running" for manifest in manifests.values()):
        # The liveness probe `status` uses (a shared lock taken and dropped at once), taken before the Attempts are read again, as
        # the old `_executions` took its lease probe before reading the state: an Attempt that ends in between is not listed. A read
        # of a Study with no running Attempt probes nothing. While a writer is alive, a running Attempt is in progress.
        alive = lock.is_held(study)
        manifests = {attempt_id: layout.read_manifest(study, attempt_id) for attempt_id in manifests}
    else:
        alive = False
    keys = {attempt_id: (_configuration(manifest), _partition(study, manifest)) for attempt_id, manifest in manifests.items()}
    started = {attempt_id: manifest.get("started_at") or "" for attempt_id, manifest in manifests.items()}
    retried = {manifest.get("retry_of") for manifest in manifests.values()}
    found = []
    for attempt_id, manifest in sorted(manifests.items(), key=lambda item: started[item[0]]):
        status = manifest["technical_status"]
        if status == "running" and not alive:
            state, template = "suspected", guide["outcome_unknown"]
        elif status == "interrupted" and attempt_id not in retried and not any(
            keys[other] == keys[attempt_id] and started[other] > started[attempt_id] for other in manifests
        ):
            state, template = "interrupted", guide["acknowledge_interruption"]
        else:
            continue
        activity, step = _run_activity(*keys[attempt_id])
        words = audience["activity_words"].get(activity, audience["activity_variants"]["fallback"])
        text = (template.format(activity=words) if state == "suspected"
                else template.format(interruption=guide["named_interruption"].format(activity=words)))
        found.append({
            "execution_id": attempt_id, "activity": activity, "step": step, "state": state,
            "recoverable": state == "suspected", "text": text,
        })
    return found


# --- Since your last visit -----------------------------------------------------------------------------------------------------------


def _ended(journal: Sequence[Mapping]) -> list[tuple[int, Mapping]]:
    return [(position, entry) for position, entry in enumerate(journal, 1) if entry["phase"] == write_journal.END]


def changes_after_opening(study: Path, journal: Sequence[Mapping], steps: Mapping, opening: int,
                          fit_slots: Mapping[str, str]) -> list[str]:
    """Port the twin's later Decisions and current development result slots from Study metadata."""
    completed = {
        item["id"] for position, entry in _ended(journal)
        if position > opening and entry.get("outcome") == write_journal.COMPLETED for item in entry["written"]
    }
    recorded = {row["question_id"]: row for row in decisions.history(study) if row["write_sequence"] <= len(journal)}
    by_step = {step["step"]: step for step in steps["list"]}
    changes = []
    for step in _AFTER_OPENING_DECISIONS:
        decision = recorded.get(f"journey:{step}")
        if decision and (by_step.get(step, {}).get("reopened") or not decision["applies"] or decision["decision_id"] in completed):
            changes.append(step)
    slots = {name for name, result in fit_slots.items() if result in completed}
    for step, slot in (("split", "split"), ("model_choice", "evaluate.regression")):
        if completed.intersection(by_step.get(step, {}).get("results", ())):
            slots.add(slot)
    return changes + sorted(slots)


def since(study: Path, journal: Sequence[Mapping], read_sequence: int | None, steps: Mapping, order: Sequence[Mapping],
          copy: Mapping, digest: Mapping) -> list[dict]:
    """One item per write that ended after `read_sequence`, in the old digest's kinds and sentences; [] without `--since`."""
    if read_sequence is None:
        return []
    history = decisions.history(study)
    by_id = {row["decision_id"]: row for row in history}
    assessments = {row["assessment_id"]: row for row in layout.assessment_records(study)}
    comparisons = {row["comparison_id"]: row for row in layout.comparison_records(study)}
    depends = {row["step"]: row.get("depends_on", []) for row in order}
    rows = {row["step"]: row for row in steps["list"]}
    headers = exploration_headers(study, journal)
    seen_keys: set = set()
    seen_questions: set = set()
    items = []
    for position, entry in _ended(journal):
        written = entry.get("written") or []
        item = _item(study, entry, written, by_id, assessments, comparisons, seen_keys, seen_questions, copy, digest, headers)
        if position <= read_sequence or item is None:
            continue
        effects, agent_effects = (_effects(item, written, history, depends, rows, by_id, copy, digest, agent=agent) for agent in (False, True))
        text, engine = item.pop("_text"), item.pop("_engine")
        items.append({
            "write_sequence": position, "request_id": entry.get("request_id"), **item,
            "text": " ".join([text, *effects]), "engine_text": " ".join([engine, *agent_effects]),
        })
    return items[-MAX_SINCE:]


def _item(study, entry, written, by_id, assessments, comparisons, seen_keys, seen_questions, copy, digest, headers) -> dict | None:
    """The digest item of one ended write (`view.digest`), before its effects; it also records what the write filled."""
    templates, junior = digest["templates"], digest["junior_templates"]
    item = {"kind": "other", "step": None, "activity": None, "column": None, "from_panel": False}
    command, outcome = entry["command"], entry.get("outcome")
    kinds = {each["kind"] for each in written}
    if command == study_write.INIT:
        return {**item, "_text": templates["created"], "_engine": templates["created"]}
    if outcome != write_journal.COMPLETED:
        activity = _activity_of_write(study, command, written, assessments, comparisons, headers)
        if outcome == write_journal.FAILED and activity:
            text, engine = (templates["run_failed"].format(Activity=_cap(_activity_words(*activity, copy, digest, agent=agent)))
                            for agent in (False, True))
            return {**item, "kind": "run_failed", "activity": activity[0], "_text": text, "_engine": engine}
        return {**item, "_text": junior["other"], "_engine": templates["other"].format(action=command)}
    if command == study_write.RECOVER:
        recovered = next((each["id"] for each in written if each["kind"] == "attempt"), None)
        activity = None
        if recovered is not None:
            manifest = layout.read_manifest(study, recovered)
            activity = _run_activity(_configuration(manifest), _partition(study, manifest))[0]
        text, engine = (
            templates["run_interrupted"].format(Activity=_cap(
                _activity_words(activity, None, copy, digest, agent=agent) if activity
                else copy["audience"]["activity_variants"]["fallback"]))
            for agent in (False, True)
        )
        return {**item, "kind": "run_interrupted", "activity": activity, "_text": text, "_engine": engine}
    if "decision" in kinds:
        decision = by_id.get(next(each["id"] for each in written if each["kind"] == "decision"))
        if decision is None:
            return None
        question = decision.get("question_id") or ""
        step = question.split(":", 1)[1] if question.startswith("journey:") else None
        if step is None:
            return {**item, "_text": junior["other"], "_engine": templates["other"].format(action=command)}
        again = question in seen_questions
        seen_questions.add(question)
        words = _decision_words(step, copy, digest)
        name = "confirmed_again" if again else "confirmed"
        channel = (decision.get("words") or {}).get("channel") or decision.get("channel") or "chat"
        fields = {"decision": words, "Decision": _cap(words), "channel": channel}
        return {
            **item, "kind": "confirmed", "step": step, "from_panel": decision.get("level") == "panel",
            "_text": junior[name].format(**fields), "_engine": templates[name].format(**fields),
        }
    activity = _activity_of_write(study, command, written, assessments, comparisons, headers, keys=True)
    if activity is None:
        return {**item, "_text": junior["other"], "_engine": templates["other"].format(action=command)}
    name, column, key = activity
    replaced = key in seen_keys
    seen_keys.add(key)
    kind = "result_replaced" if replaced else "result_added"
    text, engine = (templates[kind].format(Activity=_cap(_activity_words(name, column, copy, digest, agent=agent)))
                    for agent in (False, True))
    return {**item, "kind": kind, "activity": name, "column": column, "_text": text, "_engine": engine}


def _activity_of_write(study, command, written, assessments, comparisons, headers, *, keys: bool = False):
    """(old activity, column[, key of what it fills]) of a write that computed something, or None."""
    for each in written:
        kind, identifier = each["kind"], each["id"]
        if kind == study_write.EXPLORATION:
            # The analysis and column come from the record's bounded metadata; the same analysis computed again replaces it.
            analysis, column = headers.get(identifier, (None, None))
            activity = _EXPLORATION_ACTIVITY.get(analysis) if analysis is not None else None
            key = ("exploration", analysis, column) if analysis is not None else ("exploration", identifier)
            return (activity, column, key) if keys else (activity, column)
        if kind == "attempt":
            manifest = layout.read_manifest(study, identifier)
            configuration, partition = _configuration(manifest), _partition(study, manifest)
            activity = _run_activity(configuration, partition)[0]
            return (activity, None, ("run", configuration, partition)) if keys else (activity, None)
        if kind == "assessment" and identifier in assessments:
            record = assessments[identifier]
            activity = "final_test.evaluation" if record.get("partition") == PUBLIC_CHECK or "exposure" in {
                other["kind"] for other in written} else "evaluate.regression"
            key = ("assessment", record["observation_set_id"], record["scorer"]["id"])
            return (activity, None, key) if keys else (activity, None)
        if kind == "comparison" and identifier in comparisons:
            record = comparisons[identifier]
            activity = "final_test.evaluation" if "exposure" in {other["kind"] for other in written} else "evaluate.regression"
            key = ("comparison", *(assessment for _, assessment in decisions.sides(record)))
            return (activity, None, key) if keys else (activity, None)
    return None


def _effects(item, written, history, depends, rows, by_id, copy, digest, *, agent: bool = False) -> list[str]:
    """The old digest's `reconfirm_*` sentence: the Decisions this write sends back for confirmation, and why."""
    effects = digest["effects"]
    if item["kind"] == "confirmed":
        step = item["step"]
        again = [name for name, needs in depends.items() if step in needs and rows.get(name, {}).get("reopened")]
        cause = digest["causes"]["decision"].format(decision=_decision_words(step, copy, digest))
    elif item["kind"] in ("result_added", "result_replaced"):
        ids = {each["id"] for each in written}
        again = []
        for row in history:
            question = row.get("question_id") or ""
            if row["applies"] or not question.startswith("journey:") or row is not _latest(history, question):
                continue
            if any(reason["id"] in ids for reason in row["reasons"]):
                again.append(question.split(":", 1)[1])
        cause = digest["causes"]["result_replaced"].format(activity=_activity_words(item["activity"], item["column"], copy, digest, agent=agent))
    else:
        return []
    if not again:
        return []
    words = _join([_decision_words(step, copy, digest) for step in again])
    name = "reconfirm_one" if len(again) == 1 else "reconfirm_many"
    return [effects[name].format(Decisions=_cap(words), cause=cause)]


def _latest(history: Sequence[Mapping], question: str) -> Mapping:
    return [row for row in history if row.get("question_id") == question][-1]


# --- the ledger line -------------------------------------------------------------------------------------------------------------


def ledger_lines(study: Path, journal: Sequence[Mapping], steps: Mapping, final_pill: Mapping, exploration_looks: int,
                 has_final_test: bool) -> list[dict]:
    """`panel_digest.ledger`: the final test's openings (none without a final test), the looks at the target and the
    configurations tried besides the reference."""
    rows = {row["step"]: row for row in steps["list"]}
    # The step-1 sample is the data card's exploration (`explore --analysis=data_card`), a look at the target.
    sample = sum(1 for analysis, _ in exploration_headers(study, journal).values() if analysis == _SAMPLE)
    diagnostics = sum(1 for step in _DIAGNOSTIC_STEPS if rows.get(step) and rows[step]["results"])
    eda = exploration_looks - sample + diagnostics
    tried: set = set()
    reference = False
    for attempt_id in layout.attempt_ids(study):
        manifest = layout.read_manifest(study, attempt_id)
        if manifest["technical_status"] != "completed" or _partition(study, manifest) == PUBLIC_CHECK:
            continue
        configuration = _configuration(manifest)
        if configuration == _BASELINE:
            reference = True
        elif configuration is not None:
            tried.add(configuration)
    lines = []
    if has_final_test:
        lines.append({"id": "final_test", "openings": _openings(study, journal), "max": 1})
    lines.append({"id": "target_looks", "eda": eda, "sample": sample, "total": eda + sample})
    lines.append({"id": "configurations", "tried": len(tried), "reference": reference})
    return lines


def ledger_marks(study: Path, journal: Sequence[Mapping], steps: Mapping, opening: int | None) -> list[dict]:
    """The marks of the Exposure ledger's timeline (`views/figures.js`, `ledgerTimeline`): the Write sequence of each look
    the ledger line counts besides the step-1 sample, in order, then the final test's opening.

    An exploration look sits on the write that recorded it; a development diagnostic, which the read computes from the
    step's results, on the last write that recorded one of them."""
    from .comparison_steps import written_after

    headers = exploration_headers(study, journal)
    looks = [sequence for identifier, sequence in target_look_sequences(study, journal).items()
             if headers.get(identifier, (None, None))[0] != _SAMPLE]
    rows = {row["step"]: row for row in steps["list"]}
    written = written_after(journal, 0)
    for step in _DIAGNOSTIC_STEPS:
        recorded = [written[identifier] for identifier in (rows[step]["results"] if step in rows else ()) if identifier in written]
        if recorded:
            looks.append(max(recorded))
    marks = [{"kind": "look", "write_sequence": sequence} for sequence in sorted(looks)]
    return marks + ([{"kind": "opening", "write_sequence": opening}] if opening is not None else [])


def _openings(study: Path, journal: Sequence[Mapping]) -> int:
    """The final test's openings (G-7): each Decision `journey:final_test` followed by an Attempt on the final test's Partition
    before the next such Decision. At least one once the pill reads opened or changed."""
    final_runs, opened = [], []
    for position, entry in _ended(journal):
        for each in entry.get("written") or []:
            if each["kind"] == "attempt" and _partition(study, layout.read_manifest(study, each["id"])) == PUBLIC_CHECK:
                final_runs.append(position)
    marks = sorted(row["write_sequence"] for row in decisions.history(study, question_id="journey:final_test"))
    for index, mark in enumerate(marks):
        end = marks[index + 1] if index + 1 < len(marks) else float("inf")
        if any(mark < run < end for run in final_runs):
            opened.append(mark)
    return max(len(opened), int(final_test.recorded_opening(journal) is not None))
