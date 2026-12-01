"""The scripted chat walk of T25 on the real CLI, and the CLI calls it keeps for the client suite's replay.

`chat_walk` prepares the synthetic Auto MPG Study of `_parity_late_walk` and starts `clients/vscode/test/parity-walk-e2e.ts`, which plays
the guide's part with the registered chat tools and the real bridge. The CLI calls the tools made, with their printed output, are kept
under `clients/vscode/test/cli/parity-chat/walk.json` for `clients/vscode/test/parity-walk.test.ts`, which replays them through the same
tools. Regenerate them with `python tests/_parity_chat_walk.py`.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

from _parity_late_walk import _UUID, kept_text, late_walk_study
from test_run_tool_end_to_end import CLIENT, LIVE_KEY

HARNESS = CLIENT / "out" / "test" / "parity-walk-e2e.js"
KEPT = CLIENT / "test" / "cli" / "parity-chat" / "walk.json"
# The twin texts matched only with their figures masked: they hold the synthetic Study's own figures (parity-walk.test.ts lists them).
MASKED_TEXTS = 8


def chat_walk(tmp_path: Path, monkeypatch) -> tuple:
    """(the Study, what the harness printed) after one scripted walk on a fresh synthetic Study."""
    study = Path(os.path.realpath(late_walk_study(tmp_path, monkeypatch)))
    node = shutil.which("node")
    assert node is not None and HARNESS.is_file(), f"the chat walk needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT}"
    env = {key: value for key, value in os.environ.items() if key != LIVE_KEY}
    done = subprocess.run(
        [node, str(HARNESS)], input=json.dumps({"folder": str(study.parent), "study": str(study)}), cwd=CLIENT, env=env,
        capture_output=True, text=True, timeout=1800,
    )
    assert done.returncode == 0, done.stderr
    return study, json.loads(done.stdout)


def kept_args(args, study) -> list:
    return [_UUID.sub("UUID", argument.replace(str(study), "SCRATCH")) for argument in args]


def kept_calls(result: dict, study) -> list:
    """Each CLI call of the walk as kept: arguments and output with the scratch folder, ids, digests and times replaced."""
    return [
        {"args": kept_args(call["args"], study), "exit": call["exit"], "stdout": kept_text(call["stdout"], study)}
        for call in result["calls"]
    ]


if __name__ == "__main__":
    import sys
    import tempfile

    import pytest

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    with tempfile.TemporaryDirectory() as scratch, pytest.MonkeyPatch.context() as patch:
        made_study, made = chat_walk(Path(scratch), patch)
        # Keep only a walk that reached the end and matched the twin: a failed walk is not a kept output.
        assert made.get("error") is None and made["comparison"]["differences"] == [], made.get("error") or made["comparison"]
        assert made["gaps_served"] == [] and len(made["comparison"]["masked"]) == MASKED_TEXTS, (made["gaps_served"], made["comparison"])
        calls = kept_calls(made, made_study)
    KEPT.parent.mkdir(parents=True, exist_ok=True)
    KEPT.write_text(json.dumps(calls, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
