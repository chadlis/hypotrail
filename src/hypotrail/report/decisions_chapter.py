"""The Decisions chapter of the lesson page and the Study notebook (chadlis/hypotrail#627).

It is written from the audit read (`hypotrail.core.audit.read`, served by `journey --part audit`) taken at the same Write sequence as
the rest of the file, and from nothing else. Each row is one Decision, in write order: who took it (its author, and the agent its client
declared, which is never authenticated), what it chose (its step and option), why (its rationale and the rationale's origin), under
which decision authority and at which guidance depth. Each row keeps the write sequence and the Decision id the audit prints, so a
reader can find its record. A value the record does not hold (a `decision/1` or `decision/2` record, or a guidance depth the Study
did not declare) reads "not recorded"; none is filled in. The engine defaults still in the automation review queue are listed apart.
"""

from html import escape

NOT_RECORDED = "not recorded"
NOT_DECLARED = "not declared"
TITLE = "Decisions"
INTRO = ("Each Decision the Study records, in write order, as the audit reads it (journey --part audit). The write sequence and the "
         "Decision id point to its record. The agent is the one its client declared: it is never authenticated.")
QUEUE_TITLE = "Engine defaults waiting for your review"
QUEUE_INTRO = ("The defaults the engine recorded for the automatic decision authority that no later human Decision of their step "
               "has reviewed in the person's words yet.")
NONE_RECORDED = "No Decision is recorded yet."
NONE_WAITING = "No engine default is waiting for review."
_AGENT_WORDS = (("client", "client"), ("version", "version"), ("model", "model"), ("guide_sha256", "guide sha256"))


def _agent(agent: dict | None) -> str:
    if not agent:
        return NOT_RECORDED
    declared = ", ".join(f"{words} {agent.get(field) or NOT_DECLARED}" for field, words in _AGENT_WORDS)
    return f"declared, not authenticated: {declared}"


def _step(question_id: str | None, names: dict) -> str:
    if not question_id:
        return NOT_RECORDED
    return names.get(question_id.removeprefix("journey:"), question_id) if question_id.startswith("journey:") else question_id


def rows(audit: dict, journey: dict) -> dict:
    """`{rows, waiting}`: one row per Decision of the audit read, then the rows still waiting in the automation review queue."""
    names = {item.get("step"): item.get("name") or item.get("step")
             for item in (journey.get("steps") or {}).get("list") or () if isinstance(item, dict)}
    found = []
    for line in audit["audit"]:
        for decision in line["decisions"]:
            rationale = decision.get("rationale")
            found.append({
                "write_sequence": line["write_sequence"],
                "decision_id": decision["decision_id"],
                "author": decision["author"],
                "agent": _agent(decision.get("agent")),
                "step": _step(decision.get("question_id"), names),
                "question_id": decision.get("question_id"),
                "option": decision["option"],
                "rationale_origin": rationale["origin"] if rationale else NOT_RECORDED,
                "rationale": " ".join(rationale["texts"]) if rationale else NOT_RECORDED,
                "decision_authority": decision.get("authority") or NOT_RECORDED,
                "guidance_depth": decision.get("guidance") or NOT_RECORDED,
                "review": decision.get("automation_review"),
                "applies": decision["applies"],
            })
    return {"rows": found, "waiting": [row for row in found if row["review"] == "waiting"]}


def _row(row: dict) -> str:
    who = f"{escape(row['author'])}<br>{escape(row['agent'])}"
    what = f"{escape(row['step'])}: {escape(row['option'])}"
    why = f"{escape(row['rationale'])} ({escape(row['rationale_origin'])})" if row["rationale_origin"] != NOT_RECORDED else NOT_RECORDED
    record = f"write {row['write_sequence']}<br><code>{escape(row['decision_id'])}</code>"
    cells = (record, who, what, why, escape(row["decision_authority"]), escape(row["guidance_depth"]))
    return (f'<tr data-decision-id="{escape(row["decision_id"])}" data-write-sequence="{row["write_sequence"]}">'
            + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")


def _table(found: list[dict], empty: str) -> str:
    if not found:
        return f"<p>{escape(empty)}</p>"
    heads = ("Record", "Who", "What", "Why", "Decision authority", "Guidance depth")
    return ("<table><thead><tr>" + "".join(f'<th scope="col">{head}</th>' for head in heads) + "</tr></thead><tbody>"
            + "".join(_row(row) for row in found) + "</tbody></table>")


def html(chapter: dict) -> str:
    """The chapter for the lesson page: every Decision, then the defaults waiting for review, each row pointing to its record."""
    return (f'<section id="decisions"><h2>{TITLE}</h2><p>{escape(INTRO)}</p>{_table(chapter["rows"], NONE_RECORDED)}</section>'
            f'<section id="review-queue"><h3>{QUEUE_TITLE}</h3><p>{escape(QUEUE_INTRO)}</p>'
            f'{_table(chapter["waiting"], NONE_WAITING)}</section>')
