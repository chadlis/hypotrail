"""The live chat demo (`scripts/parity/live_chat_demo.py`), run end to end with its three models patched: no provider is called.

The demo is the exact command the owner runs live, given `--live` and a planted key; `live_models`, its one seam to the provider, is
replaced by Inspect's mock model driven by a script per role, priced by a test price list (`_cost_limit_helpers.priceable`). The guide's
tools are the extension's, served by `clients/vscode/out/test/live-tools-server.js` on the real CLI, so these tests need Node and the
compiled client, as the chat walk does.
"""

import asyncio
import hashlib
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


async def counted_by_bytes(model, system, text):
    """The provider's token count, replaced: one token per byte, which no provider is asked for."""
    return len(system.encode()) + len(text.encode())


def patch_models(monkeypatch, module, guide, person, judged=judge):
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    models = {"guide": runner.mock_model(guide), "person": runner.mock_model(person), "judge": runner.mock_model(judged)}
    monkeypatch.setattr(module, "live_models", lambda ids, key: models)
    monkeypatch.setattr(module, "count_input_tokens", counted_by_bytes)
    return models


def run_demo(module, tmp_path, spec, priced, *extra):
    out = tmp_path / "out"
    printed = []
    arguments = ["--live", "--out", str(out), "--spec", str(spec), "--price-list", str(priced), "--records", str(tmp_path / "records"), *extra]
    code = module.main(arguments, out=printed)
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
    assert spend["total"] == pytest.approx(spend["guide"] + spend["person"] + spend["judge"]) and spend["total"] <= 3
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


class Spender:
    """A guide that reads the Study on every call and never stops of its own, each call metered at USD 0.12."""

    def __init__(self):
        self.calls = 0

    def __call__(self, input, tools, tool_choice, config):
        self.calls += 1
        return call("hypotrail_read_study", {"study": study_of(input), "part": "glossary"}, MODERATE)


# USD 0.12 per call at the helpers' prices (50,000 input tokens at 2, 2,000 output tokens at 10, per million)
MODERATE = ModelUsage(input_tokens=50_000, output_tokens=2_000, total_tokens=52_000)


class Judge:
    """A judge whose call is metered at USD 0.12, and that keeps the configuration of each call."""

    def __init__(self):
        self.configs = []

    def __call__(self, input, tools, tool_choice, config):
        self.configs.append(config)
        return output(json.dumps(FINDINGS), MODERATE)


def test_a_journey_stops_before_the_call_that_could_pass_its_ceiling_still_judges_and_spends_no_more_than_the_ceiling(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide, judged = Spender(), Judge()
    patch_models(monkeypatch, module, guide, Person(module), judged)
    code, out, printed = run_demo(module, tmp_path, spec, priced, "--budget-usd", "3")
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "ceiling", summary["stopped"]
    assert "could pass the journey's ceiling of USD 3" in summary["stopped"]["detail"]
    spend = summary["spend_usd"]
    # The guide was called while its next call, with the judge's reserve, fitted: several calls, and the last stopped before it was made.
    assert guide.calls > 1 and spend["guide"] == pytest.approx(0.12 * guide.calls)
    assert spend["total"] <= 3 and summary["ceiling_usd"] == 3
    # The judge was still called once, with nothing written to the prompt cache, so that its bound is a plain input's.
    assert len(judged.configs) == 1 and judged.configs[0].cache_prompt is False
    assert json.loads((out / "findings.json").read_bytes()) == FINDINGS


PRICED = {role: {"input": 2.0, "output": 10.0, "input_cache_write": 2.5, "input_cache_read": 0.2} for role in ("guide", "person", "judge")}


def messages_of(*texts):
    from inspect_ai.model import ChatMessageUser

    return [ChatMessageUser(content=text) for text in texts]


def test_the_bound_of_a_call_counts_the_last_metered_input_and_output_and_the_bytes_added_at_the_one_hour_cache_write_rate(module):
    from inspect_ai.model import ChatMessageAssistant

    ceiling = module.Ceiling(3.0, PRICED, lambda: 0.0)
    first = messages_of("x" * 1_000)
    # A first call: one token per byte of its request, its framing, and each message's.
    unmetered = module.message_bytes(first) + module.REQUEST_OVERHEAD_TOKENS + module.MESSAGE_OVERHEAD_TOKENS
    assert ceiling.input_bound("guide", first) == unmetered
    answer = output("ok", ModelUsage(input_tokens=700, input_tokens_cache_write=200, input_tokens_cache_read=100, output_tokens=50, total_tokens=1_050))
    ceiling.after("guide", first, answer)
    added = messages_of("y" * 300)
    following = [*first, answer.message, *added]
    # The next call of the role: what the provider metered of the last one, its output, and the bytes added since.
    bound = 1_000 + 50 + module.message_bytes(added) + module.MESSAGE_OVERHEAD_TOKENS
    assert ceiling.input_bound("guide", following) == bound
    # Every input token at the dearest rate, a cache write at the one-hour rate (2.5 x 2 / 1.25 = 4 per million), and the whole output cap.
    assert ceiling.call_bound("guide", bound) == pytest.approx((bound * 4.0 + 8_192 * 10.0) / 1_000_000)
    # A conversation that is not the last one extended is bounded whole.
    other = messages_of("z" * 10, "w" * 10)
    assert ceiling.input_bound("guide", other) == module.message_bytes(other) + module.REQUEST_OVERHEAD_TOKENS + 2 * module.MESSAGE_OVERHEAD_TOKENS


def test_a_call_whose_bound_with_the_spend_and_the_judges_reserve_could_pass_the_ceiling_is_refused_before_it_is_made(module):
    request = messages_of("hello")

    async def reserve():
        return 1.0

    spent = {"usd": 0.0}
    ceiling = module.Ceiling(3.0, PRICED, lambda: spent["usd"], reserve)
    bound = ceiling.call_bound("person", ceiling.input_bound("person", request))
    spent["usd"] = 2.0 - bound  # spend, bound and reserve make exactly the ceiling: the call is made
    asyncio.run(ceiling.before("person", request))
    spent["usd"] = 2.0 - bound + 0.001
    with pytest.raises(module.CeilingReached, match=r"the next person call could cost up to USD .* it could pass the journey's ceiling of USD 3"):
        asyncio.run(ceiling.before("person", request))


def test_the_judge_is_bounded_by_its_counted_prompt_with_a_margin_at_the_plain_input_rate(module):
    spent = {"usd": 0.0}
    ceiling = module.Ceiling(3.0, PRICED, lambda: spent["usd"])
    expected = ((int(100_000 * module.COUNT_MARGIN) + module.COUNT_OVERHEAD_TOKENS) * 2.0 + 16_000 * 10.0) / 1_000_000
    assert ceiling.judge_bound(100_000) == pytest.approx(expected)
    spent["usd"] = 3.0 - expected
    ceiling.before_judge(100_000)
    spent["usd"] += 0.001
    with pytest.raises(module.CeilingReached, match="the judge's call could cost up to USD"):
        ceiling.before_judge(100_000)


def test_a_judge_whose_counted_prompt_could_pass_the_ceiling_is_not_called_and_no_model_is_called(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    judged = Judge()
    patch_models(monkeypatch, module, Spender(), Person(module), judged)

    async def huge(model, system, text):
        return 1_400_000  # USD 3.1 at the plain input rate with the margin and the output cap: more than the ceiling alone

    monkeypatch.setattr(module, "count_input_tokens", huge)
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "ceiling" and summary["spend_usd"]["total"] == 0
    assert judged.configs == []
    findings = json.loads((out / "findings.json").read_bytes())
    assert list(findings) == ["not_judged"] and "the judge's call could cost up to USD" in findings["not_judged"]


class AnsweringGuide(Guide):
    """The guide of the first test, which notes when it asks to record an answer, so that the next count is the person's confirmation's."""

    def __init__(self, asked):
        super().__init__()
        self.asked = asked

    def __call__(self, input, tools, tool_choice, config):
        made = super().__call__(input, tools, tool_choice, config)
        if made.message.tool_calls and made.message.tool_calls[0].function == "hypotrail_answer":
            self.asked["answer"] = True
        return made


def test_a_ceiling_reached_before_the_persons_answer_inside_a_tool_call_stops_the_journey(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    asked, judged = {"answer": False}, Judge()
    patch_models(monkeypatch, module, AnsweringGuide(asked), Person(module), judged)

    async def counted(model, system, text):
        # Once the guide asked to record an answer, the judge's reserve leaves no room: the person's confirmation is the next call.
        return 1_400_000 if asked["answer"] else len(text.encode())

    monkeypatch.setattr(module, "count_input_tokens", counted)
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 0, printed
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "ceiling" and "the next person call" in summary["stopped"]["detail"], summary["stopped"]
    transcript = json.loads((out / "transcript.json").read_bytes())
    last = transcript[-1]
    # The tool call that asked for the confirmation is kept, unanswered, and recorded nothing.
    assert (last["tool"], "confirmation" in last, "person" in last, "result" in last) == ("hypotrail_answer", True, False, False)
    _, status, _ = run_json("status", "--study", Path(summary["study"]))
    assert status["decisions"] == [] and judged.configs == []


def test_a_budget_above_the_journey_ceiling_is_refused_before_any_model_is_built(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    code, out, printed = run_demo(module, tmp_path, spec, priced, "--budget-usd", "3.01")
    assert code == 2 and json.loads(printed)["error"]["code"] == "ABOVE_CEILING"
    assert not out.exists()


# --- campaigns, each journey replaced ------------------------------------------------------------------------------------------------


class Journeys:
    """`walk_journey` replaced: each journey spends what `spends` gives in turn, and is judged with one finding."""

    def __init__(self, spends):
        self.spends = list(spends)
        self.walked = []

    def __call__(self, args, given, journey, out, ceiling_usd):
        self.walked.append((journey, out, ceiling_usd))
        spent = self.spends.pop(0)
        return {
            "stopped": {"kind": "concluded", "detail": "the Study recorded its conclusion, past the final test"},
            "spend_usd": {"guide": spent, "person": 0.0, "judge": 0.0, "total": spent}, "findings": FINDINGS,
        }


def campaign_of(module, tmp_path, spec, priced, monkeypatch, spends, *extra):
    journeys = Journeys(spends)
    monkeypatch.setattr(module, "walk_journey", journeys)
    monkeypatch.setattr(module, "live_models", lambda *a: pytest.fail("a model was built"))
    monkeypatch.setenv(module.KEY_VARIABLE, KEY)
    code, out, printed = run_demo(module, tmp_path, spec, priced, *extra)
    return code, out, printed, journeys


def test_a_matrix_campaign_walks_the_four_combinations_and_keeps_its_summary_in_one_file(module, tmp_path, spec, priced, monkeypatch):
    code, out, printed, journeys = campaign_of(module, tmp_path, spec, priced, monkeypatch, [1.0, 1.5, 0.5, 2.0], "--campaign", "matrix")
    assert code == 0, printed
    walked = [(journey["scenario"], journey["authority"], journey["depth"]) for journey, _, _ in journeys.walked]
    assert walked == [("A", "accompanied", "junior"), ("A", "accompanied", "senior"), ("A", "automatic", "junior"), ("A", "automatic", "senior")]
    assert [folder for _, folder, _ in journeys.walked] == [out / journey["name"] for journey, _, _ in journeys.walked]
    assert [ceiling for _, _, ceiling in journeys.walked] == [3.0] * 4
    reported = json.loads(printed)
    record = Path(reported["record"])
    assert record.is_file() and record.parent == (tmp_path / "records").resolve()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}-matrix-(?:[0-9a-f]{7,}|unknown)\.md", record.name), record.name
    text = record.read_text(encoding="utf-8")
    assert "USD 3 per journey, USD 15 for the campaign" in text and "Spend: USD 5.0000 in all" in text
    assert "guide `anthropic/claude-sonnet-5-5`" in text and "judge `anthropic/claude-opus-5-5`" in text
    assert "| scenario-a-automatic-senior | A | automatic | senior | concluded | 2.0000 | 0 | 0 | 1 |" in text
    assert text.count("The picker asks once.") == 4 and KEY not in text


def test_the_campaign_ceiling_leaves_a_later_journey_only_what_is_left_and_none_once_it_is_spent(module, tmp_path, spec, priced, monkeypatch):
    monkeypatch.setitem(module.CAMPAIGN_CEILINGS_USD, "matrix", 5.0)
    code, out, printed, journeys = campaign_of(module, tmp_path, spec, priced, monkeypatch, [2.9, 2.0, 0.1, 0.5], "--campaign", "matrix")
    assert code == 0, printed
    assert [ceiling for _, _, ceiling in journeys.walked] == pytest.approx([3.0, 2.1, 0.1])
    reported = json.loads(printed)
    assert reported["journeys"][3] == {
        "journey": "scenario-a-automatic-senior", "stopped": {"kind": "not_walked", "detail": "the campaign's ceiling of USD 5 is spent"},
        "spend_usd": {"total": 0.0},
    }
    assert reported["spend_usd"] == pytest.approx(5.0)


def test_a_scenarios_campaign_walks_scenarios_a_and_b_under_the_axes_given(module, tmp_path, spec, priced, monkeypatch):
    code, out, printed, journeys = campaign_of(
        module, tmp_path, spec, priced, monkeypatch, [1.0, 1.0], "--campaign", "scenarios", "--guidance-depth", "senior",
    )
    assert code == 0, printed
    walked = [(journey["scenario"], journey["authority"], journey["depth"]) for journey, _, _ in journeys.walked]
    assert walked == [("A", "accompanied", "senior"), ("B", "accompanied", "senior")]
    assert "USD 3 per journey, USD 6 for the campaign" in Path(json.loads(printed)["record"]).read_text(encoding="utf-8")


def test_a_campaign_whose_summary_exists_is_refused_before_any_model_is_built(module, tmp_path, spec, priced, monkeypatch):
    code, out, printed, journeys = campaign_of(module, tmp_path, spec, priced, monkeypatch, [1.0])
    assert code == 0 and not out.exists(), printed
    code, out, printed, journeys = campaign_of(module, tmp_path, spec, priced, monkeypatch, [1.0])
    assert code == 2 and json.loads(printed)["error"]["code"] == "RECORD_EXISTS" and journeys.walked == []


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
        return call("hypotrail_read_study", {"study": study_of(input)}, MODERATE)


def test_a_demo_whose_model_call_fails_is_not_started_again_with_a_fresh_budget_and_its_spend_is_recorded(module, tmp_path, spec, priced, monkeypatch):
    needs_client()
    guide = Failing()
    patch_models(monkeypatch, module, guide, Person(module))
    code, out, printed = run_demo(module, tmp_path, spec, priced)
    assert code == 1, printed
    assert guide.calls == 2
    summary = json.loads((out / "summary.json").read_bytes())
    assert summary["stopped"]["kind"] == "error" and summary["spend_usd"]["guide"] == pytest.approx(0.12)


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
FINAL = ("HYPOTRAIL_TABULAR_FINAL_FILE", "HYPOTRAIL_TABULAR_FINAL_SHA256")
WITHHELD = ("HYPOTRAIL_TABULAR_OTHER",)


def plant(monkeypatch):
    for name in ("HYPOTRAIL_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.setenv(name, KEY)
    for name in (*DEVELOPMENT, *FINAL, *WITHHELD):
        monkeypatch.setenv(name, f"/planted/{name}")


def tabular(env):
    return [name for name in env if name.startswith("HYPOTRAIL_TABULAR_")]


def forwarded(env):
    """The demo's own children: no key, the Development and the final-test exports."""
    return KEY not in env.values() and tabular(env) == [*DEVELOPMENT, *FINAL]


def test_the_tool_server_and_the_cli_get_no_provider_key_and_only_the_development_inputs(module, monkeypatch):
    plant(monkeypatch)
    env = module.child_environment()
    assert KEY not in env.values() and tabular(env) == list(DEVELOPMENT)
    assert env["HYPOTRAIL_TABULAR_DEV_FILE"] == "/planted/HYPOTRAIL_TABULAR_DEV_FILE"


def test_the_demos_own_children_get_no_provider_key_and_only_the_development_and_final_test_exports(module, monkeypatch):
    plant(monkeypatch)
    env = module.demo_environment()
    assert forwarded(env)
    assert env["HYPOTRAIL_TABULAR_FINAL_FILE"] == "/planted/HYPOTRAIL_TABULAR_FINAL_FILE"


def test_the_fresh_reviews_github_reads_get_no_final_test_binding(module, monkeypatch):
    plant(monkeypatch)
    loaded = importlib.util.spec_from_file_location("fresh_review", ROOT / "scripts" / "parity" / "fresh_review.py")
    fresh = importlib.util.module_from_spec(loaded)
    loaded.loader.exec_module(fresh)
    monkeypatch.setattr(fresh, "demo", module, raising=False)
    started = []

    def recorded(command, **kwargs):
        started.append(kwargs["env"])
        return subprocess.CompletedProcess(command, 0, stdout=b"{}", stderr=b"")

    monkeypatch.setattr(fresh.subprocess, "run", recorded)
    assert fresh.gh_api("repos/example/example/pulls/1") == b"{}"
    assert len(started) == 1 and KEY not in started[0].values() and tabular(started[0]) == list(DEVELOPMENT)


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


def test_the_demo_study_binds_its_own_synthetic_exports_and_no_inherited_binding(module, tmp_path, monkeypatch):
    inherited = {
        "HYPOTRAIL_TABULAR_FINAL_FILE": str(tmp_path / "inherited-final.csv"),
        "HYPOTRAIL_TABULAR_FINAL_SHA256": "0" * 64,
        "HYPOTRAIL_TABULAR_EXTRA": "unrelated inherited binding",
    }
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)
    work = tmp_path / "work"
    with module.the_study(work, "automatic", "senior") as study:
        named = sorted(name for name in os.environ if name.startswith("HYPOTRAIL_TABULAR_"))
        assert named == sorted([*DEVELOPMENT, *FINAL])
        final = Path(os.environ["HYPOTRAIL_TABULAR_FINAL_FILE"])
        assert final == work / "final.csv" and os.environ["HYPOTRAIL_TABULAR_FINAL_SHA256"] == hashlib.sha256(final.read_bytes()).hexdigest()
        _, audit, _ = run_json("journey", "--study", study, "--part", "audit")
        assert (audit["decision_authority"], audit["guidance_depth"]) == ("automatic", "senior")
    assert {name: os.environ.get(name) for name in inherited} == inherited


def test_the_launcher_help_starts_and_calls_no_model():
    done = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0 and "--budget-usd" in done.stdout


def test_the_judge_reads_the_automatic_opening_of_the_final_test_as_the_owner_s_recorded_design(module):
    """ADR 0012, dated line of 2026-12-07, quoting D-981: "D1: in the automatic decision authority, the agent decides every step, the
    opening of the final test included"; the judge's spec section 4.2 predates it."""
    system = " ".join(module.JUDGE_SYSTEM.split())
    assert ("Under the automatic decision authority, the opening of the final test by the automatic advance, after the person accepted "
            "the extension's modal, is the recorded design and not a finding") in system
    adr = " ".join((ROOT / "docs" / "adr" / "0012-chat-first-the-panel-frozen.md").read_text(encoding="utf-8").split())
    quoted = re.search(r'"(D1: in the automatic decision authority[^"]+)"', system).group(1)
    assert f'"{quoted}"' in adr
