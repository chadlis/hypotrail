"""Derive the journey's steps and pause from Study status and the Track's declarations."""

import re
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from hypotrail.core import artifacts, canonical
from hypotrail.core.cite import NamedValue, Resolver, Segment, fill
from hypotrail.core.errors import InvalidInputError


AUTOMATION_MODE = "until_final_test"
AUTOMATION_ROLE = "journey_automation"
AUTOMATION_SOURCE = "journey default"
AUTOMATION_ADOPTION_SOURCE = "adopted: journey default"
AUTOMATION_CHANGE_SOURCE = "changed: journey default"
AUTOMATION_ANSWER_SOURCES = (AUTOMATION_ADOPTION_SOURCE, AUTOMATION_CHANGE_SOURCE)
DELEGATED_SOURCE = "delegated: journey default"
CONDITION_SOURCE = "journey condition"
PERSON_ONLY_STEPS = ("model_choice", "final_test", "conclusion")


def can_delegate(pause: Mapping) -> bool:
    """Offer delegation only where the Track has a default to adopt."""
    if pause.get("id") in PERSON_ONLY_STEPS or pause.get("automatic_review"):
        return False
    if pause.get("kind") == "decision":
        return bool((pause.get("value") or {}).get("id"))
    return pause.get("kind") == "choice" and any(item.get("recommended") for item in pause.get("choice_options", ()))


def automation_mode(study: Path, spec: Mapping) -> str | None:
    """Read the mode chosen when the accompanied Study was created."""
    ref = next((item["ref"] for item in spec["artifacts"] if item["ref"]["role"] == AUTOMATION_ROLE), None)
    return canonical.loads(artifacts.read_verified(study, ref))["mode"] if ref is not None else None


def final_test_bound(study: Path, spec: Mapping) -> bool:
    """Whether the Study was created to stop before the final test: an automation setting without `final_test: automatic`, which only
    `init --decision-authority automatic` records. A Study without an automation setting is not bound."""
    ref = next((item["ref"] for item in spec["artifacts"] if item["ref"]["role"] == AUTOMATION_ROLE), None)
    return ref is not None and canonical.loads(artifacts.read_verified(study, ref)).get("final_test") != "automatic"


def held_decisions(rows: Sequence[Mapping], history: Sequence[dict]) -> set[str]:
    """The journey Decisions that the steps of a journey read hold now: each step's own Decision while the step is not reopened, and the
    adoptions of a default that its step holds. Any other journey Decision no longer applies to the journey: a later Decision of its step
    or of a step it depends on took its place, or its step's work no longer accepts it. Nothing is rewritten: this is computed at read."""
    held = {row["decision"]["decision_id"] for row in rows if row.get("decision") and not row.get("reopened")}
    held |= {record["decision_id"] for record in history
             if record.get("source") == AUTOMATION_ADOPTION_SOURCE and held & set(record["cited_ids"])}
    return held


WAITING, REVIEWED, SUPERSEDED = "waiting", "reviewed", "superseded"


def automation_review_states(history: Sequence[dict]) -> dict[str, str]:
    """The review state of each automation default, by its Decision id: `reviewed` once a later human Decision of its step cites it with
    the person's words; `superseded` once a later Decision of its step takes its place without reviewing it: a redone default, or the
    person's own answer at a reopened step that does not cite it; `waiting` until either."""
    states: dict[str, str] = {}
    steps: dict[str, str] = {}
    for record in sorted(history, key=lambda item: item["write_sequence"]):
        question = record.get("question_id") or ""
        if not question.startswith("journey:"):
            continue
        earlier = [identifier for identifier, step in steps.items() if step == question and states[identifier] == WAITING]
        for identifier in earlier:
            cited = identifier in record["cited_ids"]
            if cited and record["author"] == "human" and record.get("words"):
                states[identifier] = REVIEWED
            elif not cited or record["author"] == "proxy":
                states[identifier] = SUPERSEDED
        if record["author"] == "proxy" and record.get("source") == AUTOMATION_SOURCE:
            states[record["decision_id"]], steps[record["decision_id"]] = WAITING, question
    return states


def automation_review_queue(history: Sequence[dict]) -> list[dict]:
    """The defaults still waiting for the person's review (`automation_review_states`), in the order they were recorded."""
    states = automation_review_states(history)
    return sorted((record for record in history if states.get(record["decision_id"]) == WAITING), key=lambda item: item["write_sequence"])


class Step(TypedDict):
    step: str
    name: str
    short: str
    title: str
    moment: str
    decision: bool
    depends_on: list[str]


class Moment(TypedDict):
    id: str
    title: str


class Completion(TypedDict):
    complete: bool
    results: list[str]


class Choice(TypedDict):
    id: str
    label: str
    value: NotRequired[object]
    recommended: NotRequired[bool]


class PauseContext(TypedDict, total=False):
    availability: Literal["ready", "running", "blocked"]
    question: str | list[Segment] | None
    restatement: str | list[Segment]
    choice_options: list[Choice]
    cited_ids: list[str]
    value_unchanged: bool
    reconfirm_question: str
    review: bool
    # The value is not the one the step's rule recommends: "I adopt this decision" is not marked recommended (#588 item 3).
    unrecommended: bool
    restatement_by: Literal["guide"]
    alternatives: list[Choice]
    choice_max: int


class Command(TypedDict):
    command: str
    arguments: list[str]


class ThenTemplate(TypedDict):
    text: str
    commands: list[Command]


class PauseTemplates(TypedDict, total=False):
    digest: list[str]
    recommended: dict[str, str]
    value: dict[str, str]
    proposal: str
    comparison_option: str
    explain: list[str]
    change_note: str
    then: ThenTemplate
    panel_line: str
    limitations: list[dict[str, str]]


# English words from guidance.py at the pinned old tool's revision.
_OPTION_LABELS = {
    "adopt": "I adopt this decision",
    "change": "Change something",
    "explain": "Explain first",
    "continue": "Let's continue",
}
_ADOPTION_QUESTION = "Do you adopt this decision?"
_MAX_DIGEST_WORDS = 200


def adoption_label() -> str:
    """The label of the adoption option, which a pick records as the person's words."""
    return _OPTION_LABELS["adopt"]


def answer_option(pause: Mapping, pause_id: str, option_id: str, value_id: str | None) -> str:
    """Validate an answer and return its offered label."""
    if pause["id"] != pause_id or pause["kind"] in ("running", "blocked", "complete"):
        raise InvalidInputError("PAUSE_NOT_WAITING", "This pause is no longer waiting. Read the Study again.", stage="journey")
    if option_id in ("change", "explain"):
        message = {
            "change": "What do you want to change?",
            "explain": "Show the explanation, then offer the pause again.",
        }[option_id]
        raise InvalidInputError("OPTION_RECORDS_NOTHING", message, stage="journey")
    chosen = next((option for option in pause["options"] if option["id"] == option_id), None)
    if pause["kind"] != "action" or option_id != "continue" or chosen is None or value_id is not None:
        raise InvalidInputError("OPTION_NOT_OFFERED", "This pause does not offer that answer.", stage="journey")
    return chosen["label"]


def recorded_action(step_name: str, record: Mapping) -> str:
    """Render the Recorded card for an action pause, which has no restatement."""
    words = record["words"]
    text = "\n".join(words["texts"])
    mode = "picked" if words["channel"] == "chat_choice" else "typed"
    return f'Recorded · {step_name} · your words: "{text}" · endorsed · guided · {mode} in the chat, relayed, not authenticated'


def recorded_decision(step_name: str, record: Mapping, value: Mapping | str, copy: Mapping[str, str]) -> str:
    """Render the guided receipt from the recorded words and proposal."""
    words = record["words"]
    messages = "\n".join(words["texts"])
    restatement = record["question"].rsplit("\n\n", 1)[0]
    picked = words["channel"] == "chat_choice"
    basis = decision_basis(record, value)
    return copy["card"].format(
        step_name=step_name, restatement=restatement, words=messages,
        basis=copy.get(basis, basis), mode=copy["picked" if picked else "typed"],
    )


def decision_basis(record: Mapping, value: Mapping | str) -> str:
    """The old basis of a recorded answer: "restated" when the typed words repeat the value, "endorsed" otherwise
    (OLD commands.py:1666-1683)."""
    from hypotrail.core.journey_words import restates

    if record.get("source") == DELEGATED_SOURCE:
        return "delegated"
    words = record["words"]
    if words["channel"] == "chat_choice":
        return "endorsed"
    return "restated" if restates("\n".join(words["texts"]), record["question"].rsplit("\n\n", 1)[0], value) else "endorsed"


def step_decisions(history: Sequence[dict]) -> tuple[dict, dict]:
    """Index the latest recorded and the latest applicable Decision separately."""
    # An adoption cites the existing value and leaves the work that used it current.
    # A changed answer is a new choice and participates in the usual reopening rules.
    journey_decisions = [
        row for row in history if (row.get("question_id") or "").startswith("journey:")
        and row.get("source") != AUTOMATION_ADOPTION_SOURCE
    ]
    recorded = {}
    applicable = {}
    for row in sorted(journey_decisions, key=lambda decision: decision["write_sequence"]):
        step = row["question_id"].removeprefix("journey:")
        recorded[step] = row
        if row["applies"]:
            applicable[step] = row
    return recorded, applicable


def _reopened(decision: dict | None, dependencies: Sequence[str], recorded: dict) -> bool:
    if decision is None:
        return False
    if not decision["applies"]:
        return True
    return any(
        recorded[step]["write_sequence"] > decision["write_sequence"]
        for step in dependencies if step in recorded
    )


def _recap(rows: list[dict], moments: list[dict], current: dict | None) -> str:
    # English wording from the pinned old tool's junior.plan_recap.
    names = {row["step"]: row["name"] for row in rows}
    parts = []
    for moment in moments:
        if moment["steps"]:
            members = ", ".join(names[step] for step in moment["steps"])
            parts.append(f'{moment["title"]} ({members})' if moment["title"] else members)
    text = "The plan, in order: " + "; ".join(parts) + "."
    if current is None:
        return f"{text} Every step of the plan is done."
    return f'{text} Current step: {names[current["step"]]} ({current["n"]} of {len(rows)}).'


def steps(
    status: Mapping,
    order: Sequence[Step],
    moments: Sequence[Moment],
    completion: Mapping[str, Completion],
) -> dict:
    """Return the steps for a Study read.

    The Track supplies completion of any work besides the step's Decision, with the
    current result IDs, for every step. The core derives each Decision and the
    position without changing any input.
    """
    recorded, applicable = step_decisions(status["decisions"])
    rows = []
    current = None
    moment_steps: dict[str, list[str]] = {moment["id"]: [] for moment in moments}
    for n, step in enumerate(order, 1):
        step_id = step["step"]
        fact = completion[step_id]
        decision = applicable.get(step_id) if step["decision"] else None
        reopened = step["decision"] and _reopened(recorded.get(step_id), step["depends_on"], recorded)
        done = fact["complete"] and (not step["decision"] or decision is not None) and not reopened
        if done:
            state = "done"
        elif current is None:
            state = "current"
            current = {"step": step_id, "n": n}
        else:
            state = "upcoming"
        rows.append({
            "step": step_id, "n": n, "name": step["name"], "short": step["short"],
            "title": step["title"], "moment": step["moment"], "state": state,
            "value_words": decision["option"] if decision is not None else None,
            "decision": (
                {key: decision[key] for key in ("decision_id", "option_id", "level")}
                if decision is not None else None
            ),
            "results": list(fact["results"]),
            "reopened": reopened,
        })
        moment_steps[step["moment"]].append(step_id)
    grouped = [{**moment, "steps": moment_steps[moment["id"]]} for moment in moments]
    return {"total": len(rows), "current": current, "recap": _recap(rows, grouped, current), "moments": grouped, "list": rows}


def _options(ids: Sequence[str], recommended: str | None) -> list[dict]:
    return [
        {"id": option, "label": _OPTION_LABELS[option], "recommended": option == recommended}
        for option in ids
    ]


def pause(step_view: Mapping, revision: str, context: PauseContext) -> dict:
    """Return the pause frame for the current step of a journey's step view.

    The Track supplies the current text and choices. For a reopened step it can
    supply the reconfirmation question with the result of comparing the offered
    value with the previous value, including any restated words.
    """
    current = step_view["current"]
    step_id = current["step"] if current else None
    position = {
        "step_id": step_id,
        "n": current["n"] if current else None,
        "total": step_view["total"],
        "completed": sum(step["state"] == "done" for step in step_view["list"]),
    }
    question = None
    options = []
    choices = []
    availability = context.get("availability", "ready")
    if current is None:
        kind = "complete"
    elif availability in ("running", "blocked"):
        kind = availability
    elif "restatement" in context:
        kind = "decision"
        closed = _ADOPTION_QUESTION
        if context.get("value_unchanged") and step_view["list"][current["n"] - 1]["reopened"]:
            closed = context["reconfirm_question"]
        restatement = context["restatement"]
        suffix = f"\n\n{closed}"
        if isinstance(restatement, str):
            question = restatement + suffix
        else:
            question = [*restatement, {"text": suffix}]
        options = _options(("adopt", "change", "explain"), None if context.get("review") or context.get("unrecommended") else "adopt")
        options[0]["description"] = restatement
        # The values "Change something" offers instead (spec v2 §4.1, OD-1 A′); a pick records nothing.
        choices = [dict(choice) for choice in context.get("alternatives", ())]
    elif context.get("restatement_by") == "guide":
        # A value with no fixed old text: the guide writes its restatement in the chat (owner decision "A",
        # chadlis/hypotrail#75 comment 7282959254). The question is the closed question alone, and no answer is recommended.
        kind = "decision"
        question = _ADOPTION_QUESTION
        options = _options(("adopt", "change", "explain"), None)
    elif context.get("choice_options"):
        kind = "choice"
        question = context.get("question")
        choices = [dict(choice) for choice in context["choice_options"]]
        options = [
            {"id": choice["id"], "label": choice["label"], "recommended": choice.get("recommended", False)}
            for choice in choices
        ]
    else:
        kind = "action"
        question = context.get("question")
        options = _options(("continue", "explain"), "continue")
    return {
        "schema_version": "journey-pause/1",
        "id": step_id,
        "kind": kind,
        "position": position,
        "question": question,
        "options": options,
        "choice_options": choices,
        "cited_ids": list(dict.fromkeys([revision, *context.get("cited_ids", [])])) if current else [],
        "delegable": False,
        # Several alternatives may be picked together, up to this many, to compose one value (the variant kinds).
        **({"choice_max": context["choice_max"]} if kind == "decision" and "choice_max" in context else {}),
        **({"restatement_by": "guide"} if kind == "decision" and context.get("restatement_by") == "guide" else {}),
    }


def _visible(segments: Sequence[Segment]) -> str:
    return "".join(segment["text"] for segment in segments)


def _join_parts(parts: Sequence[list[Segment]], separator: str) -> list[Segment]:
    joined = []
    for part in parts:
        if part:
            if joined:
                joined.append({"text": separator})
            joined.extend(part)
    return joined


def _fit_digest(parts: list[list[Segment]]) -> list[Segment]:
    # The pinned old junior._fit drops trailing parts before clipping one oversized part.
    parts = [part for part in parts if part]
    counts = [len(_visible(part).split()) for part in parts]
    total = sum(counts)
    while len(parts) > 1 and total > _MAX_DIGEST_WORDS:
        parts.pop()
        total -= counts.pop()
    if total <= _MAX_DIGEST_WORDS:
        return _join_parts(parts, " ")

    part, = parts
    # Legacy clipping normalizes whitespace. Cut at a word boundary in the combined
    # text, then trim only plain segments so cited values retain their provenance.
    remaining = list(re.finditer(r"\S+", _visible(part)))[_MAX_DIGEST_WORDS - 1].end()
    clipped = []
    for segment in part:
        if remaining <= 0:
            break
        text = segment["text"]
        if "record_id" in segment:
            clipped.append(segment)
        else:
            plain = re.sub(r"\s+", " ", text[:remaining])
            if not clipped:
                plain = plain.lstrip()
            if plain:
                clipped.append({"text": plain})
        remaining -= len(text)
    return clipped


def enrich(
    frame: Mapping,
    templates: PauseTemplates,
    resolver: Resolver,
    *,
    slots: Collection[str] = (),
    facts: Mapping[str, str] | None = None,
    values: Mapping[str, NamedValue] | None = None,
) -> dict:
    """Fill the Track's pause templates using its resolver, without changing the frame."""

    def segments(template: str) -> list[Segment]:
        return fill(template, resolver, slots=slots, facts=facts, values=values)

    def optional_segments(template: str | None) -> list[Segment] | None:
        return segments(template) if template is not None else None

    recommended = templates.get("recommended")
    value = templates.get("value")
    then = templates.get("then")
    comparison_option = templates.get("comparison_option")
    return {
        **frame,
        "digest": _fit_digest([segments(part) for part in templates.get("digest", [])]),
        "recommended": {"value_id": recommended["value_id"], "why": segments(recommended["why"])} if recommended else None,
        "value": {"id": value["id"], "words": segments(value["words"])} if value else None,
        "proposal": optional_segments(templates.get("proposal")),
        **({"comparison_option": segments(comparison_option)} if comparison_option is not None else {}),
        "explain": _join_parts([segments(part) for part in templates.get("explain", [])], "\n\n"),
        "change_note": optional_segments(templates.get("change_note")),
        "then": {
            "text": segments(then["text"]),
            "commands": [{"command": command["command"], "arguments": list(command["arguments"])} for command in then["commands"]],
        } if then else None,
        "panel_line": optional_segments(templates.get("panel_line")),
        "limitations": [
            {"code": item["code"], "text": segments(item["text"])} for item in templates.get("limitations", [])[:3]
        ],
    }
