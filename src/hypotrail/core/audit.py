"""The audit read of a Study: one line per write of its write journal, in write order (chadlis/hypotrail#626).

`journey --study DIR --part audit` serves it. A write is a command's `begin` entry and the `end` entry that follows it (`hypotrail.core.write_journal`).
The read takes no lock, so a write with no `end` entry yet is either still running or was killed before its last write: the journal cannot tell
them apart. The read gives `automation_mode`, the mode the Study recorded at its creation (`init --automation`), or null when it recorded none,
then the decision authority and the guidance depth in force when it is read (`decisions.axes_in_force`; the guidance depth null while
the Study declares none), then `audit`, the lines. Each line holds:

- `write_sequence`, the position of the write's `begin` entry (the value a Decision records as its own), and `end_sequence`, the position of its
  `end` entry, or null while it has none;
- `recorded_at`, the time its writer declared on the `end` entry (on the `begin` entry while there is no `end` entry), or null when the entry
  carries none;
- `command`, `request_id`, `outcome` (null while there is no `end` entry) and `written`, the kinds and ids the `end` entry names;
- `decisions`, the Decisions the write recorded, in the order they were recorded, each with its question id, option and option id, author
  (`human` or `proxy`), `source`, `level`, the `channel`, `words` (the texts) and `by` of its words, the ids it cites, whether it still applies
  (computed at read, as `status` computes it), `step_applies`, whether the journey's steps still hold it (`journey.held_decisions`:
  false once a later Decision of its step, or of a step it depends on, took its place; null for a Decision outside the journey's steps or
  when the read is given no steps), and `automation_review`: `waiting` for a journey default still in the automation review queue,
  `reviewed` once a later human Decision of its step cites it with the person's words, `superseded` for a default its step no longer holds
  that no one reviewed, else null; and its provenance as its record holds it: `authority` and `guidance`, its `decision_authority` and `guidance_depth`, then `rationale` and `agent`, the agent its client declared,
  never authenticated.
  Each is null for a Decision recorded before its record held them: it declares none.

The read takes no lock and writes nothing: it reads the journal once, then the Decisions. It shows ids, kinds and the Decisions' own fields only,
never a row of data nor a per-Case result.
"""

from pathlib import Path

from hypotrail.core import decisions, journey, write_journal
from hypotrail.core import study as layout

WAITING, REVIEWED, SUPERSEDED = "waiting", "reviewed", "superseded"


def _review_state(record: dict, waiting: set, unreviewed: set) -> str | None:
    if record["author"] != "proxy" or record.get("source") != journey.AUTOMATION_SOURCE or not (record.get("question_id") or "").startswith("journey:"):
        return None
    if record["decision_id"] in waiting:
        return WAITING
    return SUPERSEDED if record["decision_id"] in unreviewed else REVIEWED


def _decision(record: dict, waiting: set, unreviewed: set, held) -> dict:
    words = record.get("words")
    return {
        "decision_id": record["decision_id"],
        "question_id": record.get("question_id"),
        "option": record["option"],
        "option_id": record.get("option_id"),
        "author": record["author"],
        "source": record["source"],
        "level": record["level"],
        "channel": words["channel"] if words else None,
        "words": list(words["texts"]) if words else None,
        "by": words["by"] if words else None,
        "authority": record.get("decision_authority"),
        "guidance": record.get("guidance_depth"),
        "rationale": record.get("rationale"),
        "agent": record.get("agent"),
        "cited_ids": record["cited_ids"],
        "applies": record["applies"],
        "step_applies": record["decision_id"] in held if held is not None and (record.get("question_id") or "").startswith("journey:") else None,
        "automation_review": _review_state(record, waiting, unreviewed),
    }


def _writes(journal: list) -> list:
    """[(begin position, begin entry, end position or None, end entry or None)], in write order."""
    writes, open_write = [], None
    for position, entry in enumerate(journal, 1):
        if entry["phase"] == write_journal.BEGIN:
            if open_write is not None:
                writes.append((*open_write, None, None))
            open_write = (position, entry)
        elif open_write is not None:
            writes.append((*open_write, position, entry))
            open_write = None
        else:  # an `end` entry with no `begin` before it: kept as its own write
            writes.append((position, entry, position, entry))
    if open_write is not None:
        writes.append((*open_write, None, None))
    return writes


def read(study: Path, since: int | None = None, rows=None) -> dict:
    """`{write_sequence, automation_mode, decision_authority, guidance_depth, audit}`: the lines of the writes whose last entry is after `since` (every write without it).

    `rows` are the steps of a journey read of the Study (`steps.list`), from which `step_applies` is computed."""
    sequence, journal = write_journal.since(study, since or 0, include_previous=True)
    spec = layout.read_spec(study)
    mode = journey.automation_mode(study, spec)
    axes = decisions.axes_in_force(study, spec)
    history = decisions.history(study)
    held = journey.held_decisions(rows, history) if rows is not None else None
    unreviewed = {record["decision_id"] for record in journey.automation_review_queue(history)}
    waiting = {record["decision_id"] for record in journey.automation_review_queue(history, held)}
    by_write: dict = {}
    for record in history:  # attached by its write's begin position: a Decision of a write the listing did not hold is never shown
        by_write.setdefault(record["write_sequence"], []).append(_decision(record, waiting, unreviewed, held))
    lines = []
    for begin_position, begin, end_position, end in _writes(journal):
        if (end_position or begin_position) <= (since or 0):
            continue
        last = end if end is not None else begin
        lines.append({
            "write_sequence": begin_position,
            "end_sequence": end_position,
            "recorded_at": last.get("recorded_at"),  # null for an entry written before entries carried a time
            "command": begin["command"],
            "request_id": last["request_id"],
            "outcome": end["outcome"] if end is not None else None,
            "written": end["written"] if end is not None else [],
            "decisions": by_write.get(begin_position, []),
        })
    return {"write_sequence": sequence, "automation_mode": mode, **axes, "audit": lines}


def text(read_audit: dict) -> str:
    """The audit as lines for a person: the Study's automation mode and, indented under it, the decision authority and the guidance depth
    in force, then one line per write, each Decision indented under its write."""
    rows = [
        f"Automation mode: {read_audit['automation_mode'] or 'none recorded'}",
        f"  In force: decision authority {read_audit['decision_authority']}, guidance depth {read_audit['guidance_depth'] or 'not declared'}",
    ]
    for line in read_audit["audit"]:
        time = line["recorded_at"] or "time not recorded"
        outcome = line["outcome"] or "no end entry yet (still running, or killed)"
        written = ", ".join(f"{item['kind']} {item['id']}" for item in line["written"]) or "nothing named"
        rows.append(f"{line['write_sequence']}. {time} · {line['command']} · {outcome} · {written}")
        for decision in line["decisions"]:
            who = decision["author"] if decision["level"] is None else f"{decision['author']}, {decision['level']}"
            applies = "applies" if decision["applies"] and decision["step_applies"] is not False else "no longer applies"
            review = f" · default {decision['automation_review']}" if decision["automation_review"] else ""
            rows.append(f"  Decision {decision['question_id'] or decision['decision_id']}: {decision['option']} · {who} · {applies}{review}")
            provenance = {"decision_authority": decision["authority"], "guidance_depth": decision["guidance"],
                          "rationale": decision["rationale"], "agent": decision["agent"]}
            rows.append(f"    Provenance: {decisions.provenance_text(provenance)}")
    return "\n".join(rows if read_audit["audit"] else [*rows, "No write recorded."])
