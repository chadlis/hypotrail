"""`decide`: one decision, kept in the Study (chadlis/hypotrail#109, slice #104; D-031 on chadlis/hypotrail#75 and the decisions that follow it on that issue).

The Study is the only decision authority: a decision is a record of the Study, and nowhere else. It is one file,

```
decisions/<seq>-<decision_id>.json   one decision each, published atomically and never rewritten
```

`<seq>` is the decision's position among the Study's decisions, count + 1, six digits, as in `exposures/`. The record (`DecisionRecord` of the
contract schema) holds the question it answers and the option chosen, both free text and never empty; the author, `human` or `proxy`, recorded by
its kind only; a declared `source` text, or null; the ids it cites, de-duplicated and sorted, at least one; its `request_id`; the `revision` of the
Study's current StudySpec; and two numbers of the write sequence (`hypotrail.core.write_journal`): the `read_sequence` its author read and its
own `write_sequence`, the position of the `begin` entry of the command that recorded it, always one above the first. `decision/2`
(`DecisionRecordV2`) holds three keys more, always present: `question_id` and `option_id`, the ids of the pending question
and of the option chosen, checked against the offered Comparison options or the ranking review's verdict; and `words`, the person's texts kept whole with the
channel and `by` label its caller declared and `authenticated` false, never read by a check. Each is null when not given. `decide` writes
`decision/3` (`DecisionRecordV3`), which adds its provenance (`PROVENANCE_FIELDS`), declared and never authenticated: the decision authority
(`accompanied` for a `human` Decision, else the one in force), the guidance depth in force or null, the rationale with its origin, and the
agent its client declared. Both axes in force are read by `axes_in_force`. A `decision/1` or
`decision/2` record stays as it was written. Words with the channel `file_relayed` need a `source` that is not empty, which names the outside act the
file comes from; nothing checks it.

`decide` takes its steps in the order that `hypotrail.core.study_write` gives a writer that has a `request_id` (the checks of the other writers are listed in handbook chapter 04): the arguments and the Study before the lock, then the lock. The arguments (the read sequence value is the library's first argument check, then
`REQUEST_ID_EMPTY`, the author, that `--read-sequence` is given, the declared agent, that `--artifact` is given, `DECISION_FIELD_EMPTY`, then the ids and the words); `STUDY_NOT_FOUND`. Under the lock: the request identity; the stale sequence (`Write.replay_record` runs both); then `RATIONALE_REQUIRED`, after the replay, so that a `proxy` record written before it without a `source` still replays; then `CITED_ID_NOT_FOUND`. A refusal appends nothing to
the write journal. The request identity is shared with the Attempts of the Study (one namespace, `hypotrail.core.requests`): the same `request_id` with
the same decision (question, option, author, source, cited ids, question id, option id and words; the read sequence is not part of it) returns the recorded decision and writes
nothing, even when the sequence has moved on; with another decision, or when it names an Attempt, it is `REQUEST_CONFLICT`.

A protected ranking Study refuses words files before opening them. The declared evaluator may record a proxy Decision with a source.
The Study scope is checked under the writer lock before replay or the write sequence.

An id is citable when the Study holds a record with that id, of one of these kinds: Attempt, Observation set, Assessment, Comparison, Study artifact,
revision (by its `revision` value, never its `revision_number`), freeze record, Exposure entry, decision or Declared deviation, a withdrawal included. A `request_id`, the `study_id`, a path
and a file's content digest (`sha256`, `protocol_digest`) are not citable.
A target-free exploration is citable by its typed ID when its completed Write and verified record agree.

`status` lists the decisions with whether each still applies (chadlis/hypotrail#110; D-033 on chadlis/hypotrail#75, amended by D-034 on chadlis/hypotrail#75, D-035 on chadlis/hypotrail#75, D-036 on chadlis/hypotrail#75 and D-037 on chadlis/hypotrail#75): `history(study)`.
Whether a decision applies is computed when the Study is read, from the ids it cites and the records of the Study, and is never stored: no record is written
or changed when it changes. A decision no longer applies when a cited id is no longer held (`cited_id_not_held`), when the Study's current revision differs
from the `revision` its record stores (`revision_changed`, its `id` the current `revision`), or when a cited Assessment has a later Assessment of the same
Observation set and the same Scorer id, whatever its version (`assessment_superseded`, its `id` the latest of the later Assessments). "Later" is the
order of `write_journal.assessment_order`. A later decision on the same question changes nothing.

The rule follows a cited Comparison one hop, to its two Assessments, the Control then the Candidate (`sides`): one that has a later Assessment gives
`compared_assessment_superseded`, its `id` the latest of the later ones, and one the Study does not hold gives `compared_assessment_not_held`, its
`id` the missing Assessment. Each Assessment reached gives one entry at most, at the first cited Comparison that names it, in the order of
`cited_ids`; these entries come after those of the three reasons above. The hop starts from a cited Comparison only and goes no further.

Each decision also gets `evidence_change`, what happened to its evidence since: null when no Assessment it cites or reaches has a later Assessment,
otherwise `{state, lines}`, one line per such Assessment (its anchor), in the order of first appearance through `cited_ids`. The `state` of a line is
`result_changed` when a later Assessment that counts changed an Item, `evidence_rescored` when one counts and none changed an Item, and `repeated`
otherwise; a later Assessment counts only when its `rescoring.earlier_assessment_id` is the anchor or an Assessment later than it (`_counts`). The
`state` of `evidence_change` is the strongest of its lines. A line shows the Metric values of the anchor and of the latest later Assessment as their
records hold them, and no difference of the two.

Each decision also gets `level`, computed when the Study is read and never stored (`level`): `pr` when a `human` decision's `source` has the
form of a pull request citation, else `panel`, `relayed` or `undeclared` by the channel of its words, and null for a `proxy` decision.

`status` also lists the pending decisions (`pending`): a Comparison is pending when both its Assessments are of the current revision, neither has
a later Assessment, and no decision that applies cites it. Each comes with the one question and the three options of `PENDING_QUESTION` and
`PENDING_OPTIONS`, each option with its consequence text. Without `--question-id` and `--option-id`, `decide` records a question and an option as given and checks neither against them.
"""

import contextlib
from collections.abc import Callable, Collection, Mapping, Sequence
from functools import partial
import re
import unicodedata
import uuid
from pathlib import Path

from hypotrail.core import artifacts, canonical, contracts, deviations, evaluator, exposure, ranking_reviews, requests, revisions, study_write, write_journal  # `deviations` imports this module too: each uses the other only when called
from hypotrail.core import explorations
from hypotrail.core import study as layout
from hypotrail.core.errors import IntegrityError, InvalidInputError

DECISIONS_DIR = "decisions"
STAGE = "decision"
AUTHORS = ("human", "proxy")
# the fields that make "the same decision" (D-034 on chadlis/hypotrail#75), in the order `differs` lists them; a `decision/1` record holds
# none of the last three and is compared as holding null for each
IDENTITY_FIELDS = ("question", "option", "author", "source", "cited_ids", "question_id", "option_id", "words")
SCHEMA_VERSION = "decision/3"
# The provenance a `decision/3` record adds, outside `IDENTITY_FIELDS`: a replay returns the record of the first write, whatever is
# declared on the repeat, and a `decision/1` or `decision/2` record, which holds none of these keys, reads as declaring none.
PROVENANCE_FIELDS = ("decision_authority", "guidance_depth", "rationale", "agent")
ACCOMPANIED, AUTOMATIC = "accompanied", "automatic"
JUNIOR, SENIOR = "junior", "senior"
# The two interaction axes of a tabular Study (ADR 0012, point 3), each with its values. `init` stores the ones it is given in the Study
# artifact of the role `AXES_ROLE`; the person changes one by a Decision whose question id is the axis after `AXIS_QUESTION_PREFIX`,
# recorded only through `journey answer`, and the latest of them is the value in force.
AXES = {"decision_authority": (ACCOMPANIED, AUTOMATIC), "guidance_depth": (JUNIOR, SENIOR)}
AXES_ROLE = "journey_axes"
AXIS_QUESTION_PREFIX = "interaction:"
AXIS_QUESTIONS = {
    "decision_authority": "Who takes the Decisions of this Study's journey from now on: the person (accompanied) or the agent (automatic)?",
    "guidance_depth": "How much does the chat teach along this Study's journey from now on: junior or senior?",
}
# Where a rationale comes from: the engine's reason for its default, the person's words, or the stated rule a proxy was chosen by.
ENGINE, PERSON, RULE = "engine", "person", "rule"
AGENT_FIELDS = ("client", "version", "model", "guide_sha256")
GUIDE_DIGEST = re.compile(r"[0-9a-f]{64}")
AGENT_TEXT_LIMIT = 200
# who declared where the words come from; `authenticated` is false whatever the channel
CHANNELS = ("panel", "choice", "chat_relayed", "file_relayed", "chat_choice")
CHOICE, CHAT_RELAYED, FILE_RELAYED = "choice", "chat_relayed", "file_relayed"
CHAT_CHOICE = "chat_choice"
# The `source` of a journey Decision whose restatement the guide wrote in the chat, for a value with no fixed old text,
# and the person confirmed (owner decision "A" on chadlis/hypotrail#75, comment 7282959254). Only `journey answer`
# records it: `decide` cannot declare who wrote a restatement and refuses such a value.
GUIDE_RESTATEMENT_SOURCE = "Restatement written by the guide in the chat, shown to the person, who confirmed it."
# The levels of a `human` Decision, strongest first (ADR 0006, point 4), derived when the Study is read and never stored; a `proxy` Decision
# has none. `pr` is when "`source` cites a merged pull request", which is "written in `source` as
# `https://github.com/<owner>/<repo>/pull/<n>@<40-hex merge commit>`. Hypotrail checks only its form, offline, and never asks the forge."
# (ADR 0006, points 4 and 5)
LEVELS = ("pr", "panel", "relayed", "undeclared")
LEVEL_OF_CHANNEL = {
    "panel": "panel", "choice": "panel", "chat_relayed": "relayed", "file_relayed": "relayed", "chat_choice": "relayed",
}
PULL_REQUEST_CITATION = re.compile(r"https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9._-]+/pull/[1-9][0-9]*@[0-9a-f]{40}")
CITED_ID_NOT_HELD, REVISION_CHANGED, ASSESSMENT_SUPERSEDED = "cited_id_not_held", "revision_changed", "assessment_superseded"
COMPARED_ASSESSMENT_SUPERSEDED, COMPARED_ASSESSMENT_NOT_HELD = "compared_assessment_superseded", "compared_assessment_not_held"
# "A constant in `core/decisions.py` lists the reason codes." (D-078 on chadlis/hypotrail#75, item 4)
REASON_CODES = (CITED_ID_NOT_HELD, REVISION_CHANGED, ASSESSMENT_SUPERSEDED, COMPARED_ASSESSMENT_SUPERSEDED, COMPARED_ASSESSMENT_NOT_HELD)
RESULT_CHANGED, EVIDENCE_RESCORED, REPEATED = "result_changed", "evidence_rescored", "repeated"
# the states of `evidence_change`, the strongest first
EVIDENCE_STATES = (RESULT_CHANGED, EVIDENCE_RESCORED, REPEATED)

# The question and the options of a pending decision: the same for every Comparison of every Study, and held by no Workload file.
FINAL_TEST_QUESTION = "journey:final_test"
PENDING_QUESTION = {"id": "keep_after_comparison", "text": "Which Configuration do we keep after this Comparison?"}
_NOTHING_ELSE = "The Comparison stops being pending while that Decision applies. Beyond that Decision and its two write-journal entries, nothing is written, and the Study enforces nothing on later work"
PENDING_OPTIONS = (
    {
        "id": "keep_control",
        "text": "Keep the Control",
        "consequence": f'A Decision that cites this Comparison is recorded with the option "Keep the Control". {_NOTHING_ELSE}.',
    },
    {
        "id": "keep_candidate",
        "text": "Keep the Candidate",
        "consequence": f'A Decision that cites this Comparison is recorded with the option "Keep the Candidate". {_NOTHING_ELSE}.',
    },
    {
        "id": "keep_neither",
        "text": "Choose neither yet",
        "consequence": (
            f'A Decision that cites this Comparison is recorded with the option "Choose neither yet". {_NOTHING_ELSE}: '
            "a later compare writes a new Comparison that is pending under the same rule."
        ),
    },
)


def records(study) -> list:
    """The Study's decisions, in the order they were recorded; each is validated after it is read."""
    return layout.read_records(study, DECISIONS_DIR)


def find_by_request(study, request_id: str):
    """The decision recorded under `request_id`, or None."""
    return next((record for record in records(study) if record["request_id"] == request_id), None)


def held_ids(study, *, requested: Collection[str] = ()) -> set:
    """The ids a Decision may cite, including verified explorations it requests."""
    study = Path(study)
    found = set(layout.attempt_ids(study))
    for attempt_id in layout.attempt_ids(study):
        for ref in layout.observation_set_refs(layout.read_manifest(study, attempt_id)):
            with contextlib.suppress(OSError):  # a referenced record that is missing holds no id
                found.add(layout.read_record(study, ref["path"])["observation_set_id"])
    found |= {record["assessment_id"] for record in layout.assessment_records(study)}
    found |= {record["comparison_id"] for record in layout.comparison_records(study)}
    specs = revisions.revision_specs(study)
    for spec in specs:
        found.add(spec["revision"])
        found |= {entry["artifact_id"] for entry in spec["artifacts"]}
    found.update(explorations.citations(study, requested, specs))
    found.update(ranking_reviews.records(study, specs[-1]))
    found |= {record["freeze_id"] for record in exposure.freeze_records(study)}
    found |= {record["entry_id"] for record in exposure.entries(study)}
    found |= {record["decision_id"] for record in records(study)}
    found |= {record["declared_deviation_id"] for record in deviations.records(study)}
    return found


def level(record: dict) -> str | None:
    """The level of a Decision (`LEVELS`), or None for a `proxy` Decision, which is off the scale."""
    if record["author"] != "human":
        return None
    if record["source"] is not None and PULL_REQUEST_CITATION.fullmatch(record["source"]):
        return "pr"
    words = record.get("words")
    return "undeclared" if words is None else LEVEL_OF_CHANNEL[words["channel"]]


def _later(assessment: dict, assessments: dict, order) -> list:
    """The later Assessments of `assessment`: of the same Observation set and the same Scorer id, whatever its version."""
    return [
        other
        for other in assessments.values()
        if other["observation_set_id"] == assessment["observation_set_id"]
        and other["scorer"]["id"] == assessment["scorer"]["id"]
        and order(other) > order(assessment)
    ]


def sides(comparison: dict) -> tuple:
    """(`control`, its Assessment id), (`candidate`, its Assessment id) of a Comparison record: its `roles`, or left and right when it holds none."""
    roles = comparison.get("roles")
    if roles is None:
        return ("control", comparison["left_assessment_id"]), ("candidate", comparison["right_assessment_id"])
    return ("control", roles["control_assessment_id"]), ("candidate", roles["candidate_assessment_id"])


def _reasons(record: dict, *, held: set, revision: str, assessments: dict, comparisons: dict, order) -> list:
    """Why `record` no longer applies: `[{"reason", "id"}]`, empty when it applies."""

    reasons = [{"reason": CITED_ID_NOT_HELD, "id": cited} for cited in record["cited_ids"] if cited not in held]
    if record["revision"] != revision:
        reasons.append({"reason": REVISION_CHANGED, "id": revision})
    for cited in record["cited_ids"]:
        cited_assessment = assessments.get(cited)
        if cited_assessment is None:
            continue
        later = _later(cited_assessment, assessments, order)
        if later:
            reasons.append({"reason": ASSESSMENT_SUPERSEDED, "id": max(later, key=order)["assessment_id"]})
    reached: set = set()
    for cited in record["cited_ids"]:
        comparison = comparisons.get(cited)
        if comparison is None:
            continue
        for _, assessment_id in sides(comparison):
            if assessment_id in reached:
                continue
            reached.add(assessment_id)
            assessment = assessments.get(assessment_id)
            if assessment is None:
                reasons.append({"reason": COMPARED_ASSESSMENT_NOT_HELD, "id": assessment_id})
                continue
            later = _later(assessment, assessments, order)
            if later:
                reasons.append({"reason": COMPARED_ASSESSMENT_SUPERSEDED, "id": max(later, key=order)["assessment_id"]})
    return reasons


def _counts(later: dict, anchor: dict, assessments: dict, order) -> bool:
    """Whether `later` counts as rescored or changed for the line of `anchor`: its `rescoring` names the anchor or an Assessment later than it.

    A `rescoring` that is null, or absent from the record, or that names an earlier Assessment or one the Study does not hold, counts as a repeat.
    """
    rescoring = later.get("rescoring")
    if rescoring is None:
        return False
    earlier = assessments.get(rescoring["earlier_assessment_id"])
    return earlier is not None and (earlier["assessment_id"] == anchor["assessment_id"] or order(earlier) > order(anchor))


def _line(anchor: dict, comparison_id, role, later: list, assessments: dict, order) -> dict:
    counted = [other for other in later if _counts(other, anchor, assessments, order)]
    changed = [other for other in counted if other["rescoring"]["changed_items"]]
    latest = max(later, key=order)
    latest_values = {metric["id"]: metric["value"] for metric in latest["metrics"]}
    return {
        "assessment_id": anchor["assessment_id"],
        "comparison_id": comparison_id,
        "role": role,
        "latest_assessment_id": latest["assessment_id"],
        "state": RESULT_CHANGED if changed else EVIDENCE_RESCORED if counted else REPEATED,
        "changed_item_count": len({item["item_id"] for other in changed for item in other["rescoring"]["changed_items"]}),
        "metrics": [{"id": metric["id"], "cited": metric["value"], "latest": latest_values.get(metric["id"])} for metric in anchor["metrics"]],
    }


def _evidence_change(record: dict, *, assessments: dict, comparisons: dict, order, **_) -> dict | None:
    """What happened to the evidence of `record` since: `{state, lines}`, or None when no Assessment it cites or reaches has a later Assessment."""
    reached = {}  # the first cited Comparison that names each Assessment, and the role it names it in
    for cited in record["cited_ids"]:
        if cited in comparisons:
            for role, assessment_id in sides(comparisons[cited]):
                reached.setdefault(assessment_id, (cited, role))
    anchors = []  # in the order of first appearance through `cited_ids`
    for cited in record["cited_ids"]:
        for assessment_id in [assessment_id for _, assessment_id in sides(comparisons[cited])] if cited in comparisons else [cited]:
            if assessment_id in assessments and assessment_id not in anchors:
                anchors.append(assessment_id)
    lines = []
    for assessment_id in anchors:
        anchor = assessments[assessment_id]
        later = _later(anchor, assessments, order)
        if later:
            lines.append(_line(anchor, *reached.get(assessment_id, (None, None)), later, assessments, order))
    if not lines:
        return None
    return {"state": min((line["state"] for line in lines), key=EVIDENCE_STATES.index), "lines": lines}


def _applicability_inputs(study: Path, requested: Collection[str] = ()) -> dict:
    return {
        "held": held_ids(study, requested=requested),
        "revision": layout.read_spec(study)["revision"],
        "assessments": {record["assessment_id"]: record for record in layout.assessment_records(study)},
        "comparisons": {record["comparison_id"]: record for record in layout.comparison_records(study)},
        "order": write_journal.assessment_order(study),
    }


def latest_applicable(
    study: Path, question_id: str, *, verify_explorations: Callable[[Collection[str]], Collection[str]],
) -> tuple[dict | None, dict | None]:
    """Read the latest recorded and applicable Decision that sets a restricted consumer's input."""
    from .journey import AUTOMATION_ADOPTION_SOURCE

    candidates = sorted(
        (record for record in records(study) if record.get("question_id") == question_id
         and record.get("source") != AUTOMATION_ADOPTION_SOURCE),
        key=lambda record: record["write_sequence"],
    )
    if not candidates:
        return None, None
    shared = _applicability_inputs(study)
    held = shared.pop("held")
    for record in reversed(candidates):
        cited = {identifier for identifier in record["cited_ids"] if identifier.startswith("exploration-")}
        if _reasons(record, held=held | cited, **shared):
            continue
        if cited <= set(verify_explorations(cited)):
            return candidates[-1], record
    return candidates[-1], None


def history(study, *, question_id: str | None = None) -> list:
    """Describe recorded Decisions and their applicability, optionally for one question."""
    study = Path(study)
    recorded = [record for record in records(study) if question_id is None or record.get("question_id") == question_id]
    if not recorded:
        return []
    requested = {identifier for record in recorded for identifier in record["cited_ids"]}
    shared = _applicability_inputs(study, requested)
    rows = []
    for record in recorded:
        reasons = _reasons(record, **shared)
        rows.append({**record, "applies": not reasons, "reasons": reasons, "evidence_change": _evidence_change(record, **shared), "level": level(record)})
    return rows


def assessments_in_order(study, *, journaled_only: bool = False) -> list:
    """List Assessments in Write order, omitting unjournaled records when requested."""
    records = layout.assessment_records(study)
    order = write_journal.assessment_order(study)
    if journaled_only:
        records = [record for record in records if order(record)[0] > 0]
    return sorted(records, key=order)


def pending(study, rows: list) -> list:
    """The pending decisions: each Comparison of the current revision whose two Assessments have no later Assessment and that no Decision of
    `rows` (the `history`) that applies cites, in the order of `write_journal.comparison_order`, with the question and the options (read only).

    An Assessment is of the current revision when its record holds a `study_revision` whose `revision` is the Study's; one that holds none, or
    that the Study does not hold, is not.
    """
    study = Path(study)
    revision = layout.read_spec(study)["revision"]
    assessments = {record["assessment_id"]: record for record in layout.assessment_records(study)}
    order = write_journal.assessment_order(study)
    cited = {cited_id for row in rows if row["applies"] for cited_id in row["cited_ids"]}
    found = []
    for comparison in sorted(layout.comparison_records(study), key=write_journal.comparison_order(study)):
        (_, control), (_, candidate) = sides(comparison)
        if comparison["comparison_id"] in cited:
            continue
        if not all(side in assessments and (assessments[side].get("study_revision") or {}).get("revision") == revision for side in (control, candidate)):
            continue
        if any(_later(assessments[side], assessments, order) for side in (control, candidate)):
            continue
        found.append(
            {
                "comparison_id": comparison["comparison_id"],
                "control_assessment_id": control,
                "candidate_assessment_id": candidate,
                "question": dict(PENDING_QUESTION),
                "options": [dict(option) for option in PENDING_OPTIONS],
            }
        )
    return found


def _invalid(message: str) -> InvalidInputError:
    return study_write.invalid_arguments(message, study_write.DECIDE)


def _read_words_file(path) -> str:
    """The text of one `--words-file`, whole: its bytes decoded as UTF-8, nothing stripped or normalised."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise _invalid(f"--words-file {str(path)!r} cannot be read: {error.strerror or error}") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise _invalid(f"--words-file {str(path)!r} is not UTF-8 text") from None


def _words(words: list, *, author: str, option: str, option_id, channel, by, source) -> dict | None:
    """The `words` of the record, or None: `words` lists `("text", TEXT)` and `("file", PATH)` in the order given."""
    texts = [value if kind == "text" else _read_words_file(value) for kind, value in words]
    if channel == CHOICE:
        if option_id is None:
            raise _invalid("--channel choice records the text of the option chosen: --option-id is required")
        if texts:
            raise _invalid("--channel choice records the text of the option chosen: give no --words or --words-file")
        texts = [option]
    if not texts:
        if channel is not None or by is not None:
            raise _invalid("--channel and --by describe the person's words: give --words or --words-file")
        return None
    if channel is not None and channel not in CHANNELS:
        raise _invalid(f"the channel of the words is one of {', '.join(CHANNELS)}, not {channel!r}")
    if channel == FILE_RELAYED and not source:
        raise _invalid("--channel file_relayed relays words read from a file: --source names the outside act the file comes from, and is not empty")
    if author != "human":
        raise _invalid("the words on a decision are the words of a human: they need --author human")
    if any(not text for text in texts):
        raise _invalid("a text of the words must not be empty")
    return {"texts": texts, "channel": channel or CHAT_RELAYED, "by": by, "authenticated": False}


def _check_ids(question: str, option: str, question_id, option_id) -> None:
    """`--question-id` and `--option-id` are given together, each an id the core supplies, with `--question` and `--option` its texts."""
    if (question_id is None) != (option_id is None):
        raise _invalid("--question-id and --option-id are given together")
    if question_id is None:
        return
    if _is_journey_question(question_id):
        return
    if question_id == ranking_reviews.QUESTION_ID:
        ranking_reviews.check_choice(question, option, option_id)
        return
    if question_id != PENDING_QUESTION["id"]:
        raise _invalid(f"the question id of a decision is {PENDING_QUESTION['id']!r}, not {question_id!r}")
    texts = {entry["id"]: entry["text"] for entry in PENDING_OPTIONS}
    if option_id not in texts:
        raise _invalid(f"the option id of a decision is one of {', '.join(texts)}, not {option_id!r}")
    if question != PENDING_QUESTION["text"]:
        raise _invalid(f"--question is the text of {question_id!r}: {PENDING_QUESTION['text']!r}")
    if option != texts[option_id]:
        raise _invalid(f"--option is the text of {option_id!r}: {texts[option_id]!r}")


def _is_journey_question(question_id) -> bool:
    return isinstance(question_id, str) and question_id.startswith("journey:")


def _check_journey_reply(study, spec, wanted, journey_pause, journey_choice) -> None:
    pause = journey_pause(study, spec) if journey_pause is not None else None
    if pause is None or not pause["id"] or wanted["question_id"] != f"journey:{pause['id']}":
        raise _invalid("--question-id must name the current journey step")
    option_id = wanted["option_id"]
    selection = (
        journey_choice(study, spec, pause, option_id)
        if journey_choice is not None and pause["kind"] in ("choice", "decision") else None
    )
    if selection is not None and selection.get("restatement_by") == "guide":
        raise _invalid("the guide restates this value in the chat: record it with journey answer --restatement")
    if selection is not None:
        question, option = selection["question"], selection["option"]
        if set(selection["cited_ids"]) != set(wanted["cited_ids"]):
            raise _invalid("--artifact must cite the current journey proposal")
    else:
        offered = next((entry for entry in pause["options"] if entry["id"] == option_id), None)
        if pause["kind"] != "action" or option_id != "continue" or offered is None:
            raise _invalid("--option-id must name a recordable option of the current journey pause")
        question, option = pause["question"], offered["label"]
    if wanted["question"] != question:
        raise _invalid("--question must match the text of the current journey question")
    if wanted["option"] != option:
        raise _invalid("--option must match the label of the current journey option")



def decide(
    study,
    *,
    question: str = "",
    option: str = "",
    author: str,
    source: str | None = None,
    cited_ids: Sequence[str] = (),
    request_id: str,
    read_sequence: int,
    question_id: str | None = None,
    option_id: str | None = None,
    words: list = (),
    channel: str | None = None,
    by: str | None = None,
    journey_pause=None,
    journey_choice=None,
    journey_before_citations: bool = False,
    prepare_answer=None,
    agent: Mapping | None = None,
) -> tuple[dict, bool]:
    """Record (or replay) one decision under the Study's writer lock; return the record and whether it was recorded already.

    `words` lists `("text", TEXT)` for a `--words` and `("file", PATH)` for a `--words-file`, in the order given.
    `journey_pause` reads the current pause for a supported Study and returns None for other Tracks.
    `journey_choice` resolves a typed option against the current pause, if that Track offers one.
    `journey_before_citations` allows that Track to check a restricted evidence scope before general citations.
    `prepare_answer` builds the journey answer identity from the live pause or an already recorded Decision; its answer may hold a
    `rationale`, which the engine gives for its own default.
    `agent` holds what the client declared of its agent (`AGENT_FIELDS`), each absent or None when not declared.
    """
    study = Path(study)
    study_write.check_arguments(study_write.DECIDE, read_sequence, request_id)
    if author not in AUTHORS:
        raise _invalid(f"the author of a decision is one of {', '.join(AUTHORS)}, not {author!r}")
    if read_sequence is None:
        raise _invalid("a decision is made on the write sequence its author read: --read-sequence is required")
    declared = _declared_agent(agent or {})
    if prepare_answer is not None:
        spec = layout.read_spec(study)
        evaluator.refuse_protected(spec, stage=STAGE)
        wanted = prepare_answer
        check_new_request = partial(prepare_answer, None)
    else:
        spec, wanted = _decision_input(study, question, option, author, source, cited_ids, question_id, option_id, words, channel, by)
        check_new_request = None
        if question_id == FINAL_TEST_QUESTION and author != "human":
            # The command opens the final test only by the person's Decision; the automatic decision authority's default is recorded
            # by `journey automatic`, never by a hand-written proxy here.
            raise _invalid("the final test is opened by a human Decision only: --author human")
        if _is_journey_question(question_id):
            evaluator.refuse_protected(spec, stage=STAGE)
            check_new_request = partial(_check_journey_reply, study, spec, wanted, journey_pause, journey_choice)
    with study_write.locked(
        study, study_write.DECIDE, request_id, read_sequence=read_sequence, evaluator_stage=STAGE,
        check_new_request=check_new_request,
    ) as write:
        return _decide_locked(
            study, write, wanted, request_id, read_sequence, journey_pause, journey_choice, journey_before_citations, declared,
        )


def _decision_input(study, question, option, author, source, cited_ids, question_id, option_id, words, channel, by):
    from .journey import DELEGATED_SOURCE

    if source == DELEGATED_SOURCE:
        raise _invalid("Record a delegated default with journey answer --delegated.")
    if not cited_ids:
        raise _invalid("a decision cites at least one id: --artifact is required")
    for field, value in (("question", question), ("option", option)):
        if not value:
            raise InvalidInputError("DECISION_FIELD_EMPTY", f"the {field} of a decision must not be empty", stage=STAGE, details={"field": field})
    _check_ids(question, option, question_id, option_id)
    journey_reply = _is_journey_question(question_id)
    if channel == CHAT_CHOICE and not journey_reply:
        raise _invalid("--channel chat_choice records a journey reply")
    word_inputs = list(words)
    if evaluator.inside() and (author != "proxy" or not source or word_inputs):
        raise evaluator.refusal(STAGE)
    if any(kind == "file" for kind, _ in word_inputs):
        spec = layout.available_spec(study)
        if spec is not None:
            evaluator.refuse_protected(spec, stage=STAGE)
    recorded_words = _words(word_inputs, author=author, option=option, option_id=option_id, channel=channel, by=by, source=source)
    spec = layout.read_spec(study)  # a folder that is no Study is refused before a lock file is created in it
    return spec, {
        "question": question, "option": option, "author": author, "source": source, "cited_ids": sorted(set(cited_ids)),
        "question_id": question_id, "option_id": option_id, "words": recorded_words,
    }


def automation_not_in_force() -> InvalidInputError:
    """The refusal of an engine default while the decision authority in force is not `automatic`; nothing is written."""
    return InvalidInputError(
        "AUTOMATION_NOT_IN_FORCE",
        "The decision authority in force is not automatic: the engine records no default; nothing was written.",
        stage=STAGE,
        details={"decision_authority": ACCOMPANIED},
    )


def final_test_bound() -> InvalidInputError:
    """The refusal of the automation's opening of the final test in a Study created to stop before it; nothing is written."""
    return InvalidInputError(
        "FINAL_TEST_BOUND",
        "This Study was created to stop before the final test (init --automation until_final_test): the engine does not open it until "
        "the person hands the decisions back in their own words; nothing was written.",
        stage=STAGE,
    )


def automation_bound(study, spec) -> bool:
    """Whether the automation stops before the final test: the Study was created so, and the person has not handed the decisions back
    by a recorded act since."""
    from .journey import final_test_bound as created_bound

    handed_back = any(
        record.get("question_id") == AXIS_QUESTION_PREFIX + "decision_authority" and record.get("option_id") == AUTOMATIC
        for record in records(study)
    )
    return not handed_back and created_bound(study, spec)


def _rationale_required() -> InvalidInputError:
    return InvalidInputError(
        "RATIONALE_REQUIRED",
        "a proxy Decision needs a rationale: the stated rule it was chosen by (--source), or the engine's reason for its own default; "
        "nothing was written",
        stage=STAGE,
        details={"author": "proxy"},
    )


def _declared_agent(agent: Mapping) -> dict:
    """The record's `agent`: each value as its client declared it, None when not declared, and `authenticated` false. A client, version or
    model that holds a control character or a line separator, or is longer than `AGENT_TEXT_LIMIT` characters, is recorded as not declared:
    it would forge a line of the audit text, and the agent is only declared, so it never blocks the write."""
    declared = {field: agent.get(field) or None for field in AGENT_FIELDS}
    if any(value is not None and not isinstance(value, str) for value in declared.values()):
        raise _invalid("a declared agent's client, version, model and guide digest are texts")
    for field in ("client", "version", "model"):
        value = declared[field]
        if value is not None and (len(value) > AGENT_TEXT_LIMIT or any(unicodedata.category(each) in ("Cc", "Zl", "Zp") for each in value)):
            declared[field] = None
    if declared["guide_sha256"] is not None and not GUIDE_DIGEST.fullmatch(declared["guide_sha256"]):
        raise _invalid("the declared digest of the guide file is 64 lowercase hexadecimal characters")
    return {**declared, "authenticated": False}


def _rationale(wanted: dict) -> dict | None:
    """The record's `rationale`: the one the answer gives, else the person's words, else a proxy's `source`, the stated rule it was chosen
    by, else None; a proxy Decision without one is refused."""
    rationale = wanted.get("rationale")
    if rationale is None and wanted["words"] is not None:
        rationale = {"origin": PERSON, "texts": list(wanted["words"]["texts"])}
    if rationale is None and wanted["author"] == "proxy":
        if not (wanted["source"] or "").strip():
            raise _rationale_required()
        rationale = {"origin": RULE, "texts": [wanted["source"]]}
    return rationale


_ORIGIN_WORDS = {ENGINE: "by the engine", PERSON: "in the person's words", RULE: "by stated rule"}
_AGENT_WORDS = {"client": "client", "version": "version", "model": "model", "guide_sha256": "guide sha256"}


def provenance_text(record: Mapping) -> str:
    """The provenance of a Decision in one line for a person; a key the record does not hold, or holds as null, reads as not declared."""
    rationale = record.get("rationale")
    agent = record.get("agent") or {}
    declared = ", ".join(
        f"{words} {agent[field]}" if agent.get(field) else f"{words.removesuffix(' sha256')} not declared"
        for field, words in _AGENT_WORDS.items()
    )
    return (
        f"decision authority {record.get('decision_authority') or 'not declared'}, guidance depth {record.get('guidance_depth') or 'not declared'}, "
        f"rationale {_ORIGIN_WORDS[rationale['origin']] if rationale else 'not declared'}; agent declared, not authenticated: {declared}"
    )


def axes_in_force(study, spec) -> dict:
    """`{decision_authority, guidance_depth}` in force: the latest act that changed each, else what `init` stored, else `automatic` for a
    Study that records an automation setting (`init --automation`) or `accompanied`, and no guidance depth (null)."""
    from .journey import automation_mode

    study = Path(study)
    ref = next((item["ref"] for item in spec["artifacts"] if item["ref"]["role"] == AXES_ROLE), None)
    stored = canonical.loads(artifacts.read_verified(study, ref)) if ref is not None else {}
    found = {
        "decision_authority": stored.get("decision_authority") or (AUTOMATIC if automation_mode(study, spec) is not None else ACCOMPANIED),
        "guidance_depth": stored.get("guidance_depth"),
    }
    for record in records(study):
        axis = (record.get("question_id") or "").removeprefix(AXIS_QUESTION_PREFIX)
        if record.get("question_id") == AXIS_QUESTION_PREFIX + axis and axis in AXES:
            found[axis] = record["option_id"]
    for axis, value in found.items():
        if value is not None and value not in AXES[axis]:
            raise IntegrityError("ARTIFACT_INTEGRITY", f"The Study stores an unknown {axis.replace('_', ' ')}.", stage="artifact")
    return found


def axis_answer(axis: str, value: str, words: Sequence[str], spec) -> dict:
    """The Decision that changes one axis to `value`, in the person's words relayed by the chat, citing the Study's revision."""
    return {
        "question": AXIS_QUESTIONS[axis], "option": value, "author": "human", "source": None, "cited_ids": [spec["revision"]],
        "question_id": AXIS_QUESTION_PREFIX + axis, "option_id": value,
        "words": {"texts": list(words), "channel": CHAT_RELAYED, "by": None, "authenticated": False},
    }


def _decide_locked(
    study: Path, write, wanted, request_id: str, read_sequence: int, journey_pause, journey_choice, journey_before_citations: bool,
    agent: dict,
) -> tuple[dict, bool]:
    prepared = callable(wanted)

    def read_recorded(recorded: dict) -> dict:
        requested = wanted(recorded) if prepared else wanted
        differs = [field for field in IDENTITY_FIELDS if recorded.get(field) != requested[field]]
        if differs:
            raise requests.conflict_between_decisions(request_id, recorded["decision_id"], differs)
        return recorded

    recorded = write.replay_record(read_recorded)
    if recorded is not None:
        return recorded, True
    spec = layout.read_spec(study)  # read under the lock, after the stale check
    held = held_ids(study)
    wanted = wanted(None) if prepared else wanted
    rationale = _rationale(wanted)
    journey_reply = not prepared and _is_journey_question(wanted["question_id"])
    if journey_reply and journey_before_citations:
        _check_journey_reply(study, spec, wanted, journey_pause, journey_choice)
    missing = set(wanted["cited_ids"]) - held
    cited_explorations = {identifier for identifier in missing if identifier.startswith("exploration-")}
    if cited_explorations:
        missing.difference_update(explorations.citations(study, cited_explorations, revisions.revision_specs(study)))
    unknown = sorted(missing)
    if unknown:
        raise InvalidInputError(
            "CITED_ID_NOT_FOUND",
            f"the Study holds no record with the id {', '.join(map(repr, unknown))}; nothing was written",
            stage=STAGE,
            details={"ids": unknown},
        )
    if journey_reply and not journey_before_citations:
        _check_journey_reply(study, spec, wanted, journey_pause, journey_choice)
    if wanted["question_id"] == ranking_reviews.QUESTION_ID:
        ranking_reviews.require_confirmation(study, spec, wanted)
    axes = axes_in_force(study, spec)
    if wanted["author"] == "proxy" and (rationale or {}).get("origin") == ENGINE and axes["decision_authority"] != AUTOMATIC:
        # Only the automation records the engine's reason for its default, and it decides nothing once the person takes the decisions over.
        raise automation_not_in_force()
    if (wanted["author"] == "proxy" and (rationale or {}).get("origin") == ENGINE and wanted["question_id"] == FINAL_TEST_QUESTION
            and automation_bound(study, spec)):
        raise final_test_bound()
    decision_id = str(uuid.uuid4())
    five = {field: wanted[field] for field in ("question", "option", "author", "source", "cited_ids")}
    record = {
        "kind": "decision",
        "schema_version": SCHEMA_VERSION,
        "decision_id": decision_id,
        "request_id": request_id,
        **five,
        "revision": spec["revision"],
        "read_sequence": read_sequence,
        "write_sequence": write_journal.write_sequence(study) + 1,  # the position of the `begin` entry that is appended next
        "question_id": wanted["question_id"],
        "option_id": wanted["option_id"],
        "words": wanted["words"],
        # A Decision the person took is `accompanied` whatever the Study's setting: only a `proxy` Decision keeps the authority in force.
        "decision_authority": ACCOMPANIED if wanted["author"] == "human" else axes["decision_authority"],
        "guidance_depth": axes["guidance_depth"],
        "rationale": rationale,
        "agent": agent,
    }
    contracts.validate(record)
    write.begin()
    position = layout.next_position(study, DECISIONS_DIR)
    artifacts.publish_record(study, f"{DECISIONS_DIR}/{position:06d}-{decision_id}.json", record, role="decision")
    write.wrote(study_write.DECISION, decision_id)
    return record, False
