"""The branch walk of the guided chat (layer 1) on the real CLI, and what its tests share.

`branch` starts `clients/vscode/test/parity-branches-e2e.ts` on a synthetic Auto MPG Study of `_parity_late_walk`: a scripted
guide reaches each pause through the guide's tools only (read, answer, advance, number check), reads it at `current` and with
the step named, reads every offered value both ways, tries "Explain first", "Change something" and the refusals it is given,
assembles the picker's message of spec v2 §4.1, then answers with the person's reply. A walk may stop at a pause, so that
the Study can be copied there and each copy walked on another branch (`fork`). No model is called.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from _parity_late_walk import STATES, WORDS, advance, late_walk_study, read_pause
from _parity_late_walk import answer as late_answer
from _parity_late_walk import walk as late_walk
from test_run_tool_end_to_end import CLIENT, LIVE_KEY

from hypotrail.core import decisions

HARNESS = CLIENT / "out" / "test" / "parity-branches-e2e.js"
TWIN = Path(__file__).resolve().parent / "fixtures" / "parity" / "reference-en"
GUIDE_SOURCE = "Restatement written by the guide in the chat, shown to the person, who confirmed it."
CLOSED = "Do you adopt this decision?"
# Spec v2 §4.1: the parts of one pause message, in order.
PART_ORDER = ("panel_line", "position", "digest", "evidence", "recommended", "block", "question")


class _Stop(Exception):
    pass


def fresh_study(root: Path, monkeypatch) -> Path:
    return Path(os.path.realpath(late_walk_study(root, monkeypatch)))


def prefix(study: Path, state: str) -> None:
    """Walk `study` through the CLI (no chat tool) to the kept state `state` of `_parity_late_walk`, and stop before its reply."""
    def stop(at, read):
        if at == state:
            raise _Stop

    try:
        for _ in late_walk(study, stop):
            pass
    except _Stop:
        return
    raise AssertionError(f"the walk never reached {state}")


def fork(study: Path, name: str) -> Path:
    """A copy of the Study beside it, in the same workspace folder, to walk on another branch."""
    copy = study.parent / name
    shutil.copytree(study, copy)
    return copy


def branch(
    study: Path, moves: dict, *, stop: str | None = None, first: bool = True, modal: str | None = "Open the final test",
    single: bool = False,
) -> dict:
    """What the scripted guide met on one branch: an event per pause, the end or the pause it stopped at, and every tool call."""
    node = shutil.which("node")
    assert node is not None and HARNESS.is_file(), f"the branch walk needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT}"
    env = {key: value for key, value in os.environ.items() if key != LIVE_KEY}
    request = {
        "folder": str(study.parent), "study": str(study), "moves": moves, "stop": stop, "first": first, "modal": modal, "single": single,
    }
    done = subprocess.run(
        [node, str(HARNESS)], input=json.dumps(request), cwd=CLIENT, env=env, capture_output=True, text=True, timeout=1800,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def answered_walk(study: Path, moves: dict, *, stop: str | None = None, first: bool = True, modal: str | None = "Open the final test") -> dict:
    """A branch whose pauses the scripted guide answers through the tools, one pause per walk, and whose planned work between
    two pauses runs through the CLI: the fits cost no chat tool call. Its events and calls are those of every walk, in order."""
    walked = {"events": [], "calls": [], "modals": []}
    for _ in range(40):
        one = branch(study, moves, stop=stop, first=first, modal=modal, single=True)
        walked["events"] += one["events"]
        walked["calls"] += one["calls"]
        walked["modals"] += one["modals"]
        first = first and not one["events"]
        for key in ("error", "end"):
            if one.get(key) is not None:
                walked[key] = one[key]
                return walked
        if one.get("stopped") == "work":
            work(study)
        elif one.get("stopped") is not None:
            walked["stopped"] = one["stopped"]
            return walked
    raise AssertionError("the walk did not finish within 40 pauses")


def work(study: Path) -> None:
    """Run the planned work through the CLI (`journey advance`) until a pause waits."""
    while (read := read_pause(study))["pause"] is None:
        code, reply = advance(study, read["write_sequence"], f"synthetic-branch-work-{read['write_sequence']}")
        assert code == 0, reply


def resume(study: Path, start: str, state: str) -> None:
    """Walk on through the CLI from the kept state `start` of `_parity_late_walk`, where the Study is, to `state`."""
    names = [name for name, _ in STATES]
    for number, (name, action) in enumerate(STATES[names.index(start):names.index(state)], names.index(start) + 1):
        read = read_pause(study)
        if action == "advance":
            code, reply = advance(study, read["write_sequence"], f"synthetic-branch-{number}")
        elif action is not None:
            value = None if action in ("continue", "adopt", "adopt+advance") else action
            code, reply = late_answer(
                study, read, option="continue" if action == "continue" else "adopt", value=value,
                words=(WORDS[name],) if name in WORDS else (), request_id=f"synthetic-branch-{number}",
            )
            if code == 0 and action == "adopt+advance":
                code, reply = advance(study, reply["write_sequence"], f"synthetic-branch-{number}-work")
        else:
            continue
        assert code == 0, (name, reply)


def events(walked: dict) -> dict:
    """The walk's events by step id (a step met twice keeps its last event)."""
    return {event["step"]: event for event in walked["events"]}


def recorded(study: Path, step: str) -> dict:
    """The one applicable Decision of a journey step."""
    rows = [row for row in decisions.history(study, question_id=f"journey:{step}") if row["applies"]]
    assert len(rows) == 1, (step, rows)
    return rows[0]


def refusal_code(text: str) -> str | None:
    """The code of a tool's refusal, whatever tool gave it: `Refused (CODE): …`, a CLI error object, or a JSON refusal."""
    if found := re.match(r"Refused \(([A-Z_]+)\)", text):
        return found[1]
    for line in reversed(text.split("\n")):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            error = value.get("error") if isinstance(value.get("error"), dict) else value
            if isinstance(error.get("code"), str):
                return error["code"]
    return None


# --- What the tools served, and the twin's own texts ---------------------------------------------------------------------------


def masked(text: str) -> str:
    """A text with each figure replaced: the synthetic Study's figures differ from the reference's (spec v2 §1.2, item 4)."""
    return re.sub(r"-?\d+(?:[.,]\d+)*", "N", text)


def unserialized(text: str) -> str:
    """The twin's Python list of cited segments read as its joined texts (D-517), as `parity-chat.ts` reads it."""
    def joined(match):
        return "".join(a or b for a, b in re.findall(r"'text': (?:\"([^\"]*)\"|'([^']*)')", match[0]))

    return re.sub(r"\[\{'text': .*?\}\](?=$|\n)", joined, text, flags=re.DOTALL)


def _strings(value, out):
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _strings(item, out)
    elif isinstance(value, list):
        if value and all(isinstance(item, dict) and isinstance(item.get("text"), str) for item in value):
            out.append("".join(item["text"] for item in value))  # a text served as cited segments
        for item in value:
            _strings(item, out)


def served_texts(calls) -> list[str]:
    """Every text the tools gave the guide: each line of an answer, and each string of the JSON it holds, segments joined."""
    texts = []
    for call in calls:
        for line in call["text"].split("\n"):
            texts.append(line)
            try:
                _strings(json.loads(line), texts)
            except ValueError:
                pass
    return texts


def twin_lines(twin_text: str) -> list[str]:
    """The twin text's lines, stripped, as its reader sees them (cited segments joined), empty lines left out."""
    return [line.strip() for line in unserialized(twin_text).split("\n") if line.strip()]


def unserved(twin_text: str, texts) -> list[str]:
    """The twin text's lines that no served text holds, figures masked, each by its exact text."""
    bodies = [masked(text) for text in texts]
    return [line for line in twin_lines(twin_text) if not any(masked(line) in body for body in bodies)]


def served(twin_text: str, texts) -> bool:
    """Whether the tools served the twin's own text: each of its lines, figures masked, inside one served text."""
    return bool(twin_lines(twin_text)) and unserved(twin_text, texts) == []


def twin_chat(screen: str) -> list:
    return json.loads((TWIN / f"{screen}.chat.json").read_bytes())


def message_findings(messages) -> dict:
    """Check each `(label, message, kind)` against spec v2 §4.1 and say which are over 150 words or have no position.

    The parts come in the order of the table, the message ends with its question, and a decision's quoted block, not empty, sits
    directly above the closed question. The guide's own words are at most 150 (its file: "Your own words in it are at most 150
    words; the engine's texts you relay are never shortened"); a whole message over 150 words is listed. A message whose read
    gives no row for its step cannot say "Current step: …".
    """
    found = {"over_150_words": set(), "no_position": set()}
    for label, message, kind in messages:
        names = [part["name"] for part in message["parts"]]
        assert names == sorted(names, key=PART_ORDER.index) and names[-1] == "question", (label, names)
        if kind == "decision":
            assert names[-2:] == ["block", "question"] and message["parts"][-1]["text"] == CLOSED, (label, names)
            assert message["parts"][-2]["text"].strip() != ">", label
        assert message["ownWords"] <= 150, (label, message["ownWords"])
        if "position" not in names:
            found["no_position"].add(label)
        if message["words"] > 150:
            found["over_150_words"].add(label)
    return found
