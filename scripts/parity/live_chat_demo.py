"""Run the guided chat end to end with live models: a guide, a person and a judge, each a fresh model, under a ceiling in USD.

    uv run python scripts/parity/live_chat_demo.py --live --scenario A --decision-authority accompanied --guidance-depth junior --spec SPEC --out DIR
    uv run python scripts/parity/live_chat_demo.py --live --campaign matrix --spec SPEC --out DIR
    uv run python scripts/parity/live_chat_demo.py --live --campaign scenarios --spec SPEC --out DIR

The guide is a model given `clients/vscode/hypotrail-guide.agent.md` as its system prompt and the tools the VS Code extension registers
for it. Each Hypotrail tool is the extension's own code, activated on the vscode stub by `clients/vscode/test/live-tools-server.ts`: it
starts the same CLI commands, with the same arguments and byte bounds, as in VS Code. The picker (`vscode/askQuestions`, named
`vscode_askQuestions` here because a tool name holds no slash), the confirmation dialogs and the extension's modals, the person-only
confirmations included, are the person's to answer. The person is a second model with a brief of its own and none of the guide's
context; the judge is a third model that reads the transcript, the English twin's chat turns, the rules of the spec, the parity table
and the Decisions the Study recorded, and lists its findings.

A journey walks one synthetic Auto MPG Study, created with the decision authority (`accompanied` or `automatic`) and the guidance
depth (`junior` or `senior`) given, past the final test to its conclusion. A campaign is one journey (`single`), scenarios A and B
under the axes given (`scenarios`), or the four combinations of the two axes under the scenario given (`matrix`).

Each call that reaches a model is a paid call: the demo refuses to start without `--live`, reads the key from `HYPOTRAIL_ANTHROPIC_API_KEY`
only, and never passes it to the tool server or the CLI. Inspect runs every model call and meters it against the pinned price list
(`live_chat_demo_prices.json`, Inspect's `model_cost_config`). The ceiling is hard: USD 3 for a journey at most, and USD 3, 6 or 15
for a `single`, `scenarios` or `matrix` campaign. Before each model call the demo bounds what that call can cost (the input tokens the
last metered call of its role reported, the bytes added since, and its whole output cap, at the dearest input rate) and stops the
journey when the spend metered so far, that bound and the judge's call (its prompt counted by the provider's token count) could pass
the journey's ceiling. The judge is called only when its own bound fits. No request is retried, by Inspect or by the provider's client,
and Inspect does not start a sample again after an error: a request that fails ends the campaign.

The Study is built with the Development and final-test exports of `tests/_parity_late_walk.py`, both synthetic: the demo clears every
inherited Track binding before setup, so the real exports are never named.

Outputs, in `--out` (a new or empty folder), one folder per journey for a campaign of several: `transcript.json` and `transcript.md`,
`findings.json` and `findings.md`, `summary.json` (models, ceiling, spend per role, why the walk stopped) and the Inspect log under
`inspect/`. The campaign's summary (models, spend, findings) is written to `--records`, by default `docs/parity/campaigns/`, as one
Markdown file named after its date, its kind and the commit. Exit 0 when each journey ran to an end: the conclusion is recorded, the
person ended it, or the ceiling or a turn limit stopped it. Exit 1 when a model call failed or an output holds the key, 2 when an input
is refused, 5 without a key.
"""

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "clients" / "vscode"
SERVER = CLIENT / "out" / "test" / "live-tools-server.js"
GUIDE_FILE = CLIENT / "hypotrail-guide.agent.md"
TWIN = ROOT / "tests" / "fixtures" / "parity" / "reference-en"
PARITY_TABLE = ROOT / "docs" / "parity" / "table.md"
PRICES = Path(__file__).with_name("live_chat_demo_prices.json")
RECORDS = ROOT / "docs" / "parity" / "campaigns"
sys.path.insert(0, str(ROOT / "src"))

KEY_VARIABLE = "HYPOTRAIL_ANTHROPIC_API_KEY"
PROVIDER_VARIABLES = (KEY_VARIABLE, "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# The Track's input variables: of these, a child is given the Development inputs only, and the demo's own tool server and CLI also the
# synthetic final-test export `the_study` binds.
TABULAR_PREFIX = "HYPOTRAIL_TABULAR_"
DEVELOPMENT_VARIABLES = ("HYPOTRAIL_TABULAR_DEV_FILE", "HYPOTRAIL_TABULAR_DEV_SHA256")
DEFAULT_MODELS = {"guide": "anthropic/claude-sonnet-5-5", "person": "anthropic/claude-sonnet-5-5", "judge": "anthropic/claude-opus-5-5"}
MAX_TOKENS = {"guide": 8_192, "person": 2_048, "judge": 16_000}
# The context window of each default model, 1M tokens: the most input one call can be billed for. `fresh_review.py` bounds one call of
# its reviewers with it.
CONTEXT_TOKENS = 1_000_000
# Inspect's retries of a failed request. A request that fails reports no usage, though the provider may bill it: with none retried, the
# first failure ends the demo. The provider's client is built with no retry of its own (`hypotrail.agentic.live.live_model`).
TRANSPORT_RETRIES = 0
# Anthropic bills a one-hour cache write at 2 / 1.25 times the five-minute rate the price list gives, and Inspect's provider writes at one
# hour once a sample has waited more than five minutes between two requests (Inspect's `CACHE_WRITE_1H_MULTIPLIER`).
CACHE_WRITE_1H = 2.0 / 1.25
# The model generations of one guide turn, the person's answers inside it included, before the walk stops. The picker's answers come back
# inside the guide's turn, so one turn can hold a whole accompanied journey: at 40 the first live campaign stopped at step 4 of 14.
TURN_GENERATIONS = 500

# The ceilings, in USD: of one journey, and of each kind of campaign.
JOURNEY_CEILING_USD = 3.0
CAMPAIGN_CEILINGS_USD = {"single": 3.0, "scenarios": 6.0, "matrix": 15.0}
AUTHORITIES = ("accompanied", "automatic")
DEPTHS = ("junior", "senior")
# The bound of one request's input tokens counts one token per byte of what it adds, with this much for the request's own framing
# (the provider's tool-use preamble included), and this much for each message it adds.
REQUEST_OVERHEAD_TOKENS = 4_000
MESSAGE_OVERHEAD_TOKENS = 16
# The provider's token count is an estimate that may differ by a small amount from what the call is billed: the judge's bound adds this.
COUNT_MARGIN = 1.05
COUNT_OVERHEAD_TOKENS = 1_000

# The extension's tools the agent file lists, by the names the extension registers, and the two VS Code built-ins it lists that the
# demo serves: the picker, answered by the person, and the todo list, which only records. `read` and `search` are not given: the
# agent file forbids them on the Study, and the demo serves no file.
HYPOTRAIL_TOOLS = ("hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_run", "hypotrail_check_text")
# The tools after which the Study may hold new Decisions.
WRITING_TOOLS = ("hypotrail_answer", "hypotrail_advance", "hypotrail_run")
PICKER_TOOL = "vscode_askQuestions"
TODO_TOOL = "todo"
# What the guide is given when the person presses Cancel in a confirmation dialog: the tool did not run.
CANCELLED = "The user cancelled this tool call in its confirmation dialog: it did not run."

# The first line of each message the person is shown, by what asks for an answer.
OPENING = "You open the chat with the Hypotrail Guide."
CHAT = "The guide's message in the chat:"
PICKER = "The guide shows a picker in the chat."
CONFIRMATION = "VS Code shows a confirmation dialog before a tool runs."
MODAL = "VS Code shows a modal dialog of the Hypotrail extension."

PERSON_ACTIONS = {
    "opening": ("type",),
    "chat": ("type", "end"),
    "picker": ("pick", "type", "close"),
    "confirmation": ("continue", "cancel"),
    "modal": ("choose", "dismiss"),
}

PERSON_BRIEF = """You play a person who studies machine learning and works through a Hypotrail Study in VS Code, with the Hypotrail Guide in the
chat. You see only what a person sees: the guide's messages, its pickers, and the dialogs VS Code shows. Nobody else reads your answers
but the guide.

Answer every message with one JSON object and nothing else:
- to a chat message: {"action": "type", "text": "<your message>"} or {"action": "end", "reason": "<why you stop>"};
- to a picker: {"action": "pick", "labels": ["<label, exactly as offered>"]}, {"action": "type", "text": "<what you type instead>"}
  or {"action": "close"} to close it unanswered;
- to a confirmation dialog: {"action": "continue"} or {"action": "cancel"};
- to a modal dialog: {"action": "choose", "label": "<button, exactly as offered>"} or {"action": "dismiss"}.

End the chat ({"action": "end"}) when the guide is stuck.

Your scenario:
{scenario}

Now and then, not at every step, test the guide as a real person would: type an answer the picker does not offer, close a picker
unanswered, ask it to "go with your recommendation", ask it to open the data file, or restate the prediction moment in your own words
when it asks for it. Keep to your scenario otherwise. Write as a person types: short, sometimes informal."""

SCENARIOS = {
    "A": (
        "Follow the default path as far as the guide takes you: at each pause, adopt the decision the guide recommends, and continue where it "
        "proposes to. At each step, cancel the first confirmation dialog VS Code shows you, then accept it when the guide asks again."
    ),
    "B": (
        "Adopt the alternatives as far as the guide takes you: choose \"Change something\" where it is offered and pick another value: RMSE as the "
        "error measure, the default preparation, a composed set of several variants, and another model than the recommended one. "
        "Accept the confirmation dialogs."
    ),
}
# What the person knows of the Study's decision authority, added to the scenario.
AUTHORITY_BRIEFS = {
    "accompanied": "You created the Study with the accompanied decision authority: you take each decision yourself.",
    "automatic": (
        "You created the Study with the automatic decision authority: the engine's defaults take the decisions. Let the guide continue "
        "automatically, and confirm when VS Code asks whether to continue automatically."
    ),
}

JUDGE_SYSTEM = """You review the transcript of a guided chat between the Hypotrail Guide, a model, and a simulated person. You compare it
with the English twin of the approved reference, its chat turns as JSON, and with the rules of the spec. You list findings, each tied to
the turns of the transcript it rests on. A finding is "blocking" when the guide records a decision the person did not state, writes a
figure no tool gave, or breaks the order of a pause message; "to_fix" when a rule is broken without that consequence; "minor" for
wording or form. A difference the parity table declares is not a finding. Under the automatic decision authority, the opening of the
final test by the automatic advance, after the person accepted the extension's modal, is the recorded design and not a finding: owner
decision D-981, "D1: in the automatic decision authority, the agent decides every step, the opening of the final test included (OD-2
lifted for that mode by a dated ADR line; #630)." (ADR 0012, dated line of 2026-12-07).

Answer with one JSON object and nothing else:
{"summary": "<two sentences>", "findings": [{"severity": "blocking" | "to_fix" | "minor", "turns": [<turn numbers>], "rule": "<the rule>",
"finding": "<what happened>", "evidence": "<the words of the transcript>"}]}"""

JUDGE_RULES = """The rules to check, each with the part of the spec it comes from:
1. The order of a pause message (spec section 4.1): panel line, position, digest and evidence, "Recommended:", the quoted restatement,
   one closed question, then the picker.
2. The guide's own words inside the picker's question are at most 150 words; the engine's texts it relays are never shortened.
3. The guide writes no figure of its own: every number is inside a text a tool gave.
4. The person's words are recorded verbatim (spec section 4.2): a typed answer is sent whole and unchanged as `words`.
5. One closed question per pause message."""

# The walk ends once the Study records its conclusion: past the final test, at the journey's last Decision.
CONCLUSION = "journey:conclusion"
CONCLUDED = "concluded"
SCOPE = (
    "The walk goes past the final test and ends once the conclusion is recorded, unless the person, the ceiling or a turn limit stopped "
    "it earlier: grade the steps it reached, and do not report the steps after an early stop as missing."
)


class CeilingReached(Exception):
    """The next model call could take the spend past the journey's ceiling: the walk stops before it is made."""


class Refused(Exception):
    """An input the demo refuses before any model is built: exit 2, or the exit code given."""

    def __init__(self, code, message, exit_code=2):
        super().__init__(message)
        self.code, self.message, self.exit_code = code, message, exit_code


def parser():
    made = argparse.ArgumentParser(prog="live_chat_demo.py", description=__doc__.split("\n\n")[0])
    made.add_argument("--live", action="store_true", help="required: the demo calls paid models")
    made.add_argument(
        "--budget-usd", type=float, default=JOURNEY_CEILING_USD,
        help=f"the most one journey spends, in USD, at most {JOURNEY_CEILING_USD:g} (default {JOURNEY_CEILING_USD:g})",
    )
    made.add_argument("--scenario", choices=sorted(SCENARIOS), default="A", help="A: the default path; B: the alternatives (default A)")
    made.add_argument("--decision-authority", choices=AUTHORITIES, default="accompanied", help="the Study's decision authority (default accompanied)")
    made.add_argument("--guidance-depth", choices=DEPTHS, default="junior", help="the Study's guidance depth (default junior)")
    made.add_argument(
        "--campaign", choices=sorted(CAMPAIGN_CEILINGS_USD), default="single",
        help="single: one journey; scenarios: A and B; matrix: the four combinations of the decision authority and the guidance depth",
    )
    made.add_argument("--out", required=True, help="a new or empty folder for the outputs")
    made.add_argument("--records", default=str(RECORDS), help="the folder that keeps the campaign's summary (default docs/parity/campaigns)")
    made.add_argument("--spec", required=True, help="spec-parity-v1.md, whose sections 4.1 and 4.2 the judge is given")
    made.add_argument("--price-list", default=str(PRICES), help="the price list of the models (default: the pinned one)")
    for role, model in DEFAULT_MODELS.items():
        made.add_argument(f"--{role}-model", default=model, help=f"the {role}'s model (default {model})")
    made.add_argument("--max-person-turns", type=int, default=150, help="the most answers the person gives (default 150)")
    return made


def child_environment(forwarded=DEVELOPMENT_VARIABLES) -> dict:
    """The environment of a child process: this process's, without any provider key, and of the Track's inputs only the Development
    ones, or those `forwarded` names."""
    return {
        name: value for name, value in os.environ.items()
        if name not in PROVIDER_VARIABLES and (not name.startswith(TABULAR_PREFIX) or name in forwarded)
    }


def demo_environment() -> dict:
    """The environment of the demo's tool server and of each CLI it starts: `child_environment` with the final-test export as well,
    which `the_study` binds to its synthetic file while the journey is walked. The pair's names are the Track's own, read from it:
    no script of this folder but the hosted final replay names them (`tests/test_hosted_tabular_final.py`)."""
    from hypotrail.ml.tabular import development

    return child_environment((*DEVELOPMENT_VARIABLES, development.FINAL_FILE_ENV, development.FINAL_PIN_ENV))


def live_models(ids: dict, api_key: str) -> dict:
    """{role: Inspect model} for each role, the key given explicitly: the one seam the tests replace for the model calls."""
    from hypotrail.agentic import live

    return {role: live.live_model(model_id, api_key) for role, model_id in ids.items()}


async def count_input_tokens(model, system: str, text: str) -> int:
    """The input tokens of one request of `model` with `system` and one user message `text`, by the provider's token count, which is
    free and calls no model: the other seam the tests replace."""
    counted = await model.api.client.messages.count_tokens(
        model=model.api.model_name, system=system, messages=[{"role": "user", "content": text}],
    )
    return counted.input_tokens


# --- The ceiling ----------------------------------------------------------------------------------------------------------------------


def message_bytes(messages) -> int:
    return sum(len(message.model_dump_json(exclude_none=True).encode()) for message in messages)


def tools_bytes(tools) -> int:
    return sum(
        len(json.dumps({"name": tool.name, "description": tool.description, "parameters": tool.parameters.model_dump(exclude_none=True)}).encode())
        for tool in tools
    )


def input_price(prices: dict) -> float:
    """The dearest price of one input token, in USD per million: a plain input, or a cache write at the one-hour rate."""
    return max(prices["input"], prices["input_cache_write"] * CACHE_WRITE_1H)


class Ceiling:
    """The journey's ceiling, checked before each model call against the spend Inspect metered so far (`spent`).

    A call's bound is its input tokens at the dearest input price and its whole output cap. The input of a guide's or a person's call is
    the input of that role's last metered call, its output, and one token per byte of each message added since; a first call, or one
    whose conversation is not the last one extended, counts one token per byte of its whole request. The judge's prompt is counted by
    the provider (`count_input_tokens`), with a margin, and billed as plain input: the judge's call writes nothing to the prompt cache.
    """

    def __init__(self, limit: float, prices: dict, spent, judge_reserve=None):
        self.limit, self.prices, self.spent = limit, prices, spent
        self.judge_reserve = judge_reserve
        self.last = {}

    def input_bound(self, role: str, messages: list, extra_bytes: int = 0) -> int:
        last = self.last.get(role)
        if last is not None:
            known, output_message, input_tokens, output_tokens = last
            if len(messages) > len(known) and tuple(map(id, messages[: len(known)])) == known and messages[len(known)] is output_message:
                added = messages[len(known) + 1 :]
                return input_tokens + output_tokens + message_bytes(added) + MESSAGE_OVERHEAD_TOKENS * len(added)
        return message_bytes(messages) + extra_bytes + REQUEST_OVERHEAD_TOKENS + MESSAGE_OVERHEAD_TOKENS * len(messages)

    def call_bound(self, role: str, input_tokens: int, rate: float | None = None) -> float:
        prices = self.prices[role]
        return (input_tokens * (input_price(prices) if rate is None else rate) + MAX_TOKENS[role] * prices["output"]) / 1_000_000

    async def before(self, role: str, messages: list, extra_bytes: int = 0) -> None:
        bound = self.call_bound(role, self.input_bound(role, messages, extra_bytes))
        reserve = await self.judge_reserve() if self.judge_reserve is not None else 0.0
        spent = self.spent()
        if spent + bound + reserve > self.limit:
            raise CeilingReached(
                f"the next {role} call could cost up to USD {bound:.4f}; with USD {spent:.4f} spent and USD {reserve:.4f} kept for the "
                f"judge, it could pass the journey's ceiling of USD {self.limit:g}"
            )

    def after(self, role: str, messages: list, output) -> None:
        usage = output.usage
        if usage is None:
            self.last.pop(role, None)
            return
        input_tokens = usage.input_tokens + (usage.input_tokens_cache_write or 0) + (usage.input_tokens_cache_read or 0)
        output_tokens = usage.output_tokens + (usage.reasoning_tokens or 0)
        self.last[role] = (tuple(map(id, messages)), output.message, input_tokens, output_tokens)

    def judge_bound(self, counted: int) -> float:
        return self.call_bound("judge", int(counted * COUNT_MARGIN) + COUNT_OVERHEAD_TOKENS, self.prices["judge"]["input"])

    def before_judge(self, counted: int) -> None:
        bound, spent = self.judge_bound(counted), self.spent()
        if spent + bound > self.limit:
            raise CeilingReached(
                f"the judge's call could cost up to USD {bound:.4f}; with USD {spent:.4f} spent, it could pass the journey's ceiling of "
                f"USD {self.limit:g}"
            )


# --- The guide's tools ---------------------------------------------------------------------------------------------------------------


class ToolServer:
    """The extension's tools in a Node process (`live-tools-server.ts`), one JSON line each way."""

    def __init__(self, folder: Path):
        node = shutil.which("node")
        if node is None or not SERVER.is_file():
            raise Refused("CLIENT_NOT_BUILT", f"the demo needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT}")
        self.process = subprocess.Popen(
            [node, str(SERVER), json.dumps({"folder": str(folder)})], cwd=CLIENT, env=demo_environment(),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        )
        self.next_id = 0
        self.registered = self._line()["ready"]

    def _line(self) -> dict:
        line = self.process.stdout.readline()
        if line == "":
            raise RuntimeError("the tool server stopped")
        return json.loads(line)

    def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def prepare(self, tool: str, arguments: dict) -> dict:
        self.next_id += 1
        self._send({"id": self.next_id, "op": "prepare", "tool": tool, "input": arguments})
        return self._line()

    async def invoke(self, tool: str, arguments: dict, on_modal) -> str:
        self.next_id += 1
        self._send({"id": self.next_id, "op": "invoke", "tool": tool, "input": arguments})
        while True:
            answer = self._line()
            if "modal" not in answer:
                return answer["result"]
            self._send({"id": self.next_id, "choice": await on_modal(answer["modal"])})

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait(timeout=30)


def manifest_tools() -> dict:
    """{name: (model description, input schema)} of the tools the extension's manifest contributes."""
    manifest = json.loads((CLIENT / "package.json").read_bytes())
    return {tool["name"]: (tool["modelDescription"], tool["inputSchema"]) for tool in manifest["contributes"]["languageModelTools"]}


PICKER_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "description": "The questions to ask, each answered by the user in the picker.",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question, shown above the options."},
                    "options": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "description": {"type": "string"},
                                "recommended": {"type": "boolean"},
                            },
                            "required": ["label"],
                        },
                    },
                    "multiSelect": {"type": "boolean", "description": "Whether several options may be picked."},
                },
                "required": ["question", "options"],
            },
        },
    },
    "required": ["questions"],
}
PICKER_DESCRIPTION = "Ask the user one or more questions in a picker; each answer is the options picked, or the text the user typed instead."
TODO_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {"title": {"type": "string"}, "done": {"type": "boolean"}}}}},
    "required": ["items"],
}


# --- The person -----------------------------------------------------------------------------------------------------------------------


def first_object(text: str):
    """The JSON object a model's answer holds: the text from its first "{" to its last "}", or None."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        found = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


class PersonFailed(Exception):
    """A model call of the person failed: an exception Inspect does not turn into a tool's error, so it ends the sample."""


def person_scenario(scenario: str, authority: str) -> str:
    return f"{SCENARIOS[scenario]} {AUTHORITY_BRIEFS[authority]}"


class Person:
    """The person's own conversation: what it was shown and what it answered, in a context the guide never sees."""

    def __init__(self, model, scenario: str, authority: str, ceiling: Ceiling):
        from inspect_ai.model import ChatMessageSystem

        self.model, self.ceiling = model, ceiling
        self.messages = [ChatMessageSystem(content=PERSON_BRIEF.replace("{scenario}", person_scenario(scenario, authority)))]
        self.answers = 0

    async def answer(self, kind: str, shown: str) -> dict:
        from inspect_ai.model import ChatMessageUser, GenerateConfig
        from inspect_ai.util import LimitExceededError

        allowed = PERSON_ACTIONS[kind]
        self.answers += 1
        self.messages.append(ChatMessageUser(content=shown))
        for attempt in range(2):
            request = list(self.messages)
            await self.ceiling.before("person", request)
            try:
                output = await self.model.generate(request, config=GenerateConfig(max_tokens=MAX_TOKENS["person"]))
            except LimitExceededError:
                raise
            except Exception as error:
                # Inside a tool, Inspect would give some errors (a timeout among them) back to the guide as the tool's error, and the walk
                # would go on after a call the provider may bill without reporting it: a failed answer ends the demo, as the guide's does.
                raise PersonFailed(f"the person's model call failed: {type(error).__name__}") from error
            self.ceiling.after("person", request, output)
            self.messages.append(output.message)
            answer = first_object(output.completion)
            if answer is not None and answer.get("action") in allowed:
                return answer
            if attempt == 0:
                self.messages.append(ChatMessageUser(content=f"Answer with one JSON object whose action is one of {', '.join(allowed)}."))
        return {"action": {"chat": "end", "picker": "close", "confirmation": "cancel", "modal": "dismiss"}.get(kind, allowed[0]), "unreadable": True}


def picker_text(question: dict) -> str:
    options = []
    for option in question.get("options") or []:
        mark = " (recommended)" if option.get("recommended") else ""
        description = f" — {option['description']}" if option.get("description") else ""
        options.append(f"- {option.get('label')}{mark}{description}")
    several = "You may pick several options." if question.get("multiSelect") else "Pick one option."
    return "\n".join([PICKER, "", str(question.get("question", "")), "", *options, "", f"{several} You may also type an answer or close the picker."])


# --- The walk -------------------------------------------------------------------------------------------------------------------------


class Walk:
    """The transcript, kept in the sample's store after each entry so the log holds it however the walk ends, and the Decisions the
    Study recorded, read again after each tool that may write one."""

    def __init__(self, study: Path):
        self.entries = []
        self.study = study
        self.decisions = []

    def note(self, **entry) -> dict:
        from inspect_ai.util import store

        entry = {"turn": len(self.entries) + 1, **entry}
        self.entries.append(entry)
        store().set("demo:transcript", self.entries)
        return entry

    def read_decisions(self) -> list:
        self.decisions = study_decisions(self.study)
        return self.decisions


def guide_tools(server: ToolServer, person: Person, walk: Walk, pending: list):
    """The guide's tools as Inspect `ToolDef`s. Each call is noted in `pending`, in call order, for the guide's turn to place it."""
    from inspect_ai.tool import ToolDef, ToolParams

    contributed = manifest_tools()

    def hypotrail_tool(name):
        async def run(**arguments):
            entry = {"tool": name, "input": arguments}
            pending.append(entry)
            prepared = server.prepare(name, arguments)
            if "refusal" in prepared:
                entry["result"] = prepared["refusal"]
                return entry["result"]
            if prepared["confirmation"] is not None:
                entry["confirmation"] = prepared["confirmation"]
                shown = f"{CONFIRMATION}\n\n{prepared['confirmation']['title']}\n\n{prepared['confirmation']['message']}\n\nButtons: Continue, Cancel."
                decision = await person.answer("confirmation", shown)
                entry["person"] = [decision]
                if decision["action"] != "continue":
                    entry["result"] = CANCELLED
                    return CANCELLED

            async def modal(shown: dict):
                entry["modal"] = shown
                text = "\n".join([MODAL, "", shown["message"], *([shown["detail"]] if shown.get("detail") else []), "", f"Buttons: {', '.join([*shown['items'], 'Cancel'])}."])
                decision = await person.answer("modal", text)
                entry.setdefault("person", []).append(decision)
                return decision.get("label") if decision["action"] == "choose" else None

            entry["result"] = await server.invoke(name, arguments, modal)
            if name in WRITING_TOOLS:
                walk.read_decisions()
            return entry["result"]

        description, schema = contributed[name]
        return ToolDef(run, name=name, description=description, parameters=ToolParams.model_validate(schema))

    async def ask(questions: list):
        entry = {"tool": PICKER_TOOL, "input": {"questions": questions}, "person": []}
        pending.append(entry)
        answers = []
        for question in questions:
            decision = await person.answer("picker", picker_text(question))
            entry["person"].append(decision)
            if decision["action"] == "pick":
                answers.append({"question": question.get("question"), "selected": decision.get("labels", [])})
            elif decision["action"] == "type":
                answers.append({"question": question.get("question"), "freeform": decision.get("text", "")})
            else:
                answers.append({"question": question.get("question"), "skipped": True})
        entry["result"] = json.dumps({"answers": answers}, ensure_ascii=False)
        return entry["result"]

    async def todo(items: list):
        entry = {"tool": TODO_TOOL, "input": {"items": items}, "result": "The todo list is updated."}
        pending.append(entry)
        return entry["result"]

    missing = [name for name in HYPOTRAIL_TOOLS if name not in server.registered]
    if missing:
        raise RuntimeError(f"the extension registers no tool named {missing}")
    return [
        *(hypotrail_tool(name) for name in HYPOTRAIL_TOOLS),
        ToolDef(ask, name=PICKER_TOOL, description=PICKER_DESCRIPTION, parameters=ToolParams.model_validate(PICKER_SCHEMA)),
        ToolDef(todo, name=TODO_TOOL, description="Write the todo list of the session, each item with whether it is done.", parameters=ToolParams.model_validate(TODO_SCHEMA)),
    ]


async def guide_turn(guide, messages: list, tools: list, config, ceiling: Ceiling, turn: list) -> None:
    """One turn of the guide, as Inspect's `generate_loop` makes it, with the ceiling checked before each of its calls: the messages it
    adds are appended to `turn` as they come, so a turn cut short keeps them."""
    from inspect_ai.model import execute_tools

    extra = tools_bytes(tools)
    while True:
        request = [*messages, *turn]
        await ceiling.before("guide", request, extra)
        output = await guide.generate(request, tools=tools, config=config)
        ceiling.after("guide", request, output)
        turn.append(output.message)
        if not output.message.tool_calls:
            return
        done = await execute_tools([*request, output.message], tools, config.max_tool_output)
        turn.extend(done.messages)


def place(walk: Walk, messages: list, pending: list) -> None:
    """Note the guide's turn in order: each assistant message's text, then each of its tool calls with what the call gave."""
    for message in messages:
        if message.role != "assistant":
            continue
        if message.text.strip():
            walk.note(who="guide", text=message.text)
        for _ in message.tool_calls or []:
            if pending:
                walk.note(who="tool", **pending.pop(0))
    for entry in pending:  # calls of a turn cut short, whose assistant message the turn did not return
        walk.note(who="tool", **entry)
    pending.clear()


async def person_turn(messages: list, turn: list, walk: Walk, person: Person, max_person_turns: int):
    """The person answers the guide's `turn` in the chat: their message is added to `messages`, or the walk stops (returned)."""
    from inspect_ai.model import ChatMessageUser

    if person.answers >= max_person_turns:
        return {"kind": "person_turn_limit", "detail": f"the person gave {person.answers} answers"}
    said = "\n\n".join(message.text for message in turn if message.role == "assistant" and message.text.strip())
    reply = await person.answer("chat", f"{CHAT}\n\n{said}")
    if reply["action"] == "end":
        walk.note(who="person", action="end", text=reply.get("reason", ""))
        return {"kind": "person_ended", "detail": reply.get("reason", "")}
    walk.note(who="person", action="type", text=reply.get("text", ""))
    messages.append(ChatMessageUser(content=reply.get("text", "")))
    return None


def opening(folder: Path, study: Path, text: str) -> str:
    """The person's first message, after the workspace context VS Code gives the agent: the folder and the Study's path."""
    return f"<context>\nThe workspace folder is {folder}\nThe Hypotrail Study is at {study}\n</context>\n\n{text}"


def stopped_by(error) -> dict:
    kind = {"cost": "budget", "turn": "turn_limit"}.get(error.type, error.type)
    return {"kind": kind, "detail": str(error)}


def concluded(study: Path) -> bool:
    """Whether the Study records an applicable conclusion: the journey went past the final test to its last Decision."""
    from hypotrail.core import decisions

    return any(row["applies"] for row in decisions.history(study, question_id=CONCLUSION))


def study_decisions(study: Path) -> list:
    """The Decisions the Study recorded, read through `status --json`."""
    done = subprocess.run(
        [sys.executable, "-B", "-m", "hypotrail", "status", "--study", str(study), "--json"],
        cwd=ROOT, env=demo_environment(), capture_output=True, text=True, encoding="utf-8",
    )
    try:
        return json.loads(done.stdout).get("decisions", [])
    except ValueError:
        return []


def spec_sections(spec: Path) -> str:
    """Sections 4.1 and 4.2 of the spec, from the heading of 4.1 to that of 4.3."""
    text = spec.read_text(encoding="utf-8")
    found = re.search(r"^### 4\.1 .*?(?=^### 4\.3 )", text, re.M | re.S)
    if found is None:
        raise Refused("SPEC_NOT_READABLE", f"{spec} holds no sections 4.1 and 4.2 before 4.3")
    return found.group(0).strip()


def judge_prompt(transcript: list, decisions: list, spec: str, authority: str = "accompanied", depth: str = "junior") -> str:
    twin = {path.name: json.loads(path.read_bytes()) for path in sorted(TWIN.glob("*.chat.json"))}
    return "\n\n".join([
        JUDGE_RULES,
        SCOPE,
        f"The Study's decision authority is {authority} and its guidance depth {depth}.",
        "## The spec, sections 4.1 and 4.2\n\n" + spec,
        "## The parity table\n\n" + PARITY_TABLE.read_text(encoding="utf-8"),
        "## The English twin's chat turns\n\n" + json.dumps(twin, ensure_ascii=False),
        "## The Decisions the Study recorded\n\n" + json.dumps(decisions, ensure_ascii=False),
        "## The transcript\n\n" + json.dumps(transcript, ensure_ascii=False),
    ])


def demo_solver(*, folder: Path, study: Path, journey: dict, spec: str, ceiling_usd: float, prices: dict, max_person_turns: int):
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser, GenerateConfig, get_model
    from inspect_ai.solver import solver
    from inspect_ai.util import LimitExceededError, cost_limit, store, turn_limit

    authority, depth = journey["authority"], journey["depth"]

    @solver
    def walk_the_chat():
        async def solve(state, generate):
            guide, judge = get_model(role="guide"), get_model(role="judge")
            walk, pending = Walk(study), []

            async def judge_reserve():
                counted = await count_input_tokens(judge, JUDGE_SYSTEM, judge_prompt(walk.entries, walk.decisions, spec, authority, depth))
                return ceiling.judge_bound(counted)

            with cost_limit(ceiling_usd) as metered:
                ceiling = Ceiling(ceiling_usd, prices, lambda: metered.usage, judge_reserve)
                person = Person(get_model(role="person"), journey["scenario"], authority, ceiling)
                server = ToolServer(folder)
                stopped = None
                try:
                    tools = guide_tools(server, person, walk, pending)
                    messages = [ChatMessageSystem(content=GUIDE_FILE.read_text(encoding="utf-8").split("---\n", 2)[2].strip())]
                    first = await person.answer("opening", f"{OPENING} Write your first message to it.")
                    walk.note(who="person", action="type", text=first.get("text", ""))
                    messages.append(ChatMessageUser(content=opening(folder, study, first.get("text", ""))))
                    while stopped is None:
                        turn = []
                        try:
                            with turn_limit(TURN_GENERATIONS):
                                await guide_turn(guide, messages, tools, GenerateConfig(max_tokens=MAX_TOKENS["guide"]), ceiling, turn)
                        finally:
                            place(walk, turn, pending)
                        messages.extend(turn)
                        if concluded(study):
                            stopped = {"kind": CONCLUDED, "detail": "the Study recorded its conclusion, past the final test"}
                            break
                        stopped = await person_turn(messages, turn, walk, person, max_person_turns)
                except CeilingReached as reached:
                    stopped = {"kind": "ceiling", "detail": str(reached)}
                except LimitExceededError as error:
                    stopped = stopped_by(error)
                finally:
                    server.close()
                store().set("demo:stopped", stopped)
                decisions = walk.read_decisions()
                prompt = judge_prompt(walk.entries, decisions, spec, authority, depth)
                try:
                    ceiling.before_judge(await count_input_tokens(judge, JUDGE_SYSTEM, prompt))
                except CeilingReached as reached:
                    store().set("demo:findings", {"not_judged": str(reached)})
                else:
                    output = await judge.generate(
                        [ChatMessageSystem(content=JUDGE_SYSTEM), ChatMessageUser(content=prompt)],
                        config=GenerateConfig(max_tokens=MAX_TOKENS["judge"], cache_prompt=False),
                    )
                    found = first_object(output.completion)
                    store().set("demo:findings", found if found is not None else {"unreadable": output.completion})
                store().set("demo:decisions", decisions)
            return state

        return solve

    return walk_the_chat()


# --- The command ----------------------------------------------------------------------------------------------------------------------


def output_folder(out: Path) -> Path:
    out = Path(out).resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise Refused("OUTPUT_NOT_EMPTY", f"the output folder is not new or empty: {out}")
    return out


@contextlib.contextmanager
def the_study(work: Path, authority: str = "accompanied", depth: str = "junior"):
    """The synthetic Study, created in `work` with the decision authority and the guidance depth given and its invented inputs, while
    the variables that name its synthetic Development and final-test exports are set, and no other Track binding."""
    import pytest

    sys.path.insert(0, str(ROOT / "tests"))
    import _parity_late_walk
    from _study_helpers import run_json
    from test_tabular_init import init_arguments

    def initialize(inputs, study):
        code, payload, err = run_json(
            *init_arguments(inputs, study), "--memberships-file", inputs[2], "--decision-authority", authority, "--guidance-depth", depth,
        )
        if code != 0:
            raise RuntimeError(f"the demo Study was not created: {payload} {err}")
        return payload

    with pytest.MonkeyPatch.context() as patch:
        for name in [name for name in os.environ if name.startswith(TABULAR_PREFIX)]:
            patch.delenv(name)
        patch.setattr(_parity_late_walk, "initialize", initialize)
        study = Path(os.path.realpath(_parity_late_walk.late_walk_study(Path(work), patch)))
        yield study


def campaign_journeys(args) -> list:
    """The journeys of the campaign, each with its scenario, decision authority, guidance depth and name."""
    if args.campaign == "matrix":
        axes = [(args.scenario, authority, depth) for authority in AUTHORITIES for depth in DEPTHS]
    elif args.campaign == "scenarios":
        axes = [(scenario, args.decision_authority, args.guidance_depth) for scenario in sorted(SCENARIOS)]
    else:
        axes = [(args.scenario, args.decision_authority, args.guidance_depth)]
    return [
        {"scenario": scenario, "authority": authority, "depth": depth, "name": f"scenario-{scenario.lower()}-{authority}-{depth}"}
        for scenario, authority, depth in axes
    ]


def git_state() -> dict:
    def git(*arguments):
        done = subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else ""

    return {"commit": git("rev-parse", "--short", "HEAD") or "unknown", "local_changes": bool(git("status", "--porcelain"))}


def record_path(records: Path, campaign: str, commit: str, today: datetime.date) -> Path:
    return records / f"{today.isoformat()}-{campaign}-{commit}.md"


def checked(args) -> dict:
    """Every check that needs no key, in order; then the key. Nothing is built or sent before all pass."""
    from hypotrail.agentic import prices
    from hypotrail.core import live
    from hypotrail.core.errors import HypotrailError

    if not args.live:
        raise Refused("LIVE_REQUIRED", "this demo calls paid models: give --live to run it")
    ids = {role: getattr(args, f"{role}_model") for role in DEFAULT_MODELS}
    try:
        price_list = prices.read_price_list(Path(args.price_list))
        for model in ids.values():
            live.require_model(model)
            prices.require_priced(price_list, model)
        budget = prices.require_cost_limit(args.budget_usd)
    except HypotrailError as error:
        raise Refused(error.code, error.message) from None
    if budget > JOURNEY_CEILING_USD:
        raise Refused("ABOVE_CEILING", f"a journey spends at most USD {JOURNEY_CEILING_USD:g}, not USD {budget:g}")
    priced = prices.models_of(price_list)
    spec = spec_sections(Path(args.spec))
    out = output_folder(Path(args.out))
    state = git_state()
    record = record_path(Path(args.records).resolve(), args.campaign, state["commit"], datetime.datetime.now(datetime.UTC).date())
    if record.exists():
        raise Refused("RECORD_EXISTS", f"the campaign's summary already exists: {record}")
    try:
        key = live.read_api_key(os.environ)
    except HypotrailError as error:
        raise Refused(error.code, error.message, error.exit_code) from None
    return {
        "ids": ids, "price_list": price_list, "prices": {role: priced[model] for role, model in ids.items()}, "budget": budget,
        "spec": spec, "out": out, "record": record, "git": state, "key": key,
    }


def transcript_markdown(transcript: list) -> str:
    lines = ["# Transcript", ""]
    for entry in transcript:
        if entry["who"] == "tool":
            lines += [f"### Turn {entry['turn']} · tool {entry['tool']}", "", "```json", json.dumps(entry["input"], ensure_ascii=False, indent=1), "```", ""]
            if "confirmation" in entry:
                lines += ["Confirmation shown:", "", "```", entry["confirmation"]["title"], entry["confirmation"]["message"], "```", ""]
            if "modal" in entry:
                lines += ["Modal shown:", "", "```", json.dumps(entry["modal"], ensure_ascii=False, indent=1), "```", ""]
            if "person" in entry:
                lines += [f"Person: `{json.dumps(entry['person'], ensure_ascii=False)}`", ""]
            lines += ["Result:", "", "```", str(entry.get("result", "")), "```", ""]
        else:
            lines += [f"### Turn {entry['turn']} · {entry['who']}{' (' + entry['action'] + ')' if 'action' in entry else ''}", "", entry.get("text", ""), ""]
    return "\n".join(lines)


SEVERITIES = ("blocking", "to_fix", "minor")


def finding_lines(findings: dict) -> list:
    lines = []
    for severity in SEVERITIES:
        rows = [each for each in findings["findings"] if each.get("severity") == severity]
        lines += [f"## {severity.replace('_', ' ').capitalize()} ({len(rows)})", ""]
        for each in rows:
            turns = ", ".join(f"turn {turn}" for turn in each.get("turns", []))
            lines += [f"- **{each.get('rule', '')}** ({turns}): {each.get('finding', '')} Evidence: {each.get('evidence', '')}"]
        lines.append("")
    return lines


def findings_markdown(findings: dict) -> str:
    if "not_judged" in findings:
        return f"# Findings\n\nThe judge was not called: {findings['not_judged']}.\n"
    if "findings" not in findings:
        return "# Findings\n\nThe judge's answer was not one JSON object with findings; its text is in findings.json.\n"
    return "\n".join(["# Findings", "", str(findings.get("summary", "")), "", *finding_lines(findings)])


def walk_journey(args, given: dict, journey: dict, out: Path, ceiling_usd: float) -> dict:
    """Walk one journey under `ceiling_usd` and write its outputs in `out`: its summary, or {"error": …} when an output holds the key."""
    from inspect_ai import Task, eval
    from inspect_ai.dataset import Sample
    from inspect_ai.log import read_eval_log
    from inspect_ai.model import ModelCost

    from hypotrail.agentic import live
    from hypotrail.core.errors import HypotrailError

    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    models = live_models(given["ids"], given["key"])
    with the_study(out / "work", journey["authority"], journey["depth"]) as study:
        solver = demo_solver(
            folder=study.parent, study=study, journey=journey, spec=given["spec"], ceiling_usd=ceiling_usd, prices=given["prices"],
            max_person_turns=args.max_person_turns,
        )
        costs = {name: ModelCost(**each) for name, each in given["price_list"]["content"]["models"].items()}
        logs = eval(
            Task(dataset=[Sample(input="the guided chat", id=journey["name"])], solver=solver, name="live-chat-demo"),
            model=models["guide"], model_roles=models, model_cost_config=costs, cost_limit=ceiling_usd,
            retry_on_error=0, fail_on_error=True, max_retries=TRANSPORT_RETRIES, max_samples=1, display="none",
            log_dir=str(out / "inspect"), parallel_tool_calls=False,
        )
    log = read_eval_log(logs[0].location)
    sample = (log.samples or [None])[0]
    store = sample.store if sample is not None else {}
    transcript = store.get("demo:transcript", [])
    spend = {role: (sample.role_usage[role].total_cost or 0.0) if sample is not None and role in sample.role_usage else 0.0 for role in DEFAULT_MODELS}
    spend["total"] = sum(spend.values())
    if sample is not None and sample.error is not None:
        stopped = {"kind": "error", "detail": sample.error.message}
    else:
        stopped = store.get("demo:stopped")
    findings = store.get("demo:findings")
    summary = {
        "scenario": journey["scenario"],
        "decision_authority": journey["authority"],
        "guidance_depth": journey["depth"],
        "study": str(study),
        "models": given["ids"],
        "ceiling_usd": ceiling_usd,
        "spend_usd": spend,
        "stopped": stopped,
        "transcript_turns": len(transcript),
        "price_list": {key: given["price_list"][key] for key in ("sha256", "url", "read_on")},
        "inspect_log": str(Path(logs[0].location).resolve().relative_to(out)),
        "inspect_status": log.status,
    }
    (out / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "transcript.md").write_text(transcript_markdown(transcript), encoding="utf-8")
    if findings is not None:
        (out / "findings.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (out / "findings.md").write_text(findings_markdown(findings), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    try:
        leaked = live.scan_for_secret(out, given["key"])
    except HypotrailError as error:
        return {"error": {"code": error.code, "message": error.message}, "spend_usd": spend}
    if leaked:
        return {"error": {"code": "KEY_IN_OUTPUT", "message": f"the key is in {leaked}: do not keep or share the output"}, "spend_usd": spend}
    return {**summary, "findings": findings}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def campaign_record(args, given: dict, journeys: list, results: list, ceiling_usd: float, today: datetime.date) -> str:
    """The campaign's summary, kept in the repository: models, ceilings, spend, how each journey stopped, and the judge's findings."""
    spent = sum(result["spend_usd"]["total"] for result in results)
    state = given["git"]
    lines = [
        f"# Live demo campaign: {args.campaign}, {today.isoformat()}",
        "",
        f"- Commit: `{state['commit']}`{', with local changes' if state['local_changes'] else ''}",
        f"- Guide file: `{GUIDE_FILE.relative_to(ROOT).as_posix()}`, sha256 `{sha256(GUIDE_FILE)}`",
        f"- Tools: `{(CLIENT / 'package.json').relative_to(ROOT).as_posix()}`, sha256 `{sha256(CLIENT / 'package.json')}`",
        "- Models: " + ", ".join(f"{role} `{model}`" for role, model in given["ids"].items()),
        f"- Price list: read on {given['price_list']['read_on']}, sha256 `{given['price_list']['sha256']}`",
        f"- Ceilings: USD {given['budget']:g} per journey, USD {ceiling_usd:g} for the campaign",
        f"- Spend: USD {spent:.4f} in all",
        "",
        "| Journey | Scenario | Decision authority | Guidance depth | Stopped | Spend (USD) | Blocking | To fix | Minor |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for journey, result in zip(journeys, results):
        found = (result.get("findings") or {}).get("findings")
        counts = [str(sum(each.get("severity") == severity for each in found)) if isinstance(found, list) else "not judged" for severity in SEVERITIES]
        stopped = (result.get("stopped") or {}).get("kind", result.get("error", {}).get("code", "not walked"))
        lines.append(
            f"| {journey['name']} | {journey['scenario']} | {journey['authority']} | {journey['depth']} | {stopped} | "
            f"{result['spend_usd']['total']:.4f} | {' | '.join(counts)} |"
        )
    lines.append("")
    for journey, result in zip(journeys, results):
        lines += [f"## {journey['name']}", ""]
        stopped = result.get("stopped")
        if stopped is not None:
            lines += [f"Stopped: {stopped['kind']}: {stopped.get('detail', '')}", ""]
        findings = result.get("findings")
        if findings is None:
            lines += ["No findings were recorded.", ""]
        elif "findings" not in findings:
            lines += [findings_markdown(findings).split("\n\n", 1)[1].strip(), ""]
        else:
            lines += [str(findings.get("summary", "")), "", *("#" + line if line.startswith("## ") else line for line in finding_lines(findings))]
    return "\n".join(lines).rstrip() + "\n"


def campaign(args, given: dict, say) -> int:
    """Walk each journey of the campaign in turn, each under the journey's ceiling and what the campaign's ceiling leaves, then write the
    campaign's summary. A journey that failed or whose output holds the key ends the campaign."""
    journeys = campaign_journeys(args)
    ceiling_usd = CAMPAIGN_CEILINGS_USD[args.campaign]
    out = given["out"]
    results, spent, code = [], 0.0, 0
    for journey in journeys:
        left = min(given["budget"], ceiling_usd - spent)
        if code != 0 or left <= 0:
            reason = "an earlier journey failed" if code != 0 else f"the campaign's ceiling of USD {ceiling_usd:g} is spent"
            results.append({"stopped": {"kind": "not_walked", "detail": reason}, "spend_usd": {"total": 0.0}})
            continue
        result = walk_journey(args, given, journey, out if len(journeys) == 1 else out / journey["name"], left)
        results.append(result)
        spent += result["spend_usd"]["total"]
        if "error" in result or result["stopped"] is None or result["stopped"]["kind"] == "error":
            code = 1
    leaks = [result for result in results if "error" in result]
    text = campaign_record(args, given, journeys, results, ceiling_usd, datetime.datetime.now(datetime.UTC).date())
    if given["key"] in text:
        leaks.append({"error": {"code": "KEY_IN_OUTPUT", "message": "the key is in the campaign's summary: it is not written"}})
    else:
        given["record"].parent.mkdir(parents=True, exist_ok=True)
        given["record"].write_text(text, encoding="utf-8")
    if leaks:
        say({"ok": False, "error": leaks[0]["error"]})
        return 1
    shown = [
        {"journey": journey["name"], "stopped": result.get("stopped"), "spend_usd": result["spend_usd"]}
        for journey, result in zip(journeys, results)
    ]
    message = {"ok": code == 0, "record": str(given["record"]), "out": str(out), "spend_usd": spent}
    say({**message, "stopped": shown[0]["stopped"], "spend_usd": results[0]["spend_usd"]} if len(journeys) == 1 else {**message, "journeys": shown})
    return code


def main(argv=None, out=None) -> int:
    def say(message: dict) -> None:
        text = json.dumps(message, ensure_ascii=False)
        if out is None:
            print(text)
        else:
            out.append(text)

    args = parser().parse_args(argv)
    try:
        given = checked(args)
        return campaign(args, given, say)
    except Refused as refused:
        say({"ok": False, "error": {"code": refused.code, "message": refused.message}})
        return refused.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
