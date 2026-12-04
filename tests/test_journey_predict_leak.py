"""The leak test of "Predict before you look" on the real CLI and a real Study folder.

Spec 5.6: "A test greps the extension's process arguments and the Study folder for a planted answer after a full walk and finds
nothing." The synthetic Auto MPG walk of `_parity_late_walk.py` drives a real Study through every state. At each state,
`clients/vscode/test/predict-leak-e2e.ts` opens the journey panel on the vscode stub through the real bridge, answers every
prediction the read lists, and reads the Study again. Every child process it started is checked: its arguments, its environment
and its stdin. After the walk, every file of the Study folder is checked too. The answers must be in the extension's globalState
and nowhere else. It needs Node and the compiled client (`npm ci && npm run compile` in `clients/vscode`), and fails when either
is missing.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from _parity_late_walk import late_walk_study, walk

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "clients" / "vscode"
HARNESS = CLIENT / "out" / "test" / "predict-leak-e2e.js"
LIVE_KEY = "HYPOTRAIL_ANTHROPIC_API_KEY"
PREDICTIONS = "hypotrail.learn.predictions"


def panel_answers(study: Path, memento: Path, position: int) -> dict:
    """The child processes the panel started at one state, the answers it planted, and the globalState it left."""
    node = shutil.which("node")
    if node is None or not HARNESS.is_file():
        pytest.fail(f"the leak test needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT} (node: {node})")
    env = {key: value for key, value in os.environ.items() if key != LIVE_KEY}
    given = {"folder": str(study), "memento": str(memento), "position": position}
    done = subprocess.run(
        [node, str(HARNESS)], input=json.dumps(given), cwd=CLIENT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def leaks(text: str, planted: dict) -> list:
    """The planted answers found in `text`: an answer is known by its question id."""
    return [question for question in planted if question in text]


def test_a_planted_answer_stays_in_global_state_through_a_full_walk(tmp_path, monkeypatch):
    study = late_walk_study(tmp_path, monkeypatch)
    memento = tmp_path / "global-state.json"
    runs = []
    for _ in walk(study, lambda state, read: runs.append((state, panel_answers(study, memento, len(runs))))):
        pass

    assert [state for state, _ in runs][-1] == "after" and len(runs) == 20
    planted = {question: choice for _, run in runs for question, choice in run["planted"].items()}
    # The walk offers the model choice's question at the two states whose Now is that step, as the twin shows it.
    assert {state: sorted(run["planted"]) for state, run in runs if run["planted"]} == {
        "13-model_choice-run": ["regression.model_choice.beats_mean"],
        "14-model_choice-pause": ["regression.model_choice.beats_mean"],
    }
    chosen = {(question, choice) for _, run in runs for question, choice in run["planted"].items()}
    assert len(chosen) == 2, "the second state changes the answer"
    # The answers are kept in globalState, under the Study's key only, and the last answer of each question stands.
    stored = json.loads(memento.read_text(encoding="utf-8"))
    (kept,) = stored[PREDICTIONS].values()
    assert kept == dict(runs)["14-model_choice-pause"]["planted"]

    calls = [call for _, run in runs for call in run["calls"]]
    assert len(calls) >= 2 * len(runs), "the panel read the Study at each state and again after the answers"
    choices = {choice for _, choice in chosen}
    for call in calls:
        where = " ".join(call["args"])
        assert leaks(where, planted) == [], where
        assert not choices & set(call["args"]), where
        for name, value in call["env"].items():
            assert leaks(f"{name}={value}", planted) == [], name
            assert value not in choices and name not in choices, name
        assert leaks(call["stdin"], planted) == [] and call["stdin"] not in choices, call["stdin"]

    files = [path for path in study.rglob("*") if path.is_file()]
    assert files, "the Study folder holds the walk's records"
    for path in files:
        assert leaks(path.read_bytes().decode("utf-8", "replace"), planted) == [], path
