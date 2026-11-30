"""To handle, Since your last visit and the ledger line of the journey read (T19d), derived at read from the Study's records.

The contract is `docs/contracts/journey-todo.md`. It ports, from the pinned old engine (`4ef4925`):

- `todo`: the companion's `todoOf` (`lib/models/page.js`) over the old engine's `executions` (`view._executions`): an Attempt
  recorded as running whose writer is gone is a run with an unknown outcome (the old `suspected_interrupted`), listed until
  `recover` records it as interrupted. Spec v2 section 5.1 adds "a decision that came back": a step the journey reads as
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

from ...core import artifacts, canonical, decisions, lock, study_write, write_journal
from ...core import study as layout
from ...core.attempts import observation_set_partition
from ...core.explorations import record_path
from ..partitions import PUBLIC_CHECK

# The old digest lists the newest items only (`view.DIGEST_MAX_ITEMS`).
MAX_SINCE = 50
_BASELINE, _LINEAR = "mean_baseline", "linear"
# The old engine's activity of each exploration analysis (`activities.py`): the slot the digest names.
_EXPLORATION_ACTIVITY = {
    "split": "split", "quality": "eda.quality", "distribution": "eda.distribution", "correlation": "eda.correlation",
    "target_summary": "eda.target_summary", "special_values": "eda.special_values", "mean_by": "eda.mean_by",
    "data_card": "eda.sample",
}
_SAMPLE = "data_card"
# The steps whose development diagnostics the journey reads, once that step holds results: the old `diag.regression`, run after
# the Models' fits and again for the model choice (`governance.ledger` counts each run as one look).
_DIAGNOSTIC_STEPS = ("models", "model_choice")
_MODEL_STEPS = {_BASELINE: "models", _LINEAR: "models"}


def _join(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _decision_words(step: str, copy: Mapping, digest: Mapping) -> str:
    """`view._Texts.decision`, with the guide's words for the steps the old digest did not name."""
    audience = copy["audience"]
    return (digest["decisions"].get(step) or audience["decision_words"].get(step) or audience["step_words"].get(step)
            or " ".join(step.split("_")))


def _activity_words(activity: str, column: str | None, copy: Mapping, digest: Mapping) -> str:
    """`view._Texts.slot` for the junior: the digest's label, else the guide's words, with its column."""
    audience = copy["audience"]
    label = digest["activities"].get(activity) or audience["activity_words"].get(activity) or audience["activity_variants"]["fallback"]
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
    return observation_set_partition(study, dict(manifest))


# --- To handle -----------------------------------------------------------------------------------------------------------------------


def todo(study: Path, steps: Mapping, deliverables: Sequence[Mapping], copy: Mapping) -> list[dict]:
    """The items of "To handle", in the order of spec v2 section 5.1: an interrupted run, deliverables out of date, a decision
    that came back. Empty when nothing blocks."""
    items: list[dict] = []
    guide = copy["audience"]["guide_status"]
    running = []
    for attempt_id in layout.attempt_ids(study):
        manifest = layout.read_manifest(study, attempt_id)
        if manifest["technical_status"] == "running":
            running.append((attempt_id, manifest))
    # Only an Attempt recorded as running needs the liveness probe `status` uses (a shared lock taken and dropped at once): a read
    # of a Study with none probes nothing. A live writer's run is in progress, not to handle.
    if running and lock.is_held(study):
        running = []
    runs = []
    for attempt_id, manifest in running:
        activity, step = _run_activity(_configuration(manifest), _partition(study, manifest))
        words = copy["audience"]["activity_words"].get(activity, copy["audience"]["activity_variants"]["fallback"])
        runs.append({
            "execution_id": attempt_id, "activity": activity, "step": step, "state": "suspected", "recoverable": True,
            "text": guide["outcome_unknown"].format(activity=words),
        })
    if runs:
        items.append({"kind": "execution", "anchor": "todo:execution", "runs": runs})
    artifacts_out = [
        {key: entry.get(key) for key in ("name", "status", "write_sequence", "message")}
        for entry in deliverables if entry.get("status") in ("stale", "failed")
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
                decision=copy["audience"]["decision_words"].get(row["step"], " ".join(row["step"].split("_")))),
        }
        for row in steps["list"] if row["reopened"] or row["step"] in withdrawn
    ]
    if came_back:
        items.append({"kind": "reopened", "anchor": "todo:reopened", "decisions": came_back})
    return items


# --- Since your last visit -----------------------------------------------------------------------------------------------------------


def _ended(journal: Sequence[Mapping]) -> list[tuple[int, Mapping]]:
    return [(position, entry) for position, entry in enumerate(journal, 1) if entry["phase"] == write_journal.END]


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
    seen_keys: set = set()
    seen_questions: set = set()
    items = []
    for position, entry in _ended(journal):
        written = entry.get("written") or []
        item = _item(study, entry, written, by_id, assessments, comparisons, seen_keys, seen_questions, copy, digest)
        if position <= read_sequence or item is None:
            continue
        effects = _effects(item, written, history, depends, rows, by_id, copy, digest)
        text, engine = item.pop("_text"), item.pop("_engine")
        items.append({
            "write_sequence": position, **item,
            "text": " ".join([text, *effects]), "engine_text": " ".join([engine, *effects]),
        })
    return items[-MAX_SINCE:]


def _item(study, entry, written, by_id, assessments, comparisons, seen_keys, seen_questions, copy, digest) -> dict | None:
    """The digest item of one ended write (`view.digest`), before its effects; it also records what the write filled."""
    templates, junior = digest["templates"], digest["junior_templates"]
    item = {"kind": "other", "step": None, "activity": None, "column": None, "from_panel": False}
    command, outcome = entry["command"], entry.get("outcome")
    kinds = {each["kind"] for each in written}
    if command == study_write.INIT:
        return {**item, "_text": templates["created"], "_engine": templates["created"]}
    if outcome != write_journal.COMPLETED:
        activity = _activity_of_write(study, command, written, assessments, comparisons)
        words = _activity_words(activity[0], activity[1], copy, digest) if activity else None
        if outcome == write_journal.FAILED and words:
            text = templates["run_failed"].format(Activity=_cap(words))
            return {**item, "kind": "run_failed", "activity": activity[0], "_text": text, "_engine": text}
        return {**item, "_text": junior["other"], "_engine": templates["other"].format(action=command)}
    if command == study_write.RECOVER:
        recovered = next((each["id"] for each in written if each["kind"] == "attempt"), None)
        activity = None
        if recovered is not None:
            manifest = layout.read_manifest(study, recovered)
            activity = _run_activity(_configuration(manifest), _partition(study, manifest))[0]
        words = _activity_words(activity, None, copy, digest) if activity else copy["audience"]["activity_variants"]["fallback"]
        text = templates["run_interrupted"].format(Activity=_cap(words))
        return {**item, "kind": "run_interrupted", "activity": activity, "_text": text, "_engine": text}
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
    activity = _activity_of_write(study, command, written, assessments, comparisons, keys=True)
    if activity is None:
        return {**item, "_text": junior["other"], "_engine": templates["other"].format(action=command)}
    name, column, key = activity
    replaced = key in seen_keys
    seen_keys.add(key)
    kind = "result_replaced" if replaced else "result_added"
    text = templates[kind].format(Activity=_cap(_activity_words(name, column, copy, digest)))
    return {**item, "kind": kind, "activity": name, "column": column, "_text": text, "_engine": text}


def _activity_of_write(study, command, written, assessments, comparisons, *, keys: bool = False):
    """(old activity, column[, key of what it fills]) of a write that computed something, or None."""
    for each in written:
        kind, identifier = each["kind"], each["id"]
        if kind == study_write.EXPLORATION:
            record = canonical.loads(artifacts.resolve(study, record_path(identifier)).read_bytes())
            activity = _EXPLORATION_ACTIVITY.get(record["analysis"], f"eda.{record['analysis']}")
            return (activity, record.get("column"), ("exploration", record["analysis"], record.get("column"))) if keys else (activity, record.get("column"))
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


def _effects(item, written, history, depends, rows, by_id, copy, digest) -> list[str]:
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
        cause = digest["causes"]["result_replaced"].format(activity=_activity_words(item["activity"], item["column"], copy, digest))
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
    sample = 0
    for _, entry in _ended(journal):
        if entry["command"] != study_write.EXPLORE or entry.get("outcome") != write_journal.COMPLETED:
            continue
        for each in entry.get("written") or []:
            if each["kind"] == study_write.EXPLORATION:
                header = canonical.loads(artifacts.resolve(study, record_path(each["id"])).read_bytes())
                sample += header["analysis"] == _SAMPLE
    rows = {row["step"]: row for row in steps["list"]}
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
        lines.append({"id": "final_test", "openings": 1 if final_pill["state"] in ("opened", "changed") else 0, "max": 1})
    lines.append({"id": "target_looks", "eda": eda, "sample": sample, "total": eda + sample})
    lines.append({"id": "configurations", "tried": len(tried), "reference": reference})
    return lines
