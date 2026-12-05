"""The leak test of "Predict before you look" on the real CLI and a real Study folder.

Spec 5.6: "A test greps the extension's process arguments and the Study folder for a planted answer after a full walk and finds
nothing." The synthetic Auto MPG walk of `_parity_late_walk.py` drives a real Study through every state. At each state,
`clients/vscode/test/predict-leak-e2e.ts` opens the journey panel on the vscode stub through the real bridge, answers every
prediction the read lists, and reads the Study again.

A choice id is an ordinary word ("yes", "no", "not_sure"), so a grep for it alone cannot tell a leak from the Study's own text.
The test walks twice, on two fresh and identical Studies: once answering nothing, once answering every offered prediction. Once
the walk's own names (its folders, record ids, digests and times) are set aside, both walks must start the same child processes,
with the same arguments, the same environment changes and the same stdin, and leave the same bytes in every Study file. The
answered walk is also searched directly for each planted question id. The answers must be in the extension's globalState and
nowhere else. Both walks take about eight minutes. It needs Node and the compiled client (`npm ci && npm run compile` in
`clients/vscode`), and fails when either is missing.
"""

import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest
from _parity_late_walk import _rounded, late_walk_study, walk

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "clients" / "vscode"
HARNESS = CLIENT / "out" / "test" / "predict-leak-e2e.js"
LIVE_KEY = "HYPOTRAIL_ANTHROPIC_API_KEY"
PREDICTIONS = "hypotrail.learn.predictions"

# What differs between two walks of identical Studies on its own: record ids, digests, the writing checkout and the times.
_NOISE = (
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"), "UUID"),
    (re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])"), "SHA256"),
    (re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])"), "COMMIT"),
    (re.compile(r"\b([a-z_]+)-[0-9a-f]{16}\b"), r"\1-SHORT"),
    (re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\+00:00|Z)?"), "TIME"),
)


def panel_answers(study: Path, memento: Path, position: int, answer: bool, env: dict) -> dict:
    """The child processes the panel started at one state, the answers it planted, and the globalState it left."""
    node = shutil.which("node")
    if node is None or not HARNESS.is_file():
        pytest.fail(f"the leak test needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT} (node: {node})")
    given = {"folder": str(study), "memento": str(memento), "position": position, "answer": answer}
    done = subprocess.run(
        [node, str(HARNESS)], input=json.dumps(given), cwd=CLIENT, env=env, capture_output=True, text=True, timeout=1500,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def walked(root: Path, monkeypatch, answer: bool) -> dict:
    """One full walk of a fresh Study under `root`, the panel opened at each state: its calls, the env the panel started with, the
    Study and the globalState file."""
    root.mkdir()
    study = late_walk_study(root, monkeypatch)
    memento = root / "global-state.json"
    env = {key: value for key, value in os.environ.items() if key != LIVE_KEY}
    runs = []
    for _ in walk(study, lambda state, read: runs.append((state, panel_answers(study, memento, len(runs), answer, env)))):
        pass
    return {"root": root, "study": study, "memento": memento, "env": env, "runs": runs}


def plain(text: str, root: Path) -> str:
    """`text` with the walk's folder and its own noise set aside; in JSON, a list of record ids is put in a stable order, as
    `_parity_late_walk.kept_text` does."""
    text = text.replace(str(root), "ROOT")
    for pattern, name in _NOISE:
        text = pattern.sub(name, text)
    try:
        return json.dumps(_rounded(json.loads(text)), sort_keys=True)
    except ValueError:
        return text


def channels(walk_: dict) -> Counter:
    """Every child process's arguments, environment change and stdin, and every Study file's bytes, each named by its channel,
    the walk's noise set aside. Two files whose names differ by a record id alone count as two of the same name."""
    root, env = walk_["root"], walk_["env"]
    out = Counter()
    for number, (state, run) in enumerate(walk_["runs"]):
        out[(f"number of calls at {state} ({number})", len(run["calls"]))] += 1
        for index, call in enumerate(run["calls"]):
            where = f"{state} call {index}"
            out[(f"args of {where}", json.dumps([plain(arg, root) for arg in call["args"]]))] += 1
            changed = {key: value for key, value in call["env"].items() if env.get(key) != value}
            changed.update({key: None for key in env if key not in call["env"]})
            out[(f"env of {where}", json.dumps({key: None if value is None else plain(value, root) for key, value in changed.items()}, sort_keys=True))] += 1
            out[(f"stdin of {where}", plain(call["stdin"], root))] += 1
    study = walk_["study"]
    for path in study.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            try:
                content = "\n".join(plain(line, root) for line in data.decode("utf-8").split("\n"))
            except UnicodeDecodeError:
                content = data.hex()
            out[(f"Study file {plain(str(path.relative_to(study)), root)}", content)] += 1
    return out


def leaks(text: str, planted: dict) -> list:
    """The planted answers found in `text` by their question id."""
    return [question for question in planted if question in text]


def test_a_planted_answer_stays_in_global_state_through_a_full_walk(tmp_path, monkeypatch):
    unanswered = walked(tmp_path / "unanswered", monkeypatch, answer=False)
    answered = walked(tmp_path / "answered", monkeypatch, answer=True)
    runs = answered["runs"]

    assert [state for state, _ in runs][-1] == "after" and len(runs) == 20
    assert not any(run["planted"] for _, run in unanswered["runs"]) and not unanswered["memento"].exists()
    planted = {question: choice for _, run in runs for question, choice in run["planted"].items()}
    # The walk offers the model choice's question at the two states whose Now is that step, as the twin shows it.
    assert {state: sorted(run["planted"]) for state, run in runs if run["planted"]} == {
        "13-model_choice-run": ["regression.model_choice.beats_mean"],
        "14-model_choice-pause": ["regression.model_choice.beats_mean"],
    }
    chosen = {(question, choice) for _, run in runs for question, choice in run["planted"].items()}
    assert len(chosen) == 2, "the second state changes the answer"
    # The answers are kept in globalState, under the Study's key only, and the last answer of each question stands.
    stored = json.loads(answered["memento"].read_text(encoding="utf-8"))
    (kept,) = stored[PREDICTIONS].values()
    assert kept == dict(runs)["14-model_choice-pause"]["planted"]

    calls = [call for _, run in runs for call in run["calls"]]
    assert len(calls) >= 2 * len(runs), "the panel read the Study at each state and again after the answers"
    files = [path for path in answered["study"].rglob("*") if path.is_file()]
    assert files, "the Study folder holds the walk's records"

    # Answering changes no child process and no Study file.
    before, after = channels(unanswered), channels(answered)
    differing = sorted({name for name, _ in (before - after) + (after - before)})
    assert differing == [], [(name, value[:300]) for name, value in sorted((after - before).elements()) if name in differing[:5]]

    # And no question id is found in them.
    for call in calls:
        where = " ".join(call["args"])
        assert leaks(where, planted) == [], where
        for name, value in call["env"].items():
            assert leaks(f"{name}={value}", planted) == [], name
        assert leaks(call["stdin"], planted) == [], call["stdin"]
    for path in files:
        assert leaks(path.read_bytes().decode("utf-8", "replace"), planted) == [], path
