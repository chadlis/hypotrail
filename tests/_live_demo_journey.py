"""The live chat demo (`scripts/parity/live_chat_demo.py`) walked past the final test with a scripted guide and a scripted person in
place of its models, for one combination of the decision authority and the guidance depth: no provider is called.

The guide reads each pause and answers it with the twin's value, or, under the automatic decision authority, asks the extension's
`hypotrail_advance` to take the engine's defaults (`automatic: true`). The person accepts each confirmation and answers each modal of
the extension, the person-only confirmations included, with the button it offers. Each test file of the matrix walks one combination,
so that the CI job's workers walk the four side by side (`--dist loadfile`).
"""

import json
from pathlib import Path

from _mode_matrix import DEFAULT_OPTIONS, STEPS, journey_decisions
from test_live_chat_demo import FINDINGS, call, demo, judge, needs_client, output, patch_models, read_pause, run_demo, study_of

from hypotrail.core import decisions, write_journal

# The value the twin picks at each choice pause (`clients/vscode/test/parity-chat.ts`, CHOICES).
CHOICES = {"success_criterion": "0.1", "model_choice": "linear", "conclusion": "adopt_model"}


class JourneyGuide:
    """A guide that walks the twin's default path to the end. It reads the pause; under `automatic` it advances with the engine's
    defaults; otherwise it answers each pause (a choice is read again with the twin's value first) and advances the work that waits for
    no answer. It ends its turn after each write."""

    def __init__(self, authority):
        self.authority = authority
        self.answered, self.advanced = [], []

    def __call__(self, input, tools, tool_choice, config):
        study = study_of(input)
        if input[-1].role != "tool":
            return call("hypotrail_read_study", {"study": study})
        made = input[-2].tool_calls[0]
        if made.function != "hypotrail_read_study":
            return output("Next.")
        read = read_pause(input[-1].text)
        pause, sequence = read["pause"], read["write_sequence"]
        if self.authority == "automatic":
            self.advanced.append(True)
            return call("hypotrail_advance", {"study": study, "read_sequence": sequence, "automatic": True})
        if pause is None:
            self.advanced.append(False)
            return call("hypotrail_advance", {"study": study, "read_sequence": sequence})
        if pause["kind"] == "choice":
            return call("hypotrail_read_study", {"study": study, "part": "pause", "value": CHOICES[pause["id"]]})
        answer = {"study": study, "pause_id": pause["id"], "read_sequence": sequence}
        answer["option_id"] = "continue" if pause["kind"] == "action" else "adopt"
        if "value" in made.arguments:
            answer["value_id"] = made.arguments["value"]
        self.answered.append(pause["id"])
        return call("hypotrail_answer", answer)


class Agreeing:
    """A person who accepts every confirmation, presses the first button each modal offers, and says "go on" after each turn."""

    def __init__(self, module):
        self.module = module
        self.modals = []

    def __call__(self, input, tools, tool_choice, config):
        last = input[-1].text
        if last.startswith(self.module.CONFIRMATION):
            return output(json.dumps({"action": "continue"}))
        if last.startswith(self.module.MODAL):
            title = last.split("\n")[2]
            buttons = last.rsplit("Buttons: ", 1)[1].rstrip(".").split(", ")
            self.modals.append((title, buttons[0]))
            return output(json.dumps({"action": "choose", "label": buttons[0]}))
        return output(json.dumps({"action": "type", "text": "go on"}))


def walk(tmp_path, monkeypatch, priced, spec, authority, depth):
    """Walk the demo's journey for one combination and check it went past the final test to its conclusion, each Decision taken by the
    one the decision authority names, the person-only confirmations answered by the person."""
    needs_client()
    module = demo()
    guide, person = JourneyGuide(authority), Agreeing(module)
    patch_models(monkeypatch, module, guide, person, judge)
    # The default path needs fewer than 60 answers of the person; a walk that cannot go on stops there instead of at the default 150.
    code, out, printed = run_demo(
        module, tmp_path, spec, priced, "--decision-authority", authority, "--guidance-depth", depth, "--max-person-turns", "60",
    )
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "concluded", summary["stopped"]
    assert (summary["decision_authority"], summary["guidance_depth"]) == (authority, depth)
    assert json.loads((out / "findings.json").read_bytes()) == FINDINGS
    study = Path(summary["study"])
    by_step = journey_decisions(study)
    assert list(by_step) == list(STEPS)
    assert {step: row["option_id"] for step, row in by_step.items()} == DEFAULT_OPTIONS
    every = decisions.records(study)
    assert {(record["decision_authority"], record["guidance_depth"]) for record in every} == {(authority, depth)}
    assert sum("final_test_opening" in entry for entry in write_journal.entries(study)) == 1
    transcript = json.loads((out / "transcript.json").read_bytes())
    answered = [entry for entry in transcript if entry.get("modal")]
    # Each modal of the extension was answered by the person, never by the guide.
    assert answered and all(entry["person"][-1]["action"] == "choose" for entry in answered)
    if authority == "automatic":
        assert {record["author"] for record in every} == {"proxy"}
        # Every advance takes the engine's defaults; under load an advance can stop early, and the next one goes on from there.
        assert guide.answered == [] and guide.advanced and set(guide.advanced) == {True}, (guide.answered, guide.advanced)
        assert person.modals and set(person.modals) == {("Let the automatic decision authority take every remaining Decision?", "Continue automatically")}
    else:
        assert {record["author"] for record in every} == {"human"}
        assert guide.answered[-1] == "conclusion" and True not in guide.advanced
        assert [button for _, button in person.modals] == ["Record", "Open the final test", "Record"]
    return summary
