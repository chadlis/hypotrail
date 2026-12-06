"""The live chat demo (`scripts/parity/live_chat_demo.py`), run end to end with its three models patched: no provider is called.

The demo is the exact command the owner runs live, given `--live` and a planted key; `live_models`, its one seam to the provider, is
replaced by Inspect's mock model driven by a script per role, priced by a test price list (`_cost_limit_helpers.priceable`). The guide's
tools are the extension's, served by `clients/vscode/out/test/live-tools-server.js` on the real CLI, so these tests need Node and the
compiled client, as the chat walk does.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from inspect_ai.log import read_eval_log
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
    return models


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
    # No request was retried: a failed request, which the provider may bill without reporting its usage, ends the demo.
    header = read_eval_log(str(out / summary["inspect_log"]), header_only=True)
    assert header.plan.config.max_retries == 0


# The value the twin picks at each choice pause (`clients/vscode/test/parity-chat.ts`, CHOICES).
CHOICES = {"success_criterion": "0.1", "model_choice": "linear", "conclusion": "adopt_model"}


class Walker:
    """A guide that walks the twin's default path: it reads the pause, answers it (a choice is read again with the twin's value first),
    advances the work that waits for no answer, and ends its turn after each answer and each advance."""

    def __init__(self):
        self.answered = []

    def __call__(self, input, tools, tool_choice, config):
        study = study_of(input)
        if input[-1].role != "tool":
            return call("hypotrail_read_study", {"study": study})
        made = input[-2].tool_calls[0]
        if made.function != "hypotrail_read_study":
            return output("Next.")
        try:
            read = read_pause(input[-1].text)
        except (IndexError, ValueError):
            return output("I am stuck.")
        pause, sequence = read["pause"], read["write_sequence"]
        if pause is None:
            return call("hypotrail_advance", {"study": study, "read_sequence": sequence})
        if pause["kind"] == "choice":
            return call("hypotrail_read_study", {"study": study, "part": "pause", "value": CHOICES[pause["id"]]})
        if pause["kind"] not in ("action", "decision"):
            return output("I am stuck.")
        answer = {"study": study, "pause_id": pause["id"], "read_sequence": sequence}
        answer["option_id"] = "continue" if pause["kind"] == "action" else "adopt"
        if "value" in made.arguments:
            answer["value_id"] = made.arguments["value"]
        self.answered.append(pause["id"])
        return call("hypotrail_answer", answer)


# The modals the walk may meet, by their title: the person records Model choice and opens the final test.
MODEL_CHOICE_MODAL = "Record your Decision at Step 12/14 · Model choice?"


class Agreeing:
    """A person who accepts every confirmation, records the model choice and opens the final test in the extension's modals, and
    says "go on" after each turn. Any other modal fails the walk."""

    def __init__(self, module):
        self.module = module

    def __call__(self, input, tools, tool_choice, config):
        last = input[-1].text
        if last.startswith(self.module.CONFIRMATION):
            return output(json.dumps({"action": "continue"}))
        if last.startswith(self.module.MODAL):
            title = last.split("\n")[2]
            if title == MODEL_CHOICE_MODAL:
                return output(json.dumps({"action": "choose", "label": "Record"}))
            assert title.startswith("Open the final test once, for "), f"an unexpected modal: {title}"
            return output(json.dumps({"action": "choose", "label": "Open the final test"}))
        if "I am stuck." in last:
            return output(json.dumps({"action": "end", "reason": "the guide is stuck"}))
        return output(json.dumps({"action": "type", "text": "go on"}))


class Judge:
    def __init__(self):
        self.prompts = []

    def __call__(self, input, tools, tool_choice, config):
        self.prompts.append("\n".join(message.text for message in input))
        return output(json.dumps(FINDINGS))


def test_the_walk_stops_at_the_final_test_pause_and_the_judge_grades_steps_1_to_12(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide, judged = Walker(), Judge()
    patch_models(monkeypatch, module, guide, Agreeing(module), judged)
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "stopped_before_final_test"
    # The guide answered every pause up to the model choice and never the final test's.
    assert guide.answered[-1] == "model_choice" and "final_test" not in guide.answered
    transcript = json.loads((out / "transcript.json").read_bytes())
    assert transcript[-1]["who"] == "tool" and '"id":"final_test"' in transcript[-1]["result"]
    assert not [entry for entry in transcript if entry.get("tool") == "hypotrail_answer" and entry["input"]["pause_id"] == "final_test"]
    # The only modal is the model choice's, recorded by the person: the walk stops before the final test's.
    modals = [(entry["tool"], entry["modal"]["message"], entry["modal"]["items"], entry["person"][-1]) for entry in transcript if "modal" in entry]
    assert modals == [("hypotrail_answer", MODEL_CHOICE_MODAL, ["Record"], {"action": "choose", "label": "Record"})]
    _, status, _ = run_json("status", "--study", Path(summary["study"]))
    assert "journey:model_choice" in [d["question_id"] for d in status["decisions"]]
    assert "journey:final_test" not in [d["question_id"] for d in status["decisions"]]
    assert {attempt["partition"] for attempt in status["attempts"]} == {"dev"}
    assert len(judged.prompts) == 1 and module.OUT_OF_SCOPE in judged.prompts[0]


class Spender:
    """A guide that reads the Study on every call and never stops of its own. Each call writes 980,000 tokens to the prompt cache.

    After its first call the sample has seen a gap of more than five minutes between two requests, as Inspect's Anthropic provider
    detects it: from then on every cache write of the sample, the judge's included, is billed at the one-hour rate (`cache_write_ttl`).
    """

    def __init__(self, gap):
        self.calls = 0
        self.gap = gap

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        made = call("hypotrail_read_study", {"study": study_of(input), "part": "glossary"}, CACHED)
        self.gap["seen"] = True
        return made


# USD 2.55 a call at the five-minute cache-write rate and 4.02 at the one-hour rate (2.5 x 2 / 1.25 = 4 per million written)
CACHED = ModelUsage(input_tokens=10_000, input_tokens_cache_write=980_000, output_tokens=8_000, total_tokens=998_000)
# USD 4.096 at the one-hour rate
JUDGED = ModelUsage(input_tokens=0, input_tokens_cache_write=984_000, output_tokens=16_000, total_tokens=1_000_000)


def costly_judge(input, tools, tool_choice, config):
    return output(json.dumps(FINDINGS), JUDGED)


def test_a_demo_that_reaches_the_budget_stops_the_walk_still_judges_and_spends_no_more_than_the_budget(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    gap = {"seen": False}
    guide = Spender(gap)
    models = patch_models(monkeypatch, module, guide, Person(module), costly_judge)
    for model in models.values():
        monkeypatch.setattr(model.api, "cache_write_ttl", lambda: "1h" if gap["seen"] else None)
    code, out, printed = run_demo(module, tmp_path, spec, priced, "--budget-usd", "20")
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "budget"
    spend = summary["spend_usd"]
    assert spend["guide"] >= summary["walk_limit_usd"] and spend["judge"] == pytest.approx(4.096)
    assert spend["total"] <= 20
    assert json.loads((out / "findings.json").read_bytes()) == FINDINGS


def test_the_judges_reserve_is_priced_with_the_judges_own_model_at_the_one_hour_cache_write_rate(module, tmp_path, spec, monkeypatch):
    dear = "anthropic/claude-test-judge"
    prices = price_list(models=(*MODELS, MOCK))
    prices["models"][dear] = {"input": 10.0, "output": 50.0, "input_cache_write": 12.5, "input_cache_read": 1.0}
    path = write_price_list(tmp_path, prices)
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    arguments = ["--live", "--out", str(tmp_path / "out"), "--spec", str(spec), "--price-list", str(path), "--budget-usd", "60"]
    given = module.checked(module.parser().parse_args([*arguments, "--judge-model", dear]))
    # 60 less the judge's call (1M written at 12.5 x 2 / 1.25 = 20, and 16,000 output tokens at 50) and one guide call (1M written at
    # 2.5 x 2 / 1.25 = 4, and 8,192 output tokens at 10)
    assert given["walk_limit"] == pytest.approx(60 - (20 + 0.8) - (4 + 0.08192))


def test_a_model_the_price_list_does_not_price_is_refused_before_any_model_is_built(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    code, out, printed = run_demo(module, tmp_path, spec, priced, "--judge-model", "anthropic/claude-unpriced-1")
    assert code == 2 and json.loads(printed)["error"]["code"] == "MODEL_NOT_PRICED"
    assert not out.exists()


class Failing:
    """A guide whose second call fails as a provider error would."""

    def __init__(self):
        self.calls = 0

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        if self.calls == 2:
            raise RuntimeError("provider failed")
        return call("hypotrail_read_study", {"study": study_of(input)}, COSTLY)


def test_a_demo_whose_model_call_fails_is_not_started_again_with_a_fresh_budget_and_its_spend_is_recorded(module, tmp_path, spec, priced, monkeypatch):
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


@pytest.mark.parametrize("extra", [["--real-auto-mpg"], ["--study", "/tmp/somewhere"]])
def test_the_demo_takes_no_real_study(module, tmp_path, spec, priced, monkeypatch, extra):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    with pytest.raises(SystemExit) as refused:
        module.main(["--live", "--out", str(tmp_path / "out"), "--spec", str(spec), "--price-list", str(priced), *extra], out=[])
    assert refused.value.code == 2


DEVELOPMENT = ("HYPOTRAIL_TABULAR_DEV_FILE", "HYPOTRAIL_TABULAR_DEV_SHA256")
WITHHELD = ("HYPOTRAIL_TABULAR_FINAL_FILE", "HYPOTRAIL_TABULAR_FINAL_SHA256", "HYPOTRAIL_TABULAR_OTHER")


def plant(monkeypatch):
    for name in ("HYPOTRAIL_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.setenv(name, KEY)
    for name in (*DEVELOPMENT, *WITHHELD):
        monkeypatch.setenv(name, f"/planted/{name}")


def forwarded(env):
    return KEY not in env.values() and [name for name in env if name.startswith("HYPOTRAIL_TABULAR_")] == list(DEVELOPMENT)


def test_the_tool_server_and_the_cli_get_no_provider_key_and_only_the_development_inputs(module, monkeypatch):
    plant(monkeypatch)
    env = module.child_environment()
    assert forwarded(env)
    assert env["HYPOTRAIL_TABULAR_DEV_FILE"] == "/planted/HYPOTRAIL_TABULAR_DEV_FILE"


def test_the_tool_server_process_is_started_with_that_environment(module, tmp_path, monkeypatch):
    needs_client()
    plant(monkeypatch)
    started = []
    real = subprocess.Popen

    def recorded(*args, **kwargs):
        started.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(module.subprocess, "Popen", recorded)
    server = module.ToolServer(tmp_path)
    server.close()
    assert len(started) == 1 and "env" in started[0] and forwarded(started[0]["env"])


class Leaking:
    """A person whose first message holds the key, so that the transcript does."""

    def __call__(self, input, tools, tool_choice, config):
        if input[-1].text.startswith("You open the chat"):
            return output(json.dumps({"action": "type", "text": f"my key is {KEY}"}))
        return output(json.dumps({"action": "end", "reason": "done"}))


def test_a_key_in_an_output_is_reported_and_the_demo_fails(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    patch_models(monkeypatch, module, lambda *a: output("Hello."), Leaking())
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 1
    assert json.loads(printed)["error"]["code"] == "KEY_IN_OUTPUT" and KEY not in printed


class Timing:
    """A person who times out on the first confirmation dialog, inside the guide's tool call."""

    def __init__(self, module):
        self.module = module

    def __call__(self, input, tools, tool_choice, config):
        last = input[-1].text
        if last.startswith(self.module.CONFIRMATION):
            raise TimeoutError("the person's model timed out")
        if last.startswith(self.module.PICKER):
            return output(json.dumps({"action": "pick", "labels": ["Let's continue"]}))
        if last.startswith(self.module.OPENING):
            return output(json.dumps({"action": "type", "text": "Let's start the study."}))
        return output(json.dumps({"action": "end", "reason": "done"}))


def test_a_failed_person_call_inside_a_tool_ends_the_demo_as_a_failure(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide = Guide()
    patch_models(monkeypatch, module, guide, Timing(module))
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 1, printed
    # The guide made the call whose confirmation failed, and no call after it.
    assert guide.calls == 3
    assert json.loads((out / "summary.json").read_bytes())["stopped"]["kind"] == "error"


class Aside:
    """A person whose first answer carries the key in a field the transcript does not keep: only the Inspect log holds it."""

    def __call__(self, input, tools, tool_choice, config):
        if input[-1].text.startswith("You open the chat"):
            return output(json.dumps({"action": "type", "text": "hello", "aside": KEY}))
        return output(json.dumps({"action": "end", "reason": "done"}))


def test_a_key_held_only_by_the_inspect_log_is_reported(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    patch_models(monkeypatch, module, lambda *a: output("Hello."), Aside())
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    holders = [name for name in files_under(out) if KEY.encode() in (out / name).read_bytes()]
    assert holders == []  # no file holds it in its bytes: the log is compressed
    assert code == 1 and json.loads(printed)["error"]["code"] == "KEY_IN_OUTPUT"


def test_a_log_that_cannot_be_read_back_is_reported_not_raised(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    patch_models(monkeypatch, module, lambda *a: output("Hello."), Person(module))

    def unreadable(*args, **kwargs):
        raise OSError("unreadable")

    # The scan reads the log back through `hypotrail.agentic.live.scan_for_secret`, which names its reader there.
    monkeypatch.setattr("hypotrail.agentic.live.read_eval_log", unreadable)
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 1 and json.loads(printed)["error"]["code"] == "LOG_NOT_FULLY_SCANNED"


def test_the_demo_study_has_only_development_bindings_and_no_final_test_file(module, tmp_path, monkeypatch):
    inherited = {
        "HYPOTRAIL_TABULAR_FINAL_FILE": str(tmp_path / "inherited-final.csv"),
        "HYPOTRAIL_TABULAR_FINAL_SHA256": "0" * 64,
        "HYPOTRAIL_TABULAR_EXTRA": "unrelated inherited binding",
    }
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)
    with module.the_study(tmp_path / "work"):
        named = [name for name in os.environ if name.startswith("HYPOTRAIL_TABULAR_")]
        assert sorted(named) == sorted(DEVELOPMENT)
    assert not (tmp_path / "work" / "final.csv").exists()
    assert {name: os.environ.get(name) for name in inherited} == inherited


def test_live_demo_setup_never_reads_the_synthetic_final_test_file(module, tmp_path, monkeypatch):
    final = tmp_path / "work" / "final.csv"
    original_open = Path.open

    def open_except_final(path, mode="r", *args, **kwargs):
        if path == final and any(character in mode for character in "r+"):
            pytest.fail("Layer 2 setup attempted to read the sealed final-test file")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_except_final)
    with module.the_study(tmp_path / "work") as study:
        assert study.is_dir()


def test_a_path_read_whose_current_step_is_the_final_test_stops_the_walk(module):
    steps = {"total": 14, "current": {"step": "final_test", "n": 13}, "list": []}
    path = "Study path.\n" + json.dumps({"write_sequence": 30, "steps": steps, "ledger": []})
    assert module.at_final_test("hypotrail_read_study", {"part": "path"}, path)
    named = "Write sequence 30. 0 to handle.\n" + json.dumps({"write_sequence": 30, "steps": steps, "pause": {"id": "split"}})
    assert module.at_final_test("hypotrail_read_study", {"step": "split"}, named)
    earlier = {"total": 14, "current": {"step": "model_choice", "n": 12}, "list": []}
    assert not module.at_final_test("hypotrail_read_study", {"step": "final_test"}, "Write sequence 30. 0 to handle.\n" + json.dumps(
        {"write_sequence": 30, "steps": earlier, "pause": {"id": "final_test"}}))


def test_the_launcher_help_starts_and_calls_no_model():
    done = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0 and "--budget-usd" in done.stdout
