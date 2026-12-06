"""The audit read of a Study: one line per write of its write journal, in write order (chadlis/hypotrail#626).

`journey --study DIR --part audit` serves it. A write is a command's `begin` entry and the `end` entry that follows it (`hypotrail.core.write_journal`);
a writer killed between the two leaves a write with no `end` entry. Each line holds:

- `write_sequence`, the position of the write's `begin` entry (the value a Decision records as its own), and `end_sequence`, the position of its
  `end` entry, or null for a killed writer;
- `recorded_at`, the time its writer declared on the `end` entry (on the `begin` entry for a killed writer), or null when the entry carries none;
- `command`, `request_id`, `outcome` (null for a killed writer) and `written`, the kinds and ids the `end` entry names;
- `decisions`, the Decisions the write recorded, in the order they were recorded, each with its question id, option and option id, author
  (`human` or `proxy`), `source`, `level`, the `channel`, `words` (the texts) and `by` of its words, the ids it cites, whether it still applies
  (computed at read, as `status` computes it) and `automation_review`: `waiting` for a journey default still in the automation review queue,
  `reviewed` for one a later human Decision reviewed, else null. `authority`, `guidance` and `rationale` are null: no record holds them yet.

The read takes no lock and writes nothing: it reads the journal once, then the Decisions. It shows ids, kinds and the Decisions' own fields only,
never a row of data nor a per-Case result.
"""

from pathlib import Path

from hypotrail.core import decisions, journey, write_journal

WAITING, REVIEWED = "waiting", "reviewed"


def _review_state(record: dict, waiting: set) -> str | None:
    if record["author"] != "proxy" or record.get("source") != journey.AUTOMATION_SOURCE or not (record.get("question_id") or "").startswith("journey:"):
        return None
    return WAITING if record["decision_id"] in waiting else REVIEWED


def _decision(record: dict, waiting: set) -> dict:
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
        "authority": None,
        "guidance": None,
        "rationale": None,
        "cited_ids": record["cited_ids"],
        "applies": record["applies"],
        "automation_review": _review_state(record, waiting),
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


def read(study: Path, since: int | None = None) -> dict:
    """`{write_sequence, audit}`: the lines of the writes whose last entry is after `since` (every write without it)."""
    sequence, journal = write_journal.since(study, since or 0, include_previous=True)
    history = decisions.history(study)
    waiting = {record["decision_id"] for record in journey.automation_review_queue(history)}
    by_write: dict = {}
    for record in history:
        if record["write_sequence"] <= sequence:
            by_write.setdefault(record["write_sequence"], []).append(_decision(record, waiting))
    lines = []
    for begin_position, begin, end_position, end in _writes(journal):
        if (end_position or begin_position) <= (since or 0):
            continue
        last = end if end is not None else begin
        lines.append({
            "write_sequence": begin_position,
            "end_sequence": end_position,
            "recorded_at": write_journal.recorded_at(last),
            "command": begin["command"],
            "request_id": last["request_id"],
            "outcome": end["outcome"] if end is not None else None,
            "written": end["written"] if end is not None else [],
            "decisions": by_write.get(begin_position, []),
        })
    return {"write_sequence": sequence, "audit": lines}


def text(read_audit: dict) -> str:
    """The audit as lines for a person: one per write, each Decision indented under its write."""
    rows = []
    for line in read_audit["audit"]:
        time = line["recorded_at"] or "time not recorded"
        outcome = line["outcome"] or "no end entry"
        written = ", ".join(f"{item['kind']} {item['id']}" for item in line["written"]) or "nothing named"
        rows.append(f"{line['write_sequence']}. {time} · {line['command']} · {outcome} · {written}")
        for decision in line["decisions"]:
            who = decision["author"] if decision["level"] is None else f"{decision['author']}, {decision['level']}"
            applies = "applies" if decision["applies"] else "no longer applies"
            review = f" · default {decision['automation_review']}" if decision["automation_review"] else ""
            rows.append(f"  Decision {decision['question_id'] or decision['decision_id']}: {decision['option']} · {who} · {applies}{review}")
    return "\n".join(rows) if rows else "No write recorded."
