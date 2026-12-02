"""Spec 5.3 on the real CLI (Parity v1, T26b): a write keeps the journey panel's folds, scroll and focus.

`clients/vscode/test/journey-rerender-e2e.ts` opens the journey panel of a real Auto MPG Study through the real bridge, draws it
in headless Chrome, opens three folds, scrolls and focuses a control, then answers the current pause with the CLI's
`journey answer`. The page must show the new Write sequence within two seconds of the write, with the folds, the scroll and
the focus where they were, and the document must not be replaced.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_tabular_init import initialize, inputs  # noqa: F401  (the fixture)

CLIENT = Path(__file__).resolve().parent.parent / "clients" / "vscode"
HARNESS = CLIENT / "out" / "test" / "journey-rerender-e2e.js"
LIVE_KEY = "HYPOTRAIL_ANTHROPIC_API_KEY"
CHROME = os.environ.get("HYPOTRAIL_CHROME", "/usr/bin/google-chrome")


def test_a_cli_write_rerenders_the_journey_panel_in_place_within_two_seconds(tmp_path, inputs):  # noqa: F811
    node = shutil.which("node")
    if node is None or not HARNESS.is_file():
        pytest.fail(f"the re-render end-to-end test needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT}")
    if not Path(CHROME).is_file():
        pytest.fail(f"the re-render end-to-end test needs Chrome at {CHROME}")
    folder = (tmp_path / "workspace").resolve()
    folder.mkdir()
    study = folder / "auto_mpg"
    initialize(inputs, study)
    env = {key: value for key, value in os.environ.items() if key != LIVE_KEY}

    done = subprocess.run(
        [node, str(HARNESS)], input=json.dumps({"folder": str(folder), "study": str(study)}), cwd=CLIENT, env=env,
        capture_output=True, text=True, timeout=300,
    )

    assert done.returncode == 0, done.stderr
    measured = json.loads(done.stdout)
    assert measured["before"] == {"open": ["probe-a", "probe-b", "probe-c"], "scroll": 1200, "focus": "probe-c~button1"}
    assert measured["after"] == measured["before"]
    assert measured["documents"] == 1
    first, shown = measured["sequence"]
    assert shown > first
    assert shown == measured["answered_sequence"]
    assert measured["step"] == ["discover_data", "prediction_time"]
    assert measured["shown_after_write_ms"] <= 2000, measured
