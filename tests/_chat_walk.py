"""The journey states the real CLI reaches on a synthetic Auto MPG Study, for the chat tools' end-to-end tests.

`walk` answers each waiting pause through the CLI itself (`journey answer`, `journey advance`) with the core's own recommendation, so
the chat tools can be checked at every state the core serves today. It writes the person's part as data, never calls a model, and stops at
the first refusal, at a terminal pause, or after `limit` states. The states it reaches grow as the journey is wired; the tests assert
the bound at each of them.
"""

import json
import re
import uuid

from test_run_tool_end_to_end import cli

ANSWERABLE = ("action", "decision", "choice")

# A key path offered as a place to look (B3 of spec v2 §4.5): `comparisons[].delta.value`, `partitions.train.n_rows`. A cited segment's own
# `path` is its source and is allowed. File names and abbreviations are not paths, and neither is a machine id (a value under a key named
# `id` or ending in `_id`/`_ids`, or a command's arguments), such as the value id `fit.linear`.
SEGMENT = r"[A-Za-z_]\w+(?:\[\d*\])?"
KEY_PATH = re.compile(rf"\b{SEGMENT}(?:\.{SEGMENT})+|\b[A-Za-z_]\w*\[\d*\]")
FILE_SUFFIXES = {"csv", "data", "names", "json", "jsonl", "md", "txt", "html", "py", "ts", "js", "eval", "toml"}


def _machine_id(key) -> bool:
    return key is not None and (key == "id" or key.endswith(("_id", "_ids")) or key in ("arguments", "command"))


def key_paths(value, *, key=None, cited=False) -> list:
    """Each key path a tool answer holds outside the `path` of a cited segment."""
    if isinstance(value, dict):
        segment = "record_id" in value or "value" in value
        return [found for name, each in value.items() for found in key_paths(each, key=name, cited=segment)]
    if isinstance(value, list):
        return [found for each in value for found in key_paths(each, key=key)]
    if not isinstance(value, str) or (cited and key == "path") or _machine_id(key):
        return []
    return [found for found in KEY_PATH.findall(value) if found.rsplit(".", 1)[-1] not in FILE_SUFFIXES]


def answer_text_paths(text: str) -> list:
    """The key paths of a tool answer made of a summary line and one JSON object."""
    line, _, rest = text.partition("\n")
    return key_paths(line) + (key_paths(json.loads(rest)) if rest.startswith("{") else key_paths(rest))


def _read(folder, *extra) -> dict:
    code, read = cli("journey", f"--study={folder}", "--part=pause", *extra, "--json")
    assert code == 0 and read["ok"] is True, read
    return read


def _answer(folder, read) -> bool:
    pause = read["pause"]
    if pause["kind"] == "choice":
        value = (pause.get("recommended") or {}).get("value_id") or pause["choice_options"][0]["id"]
        read = _read(folder, f"--step={pause['id']}", f"--value={value}")
        pause = read["pause"]
    option = "continue" if pause["kind"] == "action" else "adopt"
    value = [f"--value={pause['value']['id']}"] if pause["kind"] == "decision" and pause.get("value") else []
    code, _ = cli(
        "journey", "answer", f"--study={folder}", f"--pause={pause['id']}", f"--option={option}", *value,
        "--channel=chat_choice", f"--read-sequence={read['write_sequence']}", f"--request-id={uuid.uuid4()}", "--json",
    )
    return code == 0


def _advance(folder) -> bool:
    read = _read(folder)
    code, _ = cli(
        "journey", "advance", f"--study={folder}", f"--read-sequence={read['write_sequence']}", f"--request-id={uuid.uuid4()}", "--json",
    )
    return code == 0


def walk(folder, limit=40):
    """Yield the pause read of each state the real CLI reaches when the person takes the core's recommendation at every pause."""
    for _ in range(limit):
        read = _read(folder)
        yield read
        pause = read["pause"]
        if pause is not None and pause["kind"] in ANSWERABLE:
            if not _answer(folder, read):
                return
            _advance(folder)
        elif pause is None or pause["kind"] == "running":
            if not _advance(folder):
                return
        else:
            return
