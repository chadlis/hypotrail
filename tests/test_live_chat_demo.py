"""The live chat demo (`scripts/parity/live_chat_demo.py`), run end to end with its three models patched: no provider is called.

The demo is the exact command the owner runs live, given `--live` and a planted key; `live_models`, its one seam to the provider, is
replaced by Inspect's mock model driven by a script per role, priced by a test price list (`_cost_limit_helpers.priceable`). The guide's
tools are the extension's, served by `clients/vscode/out/test/live-tools-server.js` on the real CLI, so these tests need Node and the
compiled client, as the chat walk does.
"""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from inspect_ai.model import ModelOutput, ModelUsage

from _cost_limit_helpers import MOCK, price_list, priceable, write_price_list
from _study_helpers import run_json

from hypotrail.agentic import runner

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "parity" / "live_chat_demo.py"
SERVER = ROOT / "clients" / "vscode" / "out" / "test" / "live-tools-server.js"
KEY = "sk-ant-planted-not-a-key"
MODELS = ("anthropic/claude-sonnet-5-5", "anthropic/claude-opus-5-5")
# USD 1.02 per call at the helpers' prices (500,000 input tokens at 2, 2,000 output tokens at 10, per million)
COSTLY = ModelUsage(input_tokens=500_000, output_tokens=2_000, total_tokens=502_000)
SMALL = ModelUsage(input_tokens=1_000, output_tokens=100, total_tokens=1_100)
FINDINGS = {
    "summary": "One finding.",
    "findings": [{"severity": "minor", "turns": [2], "rule": "one closed question", "finding": "The picker asks once.", "evidence": "turn 2"}],
}


def demo():
    spec = importlib.util.spec_from_file_location("live_chat_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def module():
    return demo()


@pytest.fixture
def priced(tmp_path):
    with priceable():
        yield write_price_list(tmp_path, price_list(models=(*MODELS, MOCK)))


@pytest.fixture
def spec(tmp_path):
    path = tmp_path / "spec.md"
    path.write_text("# Spec\n\n### 4.1 The loop at each pause\n\nOne pause is one message.\n\n### 4.2 Recording\n\nWords verbatim.\n\n### 4.3 Next\n", encoding="utf-8")
    return path


def needs_client():
    if shutil.which("node") is None or not SERVER.is_file():
        pytest.fail(f"the demo needs Node and the compiled client: run `npm ci && npm run compile` in {SERVER.parents[2]}")


def output(text, usage=SMALL):
    made = ModelOutput.from_content(MOCK, text)
    made.usage = usage
    return made


def call(function, arguments, usage=SMALL):
    made = ModelOutput.for_tool_call(MOCK, function, arguments)
    made.usage = usage
    return made


def tool_texts(messages):
    return [message.text for message in messages if message.role == "tool"]


def study_of(messages):
    return re.search(r"The Hypotrail Study is at (.+)\n", messages[1].text).group(1)


def read_pause(text):
    return json.loads(text.split("\n", 1)[1])


class Guide:
    """Reads the pause, asks the person with the picker, answers the pause, answers again once the person cancelled, then says it is done."""

    def __init__(self):
        self.calls = 0
        self.second_turn_saw = None

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        results = tool_texts(input)
        if len(results) == 0:
            return call("hypotrail_read_study", {"study": study_of(input)})
        read = read_pause(results[0])
        if len(results) == 1:
            options = [{"label": "Let's continue", "recommended": True}, {"label": "Explain first"}]
            return call("vscode_askQuestions", {"questions": [{"question": "Current step: Discover the data.", "options": options}]})
        if len(results) in (2, 3):
            return call("hypotrail_answer", {
                "study": study_of(input), "pause_id": read["pause"]["id"], "option_id": "continue", "read_sequence": read["write_sequence"],
            })
        if input[-1].role == "user" and input[-1].text == "And now?":
            self.second_turn_saw = (input[0].role, input[1].text.startswith("<context>"), len(results))
            return output("Nothing more today.")
        return output("Recorded. The next step waits.")


class Person:
    """Picks "Let's continue", cancels the first confirmation and accepts the second, asks "And now?", then ends the chat."""

    def __init__(self, module):
        self.module = module
        self.confirmations = 0
        self.chats = 0

    def __call__(self, input, tools, tool_choice, config):
        last = input[-1].text
        if last.startswith(self.module.PICKER):
            return output(json.dumps({"action": "pick", "labels": ["Let's continue"]}))
        if last.startswith(self.module.CONFIRMATION):
            self.confirmations += 1
            return output(json.dumps({"action": "cancel" if self.confirmations == 1 else "continue"}))
        if last.startswith(self.module.OPENING):
            return output(json.dumps({"action": "type", "text": "Let's start the study."}))
        self.chats += 1
        if self.chats == 1:
            return output(json.dumps({"action": "type", "text": "And now?"}))
        return output(json.dumps({"action": "end", "reason": "the step is recorded"}))


def judge(input, tools, tool_choice, config):
    return output(json.dumps(FINDINGS))


def patch_models(monkeypatch, module, guide, person, judged=judge):
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    models = {"guide": runner.mock_model(guide), "person": runner.mock_model(person), "judge": runner.mock_model(judged)}
    monkeypatch.setattr(module, "live_models", lambda ids, key: models)


def run_demo(module, tmp_path, spec, priced, *extra):
    out = tmp_path / "out"
    printed = []
    code = module.main(["--live", "--out", str(out), "--spec", str(spec), "--price-list", str(priced), *extra], out=printed)
    return code, out, "\n".join(printed)


def files_under(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


def test_the_demo_walks_with_the_extensions_tools_and_the_persons_picks_and_writes_the_transcript_findings_and_spend(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide = Guide()
    patch_models(monkeypatch, module, guide, Person(module))
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 0, printed
    assert {"summary.json", "transcript.json", "transcript.md", "findings.json", "findings.md", "inspect"} <= {path.name for path in out.iterdir()}
    # The guide's second turn is given the whole conversation: the agent file, the opening, and its first turn's four tool results.
    assert guide.second_turn_saw == ("system", True, 4)
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"] == {"kind": "person_ended", "detail": "the step is recorded"}
    spend = summary["spend_usd"]
    assert all(spend[role] > 0 for role in ("guide", "person", "judge"))
    assert spend["total"] == pytest.approx(spend["guide"] + spend["person"] + spend["judge"]) and spend["total"] <= 20
    transcript = json.loads((out / "transcript.json").read_bytes())
    # Each guide message is noted before the tool call it makes, in the order of the conversation.
    assert [entry.get("tool") or entry["who"] for entry in transcript] == [
        "person", "guide", "hypotrail_read_study", "guide", "vscode_askQuestions", "guide", "hypotrail_answer", "guide", "hypotrail_answer",
        "guide", "person", "guide", "person",
    ]
    assert transcript[1]["text"] == "tool call for tool hypotrail_read_study"
    tools = [entry for entry in transcript if entry["who"] == "tool"]
    assert [entry["tool"] for entry in tools] == ["hypotrail_read_study", "vscode_askQuestions", "hypotrail_answer", "hypotrail_answer"]
    picker = tools[1]
    assert picker["person"] == [{"action": "pick", "labels": ["Let's continue"]}]
    assert json.loads(picker["result"]) == {"answers": [{"question": "Current step: Discover the data.", "selected": ["Let's continue"]}]}
    cancelled, accepted = tools[2], tools[3]
    assert cancelled["confirmation"]["title"] == "Record this Decision in the Hypotrail Study?"
    assert cancelled["person"] == [{"action": "cancel"}] and cancelled["result"] == module.CANCELLED
    assert accepted["person"] == [{"action": "continue"}] and json.loads(accepted["result"])["recorded"].startswith("Recorded · ")
    study = Path(summary["study"])
    _, status, _ = run_json("status", "--study", study)
    assert [d["question_id"] for d in status["decisions"]] == ["journey:discover_data"]
    assert transcript[-1] == {"turn": len(transcript), "who": "person", "action": "end", "text": "the step is recorded"}
    assert json.loads((out / "findings.json").read_bytes()) == FINDINGS
    assert "turn 2" in (out / "findings.md").read_text(encoding="utf-8")
    assert f"### Turn {picker['turn']} · tool vscode_askQuestions" in (out / "transcript.md").read_text(encoding="utf-8")
    assert not [name for name in files_under(out) if KEY.encode() in (out / name).read_bytes()]


class Spender:
    """A guide that reads the Study on every call, each call at USD 1.02, and never stops of its own."""

    def __init__(self):
        self.calls = 0

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        return call("hypotrail_read_study", {"study": study_of(input), "part": "glossary"}, COSTLY)


def test_a_run_that_reaches_the_budget_stops_the_walk_still_judges_and_spends_no_more_than_the_budget(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide = Spender()
    patch_models(monkeypatch, module, guide, Person(module))
    code, out, printed = run_demo(module, tmp_path, spec, priced, "--budget-usd", "20")
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "budget"
    spend = summary["spend_usd"]
    assert spend["guide"] >= summary["walk_limit_usd"] and spend["judge"] > 0 and spend["total"] <= 20
    assert guide.calls == pytest.approx(summary["walk_limit_usd"] / 1.02, abs=2)
    assert json.loads((out / "findings.json").read_bytes()) == FINDINGS


class Failing:
    """A guide whose second call fails as a provider error would."""

    def __init__(self):
        self.calls = 0

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        if self.calls == 2:
            raise RuntimeError("provider failed")
        return call("hypotrail_read_study", {"study": study_of(input)}, COSTLY)


def test_a_failed_run_is_not_started_again_with_a_fresh_budget_and_its_spend_is_recorded(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide = Failing()
    patch_models(monkeypatch, module, guide, Person(module))
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 1, printed
    assert guide.calls == 2
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "error" and summary["spend_usd"]["guide"] == pytest.approx(1.02)


def test_without_live_the_demo_refuses_and_calls_no_model_and_writes_nothing(module, tmp_path, spec, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("a model was built")

    monkeypatch.setattr(module, "live_models", boom)
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    printed = []
    out = tmp_path / "out"
    code = module.main(["--out", str(out), "--spec", str(spec)], out=printed)
    assert code == 2
    assert json.loads(printed[-1])["error"]["code"] == "LIVE_REQUIRED"
    assert not out.exists()


def test_with_live_and_no_key_the_demo_names_the_blocker_and_calls_no_model(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.delenv(module.KEY_VARIABLE, raising=False)
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 5 and "HYPOTRAIL_ANTHROPIC_API_KEY is not set" in printed


@pytest.mark.parametrize("extra, code", [
    (["--study", "/tmp/somewhere"], "STUDY_NEEDS_REAL"),
    (["--real-auto-mpg"], "REAL_INPUTS_MISSING"),
])
def test_the_real_study_is_used_only_with_its_flag_and_its_private_inputs(module, tmp_path, spec, priced, monkeypatch, extra, code):
    for name in ("HYPOTRAIL_TABULAR_DEV_FILE", "HYPOTRAIL_TABULAR_DEV_SHA256", "HYPOTRAIL_TABULAR_FINAL_FILE", "HYPOTRAIL_TABULAR_FINAL_SHA256"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    printed = []
    assert module.main(["--live", "--out", str(tmp_path / "out"), "--spec", str(spec), "--price-list", str(priced), *extra], out=printed) == 2
    assert json.loads(printed[-1])["error"]["code"] == code


def test_the_tool_server_and_the_cli_get_no_provider_key(module, monkeypatch):
    for name in ("HYPOTRAIL_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.setenv(name, KEY)
    monkeypatch.setenv("HYPOTRAIL_TABULAR_DEV_FILE", "/kept")
    env = module.child_environment()
    assert KEY not in env.values() and env["HYPOTRAIL_TABULAR_DEV_FILE"] == "/kept"


def test_the_launcher_help_starts_and_calls_no_model():
    done = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0 and "--budget-usd" in done.stdout
