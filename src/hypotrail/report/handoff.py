"""Render a handoff pack from matching Journey, Decision and Evidence reads."""

from collections.abc import Iterator
import re

from hypotrail.core import canonical
from hypotrail.core.cite import fmt_number, parse_path


def _figures(value) -> Iterator[dict]:
    if isinstance(value, dict):
        identifier = value.get("record_id") or value.get("result_id")
        if identifier and {"path", "text", "value"} <= value.keys() and type(value["value"]) in (int, float):
            yield {**value, "record_id": identifier}
        for item in value.values():
            yield from _figures(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _figures(item)


def _sources(figure: dict) -> Iterator[dict]:
    path = figure["path"]
    if not isinstance(path, str):
        return
    if {"reference", "minimum"} <= figure.keys() and path.startswith("tabular.models.control."):
        yield {**figure, "path": "derived.criterion_bound"}
        return
    parts = path.split(".")
    interval = None
    if len(parts) == 4 and parts[:2] == ["tabular", "models"]:
        interval = f"tabular.models.{parts[2]}.intervals.{parts[3]}"
    elif parts[:2] == ["tabular", "differences"] and len(parts) == 4 and parts[-1] == "point":
        interval = ".".join(parts[:-1])
    if not interval or not {"low", "high"} <= figure.keys():
        yield figure
        return
    yield {**figure, "text": figure["text"].partition(" [")[0]}
    for end in ("low", "high"):
        value = figure[end]
        if type(value) in (int, float):
            yield {**figure, "value": value, "text": fmt_number(value, "f2"), "path": f"{interval}.{end}"}


def _registered(records: dict, figure: dict) -> bool:
    current = records.get(figure["record_id"])
    path = figure["path"]
    if current is None or not isinstance(path, str):
        return False
    try:
        for component in parse_path(path):
            if isinstance(current, list):
                if not component.isdecimal():
                    return False
                current = current[int(component)]
            else:
                current = current[component]
    except (IndexError, KeyError, TypeError, ValueError):
        return False
    return type(current) in (float, int) and current == figure["value"]


def _code_block(text: str) -> str:
    largest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(largest + 1, 3)
    return f"{fence}text\n{text}\n{fence}"


def render(reads: dict) -> tuple[dict[str, bytes], set[str]]:
    """Include the original words, their provenance, and only registered numeric citations."""
    journey = reads["journey"]
    records = reads["evidence"]["values"]["byId"]
    fields = ("decision_id", "question_id", "question", "option_id", "option", "level",
              "author", "source", "words", "applies", "cited_ids")
    decisions = [
        {key: row.get(key) for key in fields}
        for row in reads["decisions"]["decisions"]
    ]
    citations = {}
    relevant_steps = [step["value_words"] for step in journey["steps"]["list"]]
    relevant_cards = [
        (question.get("reading"), question.get("cites")) for card in journey["cards"]["steps"] for question in card["questions"]
    ]
    for offered in _figures([relevant_steps, relevant_cards, journey.get("claims")]):
        for figure in _sources(offered):
            if _registered(records, figure):
                key = (figure["record_id"], figure["path"])
                citations[key] = {field: figure[field] for field in ("record_id", "path", "text", "value")}
    limits = [
        item["text"] for item in journey["pills"]["defensible"].get("items", ()) if item.get("text")
    ]
    conclusion = (journey.get("claims") or {}).get("conclusion") or {}
    revision = journey.get("criterion_revision") or {}
    if conclusion.get("status") == "exploratory" or revision.get("status") == "exploratory":
        limits.append("Conclusion: exploratory")
        if note := revision.get("note"):
            limits.append(note)
    pack = {"write_sequence": journey["write_sequence"], "decisions": decisions,
            "citations": list(citations.values()), "limits": limits}

    chapters = ["# Handoff pack", "## Decisions"]
    for row in decisions:
        heading = row["question_id"] or "Decision"
        chapters.append(f'### {heading}\n\n{row["level"] or "—"} · {row["decision_id"]}')
        if not row["question_id"] and row["question"]:
            chapters.append(_code_block(row["question"]))
        option = [value for value in dict.fromkeys((row["option"], row["option_id"])) if value]
        if option:
            chapters.append(_code_block("\n".join(option)))
        if row["source"]:
            chapters.append(_code_block(row["source"]))
        for text in (row["words"] or {}).get("texts", ()):
            chapters.append(_code_block(text))
        if row["cited_ids"]:
            chapters.append("Cited records:\n\n" + _code_block("\n".join(row["cited_ids"])))
    chapters.append("## Cited results")
    chapters.extend(_code_block(f'{item["text"]}\n{item["record_id"]} · {item["path"]}') for item in citations.values())
    chapters.append("## Limits")
    chapters.extend(limits)
    markdown = "\n\n".join(chapters) + "\n"
    return {"handoff.json": canonical.dumps(pack), "handoff.md": markdown.encode("utf-8")}, {
        identifier for identifier, _ in citations
    }
