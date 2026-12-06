"""The chat writes the lesson page, the Study notebook and the workbench after the final test is opened (D-981 item D3 on #75).

The scripted chat walk of `_parity_chat_walk` runs to the end on a fresh synthetic Auto MPG Study, the final test opened through the
extension's modal; `clients/vscode/test/chat-deliver-e2e.ts` then asks `hypotrail_deliver` for each deliverable, on the real CLI.
No model is called.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from _parity_late_walk import late_walk_study
from test_run_tool_end_to_end import CLIENT, LIVE_KEY

from hypotrail.ml.tabular import final_test

HARNESS = CLIENT / "out" / "test" / "chat-deliver-e2e.js"
FILES = {"lesson": "lesson.html", "notebook": "notebook.py", "workbench": "workbench.py"}


@pytest.fixture(scope="module")
def delivered(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        study = Path(os.path.realpath(late_walk_study(tmp_path_factory.mktemp("chat-deliver"), patch)))
        node = shutil.which("node")
        assert node is not None and HARNESS.is_file(), f"the walk needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT}"
        env = {key: value for key, value in os.environ.items() if key != LIVE_KEY}
        done = subprocess.run(
            [node, str(HARNESS)], input=json.dumps({"folder": str(study.parent), "study": str(study)}), cwd=CLIENT, env=env,
            capture_output=True, text=True, timeout=1800,
        )
    assert done.returncode == 0, done.stderr
    return study, json.loads(done.stdout)


def test_after_the_opening_the_chat_writes_the_three_deliverables_and_the_notebook_reaches_the_conclusion(delivered):
    study, result = delivered
    assert result.get("error") is None, result.get("error")
    # The walk opened the final test before the deliveries.
    assert final_test.has_opened_before(study)
    folder = study.parent / f"{study.name} deliverables"
    assert [each["deliverable"] for each in result["deliveries"]] == list(FILES)
    assert [call for call in result["delivery_calls"] if call["exit"] != 0] == []
    for each in result["deliveries"]:
        assert f" is written at {folder / FILES[each['deliverable']]}." in each["answer"], each["answer"]
    notebook = (folder / "notebook.py").read_text(encoding="utf-8")
    assert "## Step 13: Final test" in notebook and "## Step 14: Conclusion" in notebook and "Not reached yet" not in notebook


def test_no_sealed_row_reaches_a_delivered_file_or_a_chat_answer(delivered):
    study, result = delivered
    folder = study.parent / f"{study.name} deliverables"
    # The sealed rows are named synthetic-sealed-N.
    shown = [*(path.read_text(encoding="utf-8") for path in folder.iterdir()), *(each["answer"] for each in result["deliveries"]),
             *(call["stdout"] for call in result["delivery_calls"])]
    assert len(shown) >= 3 + 3
    assert [text[:80] for text in shown if "synthetic-sealed" in text] == []
