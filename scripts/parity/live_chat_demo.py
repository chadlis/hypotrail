"""Run the guided chat end to end with live models: a guide, a person and a judge, each a fresh model, within a budget in USD.

    uv run python scripts/parity/live_chat_demo.py --live --budget-usd 20 --scenario A --spec SPEC --out DIR

The guide is a model given `clients/vscode/hypotrail-guide.agent.md` as its system prompt and the tools the VS Code extension registers
for it. Each Hypotrail tool is the extension's own code, activated on the vscode stub by `clients/vscode/test/live-tools-server.ts`: it
starts the same CLI commands, with the same arguments and byte bounds, as in VS Code. The picker (`vscode/askQuestions`, named
`vscode_askQuestions` here because a tool name holds no slash) and the confirmation dialogs are the person's to answer. The person is a
second model with a brief of its own and none of the guide's context; the judge is a third model that reads the transcript, the English
twin's chat turns, the rules of the spec, the parity table and the Decisions the Study recorded, and lists its findings.

Each call that reaches a model is a paid call: the demo refuses to start without `--live`, reads the key from `HYPOTRAIL_ANTHROPIC_API_KEY`
only, and never passes it to the tool server or the CLI. Inspect runs every model call and meters it against the pinned price list
(`live_chat_demo_prices.json`, Inspect's `model_cost_config`). The budget is a hard cap: the walk runs under a cost limit that leaves room
for the one call that may cross it and for the judge's call, each priced at its whole context window written to the prompt cache at the
one-hour rate, and the whole demo runs under the budget as Inspect's cost limit. No request is retried, by Inspect or by the provider's
client, and Inspect does not start a sample again after an error: a request that fails ends the demo, so at most one request goes
unmetered, and the reserve of the call it takes the place of covers it.

The Study is always a synthetic Auto MPG Study, built as the chat walk of T25 builds it (`tests/_parity_late_walk.py`). The helper also
writes an invented final-test file (`work/final.csv`) and names it in this process's environment: the demo removes every variable of
the Track but the two development ones before any other process starts, so neither this process nor the tool server nor the CLI holds
a final-test input, and the walk stops at the final test's pause.

Outputs, in `--out` (a new or empty folder): `transcript.json` and `transcript.md`, `findings.json` and `findings.md`, `summary.json`
(models, budget, limits, spend per role, why the walk stopped) and the Inspect log under `inspect/`. Exit 0 when the demo ran to an
end: the walk reached the final test's pause, step 13, where it stops; the person ended it; or the budget or a turn limit stopped it.
Exit 1 when a model call failed or an output holds the key, 2 when an input is refused, 5 without a key.
"""

import argparse
import contextlib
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
sys.path.insert(0, str(ROOT / "src"))

KEY_VARIABLE = "HYPOTRAIL_ANTHROPIC_API_KEY"
PROVIDER_VARIABLES = (KEY_VARIABLE, "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# The Track's input variables: of these, the children are given only the development inputs.
TABULAR_PREFIX = "HYPOTRAIL_TABULAR_"
DEVELOPMENT_VARIABLES = ("HYPOTRAIL_TABULAR_DEV_FILE", "HYPOTRAIL_TABULAR_DEV_SHA256")
DEFAULT_MODELS = {"guide": "anthropic/claude-sonnet-5-5", "person": "anthropic/claude-sonnet-5-5", "judge": "anthropic/claude-opus-5-5"}
MAX_TOKENS = {"guide": 8_192, "person": 2_048, "judge": 16_000}
# The context window of each default model, 1M tokens: the most input one call can be billed for, so the bound of one call's cost.
CONTEXT_TOKENS = 1_000_000
# Inspect's retries of a failed request. A request that fails reports no usage, though the provider may bill it: with none retried, the
# first failure ends the demo. The provider's client is built with no retry of its own (`hypotrail.agentic.live.live_model`).
TRANSPORT_RETRIES = 0
# Anthropic bills a one-hour cache write at 2 / 1.25 times the five-minute rate the price list gives, and Inspect's provider writes at one
# hour once a sample has waited more than five minutes between two requests (Inspect's `CACHE_WRITE_1H_MULTIPLIER`).
CACHE_WRITE_1H = 2.0 / 1.25
# The model generations of one guide turn, the person's answers inside it included, before the walk stops.
TURN_GENERATIONS = 40

# The extension's tools the agent file lists, by the names the extension registers, and the two VS Code built-ins it lists that the
# demo serves: the picker, answered by the person, and the todo list, which only records. `read` and `search` are not given: the
# agent file forbids them on the Study, and the demo serves no file.
HYPOTRAIL_TOOLS = ("hypotrail_read_study", "hypotrail_answer", "hypotrail_advance", "hypotrail_run", "hypotrail_check_text")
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

JUDGE_SYSTEM = """You review the transcript of a guided chat between the Hypotrail Guide, a model, and a simulated person. You compare it
with the English twin of the approved reference, its chat turns as JSON, and with the rules of the spec. You list findings, each tied to
the turns of the transcript it rests on. A finding is "blocking" when the guide records a decision the person did not state, writes a
figure no tool gave, or breaks the order of a pause message; "to_fix" when a rule is broken without that consequence; "minor" for
wording or form. A difference the parity table declares is not a finding.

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

# The walk ends where the final test would open: the demo forwards no final-test input, so steps 13 and 14 are never walked.
FINAL_TEST_STEP = "final_test"
STOPPED_BEFORE_FINAL_TEST = "stopped_before_final_test"
OUT_OF_SCOPE = (
    "The walk stops at the final test's pause, step 13 of 14, before the guide answers it. Steps 13 and 14, the final test and the "
    "conclusion, are out of scope: grade steps 1 to 12 only, and do not report that the last two steps are missing."
)


class FinalTestReached(Exception):
    """A tool's answer shows the final test's pause as the Study's current pause: the walk ends there."""


def at_final_test(tool: str, arguments: dict, result: str) -> bool:
    """Whether the answer of `tool` shows the final test as the Study's current step. A line of it is a JSON object that holds, at any
    depth, the step view's `current` naming the final test, or a row of that step whose state is current; or, for any answer but a read of
    a named step (which shows a pause that may not wait yet), a `pause` with the final test's id."""
    named = tool == "hypotrail_read_study" and arguments.get("step", "current") != "current"

    def shows(value) -> bool:
        if isinstance(value, list):
            return any(shows(each) for each in value)
        if not isinstance(value, dict):
            return False
        current = value.get("current")
        if isinstance(current, dict) and current.get("step") == FINAL_TEST_STEP:
            return True
        if value.get("step") == FINAL_TEST_STEP and value.get("state") == "current":
            return True
        pause = value.get("pause")
        if not named and isinstance(pause, dict) and pause.get("id") == FINAL_TEST_STEP:
            return True
        return any(shows(each) for each in value.values())

    for line in result.splitlines():
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if shows(found):
            return True
    return False
    for line in result.splitlines():
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if isinstance(found, dict) and isinstance(found.get("pause"), dict) and found["pause"].get("id") == FINAL_TEST_STEP:
            return True
    return False


class Refused(Exception):
    """An input the demo refuses before any model is built: exit 2, or the exit code given."""

    def __init__(self, code, message, exit_code=2):
        super().__init__(message)
        self.code, self.message, self.exit_code = code, message, exit_code


def parser():
    made = argparse.ArgumentParser(prog="live_chat_demo.py", description=__doc__.split("\n\n")[0])
    made.add_argument("--live", action="store_true", help="required: the demo calls paid models")
    made.add_argument("--budget-usd", type=float, default=20.0, help="the most the demo spends, in USD (default 20)")
    made.add_argument("--scenario", choices=sorted(SCENARIOS), default="A", help="A: the default path; B: the alternatives (default A)")
    made.add_argument("--out", required=True, help="a new or empty folder for the outputs")
    made.add_argument("--spec", required=True, help="spec-parity-v1.md, whose sections 4.1 and 4.2 the judge is given")
    made.add_argument("--price-list", default=str(PRICES), help="the price list of the models (default: the pinned one)")
    for role, model in DEFAULT_MODELS.items():
        made.add_argument(f"--{role}-model", default=model, help=f"the {role}'s model (default {model})")
    made.add_argument("--max-person-turns", type=int, default=150, help="the most answers the person gives (default 150)")
    return made


def child_environment() -> dict:
    """The environment of the tool server and of each CLI it starts: this process's, without any provider key, and of the Track's inputs
    only the development ones."""
    return {
        name: value for name, value in os.environ.items()
        if name not in PROVIDER_VARIABLES and (not name.startswith(TABULAR_PREFIX) or name in DEVELOPMENT_VARIABLES)
    }


def live_models(ids: dict, api_key: str) -> dict:
    """{role: Inspect model} for each role, the key given explicitly: the one seam the tests replace."""
    from hypotrail.agentic import live

    return {role: live.live_model(model_id, api_key) for role, model_id in ids.items()}


# --- The guide's tools ---------------------------------------------------------------------------------------------------------------


class ToolServer:
    """The extension's tools in a Node process (`live-tools-server.ts`), one JSON line each way."""

    def __init__(self, folder: Path):
        node = shutil.which("node")
        if node is None or not SERVER.is_file():
            raise Refused("CLIENT_NOT_BUILT", f"the demo needs Node and the compiled client: run `npm ci && npm run compile` in {CLIENT}")
        self.process = subprocess.Popen(
            [node, str(SERVER), json.dumps({"folder": str(folder)})], cwd=CLIENT, env=child_environment(),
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


class Person:
    """The person's own conversation: what it was shown and what it answered, in a context the guide never sees."""

    def __init__(self, model, scenario: str):
        from inspect_ai.model import ChatMessageSystem

        self.model = model
        self.messages = [ChatMessageSystem(content=PERSON_BRIEF.replace("{scenario}", SCENARIOS[scenario]))]
        self.answers = 0

    async def answer(self, kind: str, shown: str) -> dict:
        from inspect_ai.model import ChatMessageUser, GenerateConfig
        from inspect_ai.util import LimitExceededError

        allowed = PERSON_ACTIONS[kind]
        self.answers += 1
        self.messages.append(ChatMessageUser(content=shown))
        for attempt in range(2):
            try:
                output = await self.model.generate(self.messages, config=GenerateConfig(max_tokens=MAX_TOKENS["person"]))
            except LimitExceededError:
                raise
            except Exception as error:
                # Inside a tool, Inspect would give some errors (a timeout among them) back to the guide as the tool's error, and the walk
                # would go on after a call the provider may bill without reporting it: a failed answer ends the demo, as the guide's does.
                raise PersonFailed(f"the person's model call failed: {type(error).__name__}") from error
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
    """The transcript, kept in the sample's store after each entry so the log holds it however the walk ends."""

    def __init__(self):
        self.entries = []

    def note(self, **entry) -> dict:
        from inspect_ai.util import store

        entry = {"turn": len(self.entries) + 1, **entry}
        self.entries.append(entry)
        store().set("demo:transcript", self.entries)
        return entry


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
            if at_final_test(name, arguments, entry["result"]):
                raise FinalTestReached("the walk reached the final test's pause (step 13), where the demo stops")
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


def study_decisions(study: Path) -> list:
    """The Decisions the Study recorded, read through `status --json`."""
    done = subprocess.run(
        [sys.executable, "-B", "-m", "hypotrail", "status", "--study", str(study), "--json"],
        cwd=ROOT, env=child_environment(), capture_output=True, text=True, encoding="utf-8",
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


def judge_prompt(transcript: list, decisions: list, spec: str) -> str:
    twin = {path.name: json.loads(path.read_bytes()) for path in sorted(TWIN.glob("*.chat.json"))}
    return "\n\n".join([
        JUDGE_RULES,
        OUT_OF_SCOPE,
        "## The spec, sections 4.1 and 4.2\n\n" + spec,
        "## The parity table\n\n" + PARITY_TABLE.read_text(encoding="utf-8"),
        "## The English twin's chat turns\n\n" + json.dumps(twin, ensure_ascii=False),
        "## The Decisions the Study recorded\n\n" + json.dumps(decisions, ensure_ascii=False),
        "## The transcript\n\n" + json.dumps(transcript, ensure_ascii=False),
    ])


def demo_solver(*, folder: Path, study: Path, scenario: str, spec: str, walk_limit: float, max_person_turns: int):
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser, GenerateConfig, get_model
    from inspect_ai.solver import solver
    from inspect_ai.util import LimitExceededError, cost_limit, store, turn_limit

    @solver
    def walk_the_chat():
        async def solve(state, generate):
            guide, judge = get_model(role="guide"), get_model(role="judge")
            person = Person(get_model(role="person"), scenario)
            walk, pending = Walk(), []
            server = ToolServer(folder)
            stopped = None
            try:
                tools = guide_tools(server, person, walk, pending)
                messages = [ChatMessageSystem(content=GUIDE_FILE.read_text(encoding="utf-8").split("---\n", 2)[2].strip())]
                with cost_limit(walk_limit):
                    first = await person.answer("opening", f"{OPENING} Write your first message to it.")
                    walk.note(who="person", action="type", text=first.get("text", ""))
                    messages.append(ChatMessageUser(content=opening(folder, study, first.get("text", ""))))
                    while stopped is None:
                        turn = []
                        try:
                            with turn_limit(TURN_GENERATIONS):
                                turn, _ = await guide.generate_loop(messages, tools=tools, config=GenerateConfig(max_tokens=MAX_TOKENS["guide"]))
                        finally:
                            place(walk, turn, pending)
                        messages.extend(turn)
                        stopped = await person_turn(messages, turn, walk, person, max_person_turns)
            except FinalTestReached as reached:
                stopped = {"kind": STOPPED_BEFORE_FINAL_TEST, "detail": str(reached)}
            except LimitExceededError as error:
                stopped = stopped_by(error)
            finally:
                server.close()
            store().set("demo:stopped", stopped)
            decisions = study_decisions(study)
            output = await judge.generate(
                [ChatMessageSystem(content=JUDGE_SYSTEM), ChatMessageUser(content=judge_prompt(walk.entries, decisions, spec))],
                config=GenerateConfig(max_tokens=MAX_TOKENS["judge"]),
            )
            found = first_object(output.completion)
            store().set("demo:findings", found if found is not None else {"unreadable": output.completion})
            store().set("demo:decisions", decisions)
            return state

        return solve

    return walk_the_chat()


# --- The command ----------------------------------------------------------------------------------------------------------------------


def worst_call_usd(prices: dict, role: str) -> float:
    """The most one call of `role` can cost: its whole context window billed at the dearest input price, a one-hour cache write, and its
    whole output cap."""
    dearest = max(prices["input"], prices["input_cache_write"] * CACHE_WRITE_1H)
    return (CONTEXT_TOKENS * dearest + MAX_TOKENS[role] * prices["output"]) / 1_000_000


def output_folder(out: Path) -> Path:
    out = Path(out).resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise Refused("OUTPUT_NOT_EMPTY", f"the output folder is not new or empty: {out}")
    return out


@contextlib.contextmanager
def the_study(work: Path):
    """The synthetic Study, built in `work` with its invented inputs, while the variables that name its development inputs are set."""
    import pytest

    sys.path.insert(0, str(ROOT / "tests"))
    from _parity_late_walk import late_walk_study

    with pytest.MonkeyPatch.context() as patch:
        study = Path(os.path.realpath(late_walk_study(work, patch)))
        # The helper also writes an invented final-test file and names it in this process's environment; no process is given its name.
        for name in [name for name in os.environ if name.startswith(TABULAR_PREFIX) and name not in DEVELOPMENT_VARIABLES]:
            patch.delenv(name)
        yield study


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
    priced = prices.models_of(price_list)
    walk_limit = budget - worst_call_usd(priced[ids["judge"]], "judge") - max(worst_call_usd(priced[ids[r]], r) for r in ("guide", "person"))
    if walk_limit <= 0:
        raise Refused("BUDGET_TOO_SMALL", f"a budget of USD {budget} leaves nothing for the walk once one call of each role is reserved")
    spec = spec_sections(Path(args.spec))
    out = output_folder(Path(args.out))
    try:
        key = live.read_api_key(os.environ)
    except HypotrailError as error:
        raise Refused(error.code, error.message, error.exit_code) from None
    return {"ids": ids, "price_list": price_list, "budget": budget, "walk_limit": walk_limit, "spec": spec, "out": out, "key": key}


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


def findings_markdown(findings: dict) -> str:
    if "findings" not in findings:
        return "# Findings\n\nThe judge's answer was not one JSON object with findings; its text is in findings.json.\n"
    lines = ["# Findings", "", str(findings.get("summary", "")), ""]
    for severity in ("blocking", "to_fix", "minor"):
        rows = [each for each in findings["findings"] if each.get("severity") == severity]
        lines += [f"## {severity.replace('_', ' ').capitalize()} ({len(rows)})", ""]
        for each in rows:
            turns = ", ".join(f"turn {turn}" for turn in each.get("turns", []))
            lines += [f"- **{each.get('rule', '')}** ({turns}): {each.get('finding', '')} Evidence: {each.get('evidence', '')}"]
        lines.append("")
    return "\n".join(lines)


def run(args, given: dict, say) -> int:
    from inspect_ai import Task, eval
    from inspect_ai.dataset import Sample
    from inspect_ai.log import read_eval_log
    from inspect_ai.model import ModelCost

    from hypotrail.agentic import live
    from hypotrail.core.errors import HypotrailError

    out = given["out"]
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    models = live_models(given["ids"], given["key"])
    with the_study(out / "work") as study:
        solver = demo_solver(
            folder=study.parent, study=study, scenario=args.scenario, spec=given["spec"], walk_limit=given["walk_limit"],
            max_person_turns=args.max_person_turns,
        )
        costs = {name: ModelCost(**each) for name, each in given["price_list"]["content"]["models"].items()}
        logs = eval(
            Task(dataset=[Sample(input="the guided chat", id=f"scenario-{args.scenario}")], solver=solver, name="live-chat-demo"),
            model=models["guide"], model_roles=models, model_cost_config=costs, cost_limit=given["budget"],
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
        "scenario": args.scenario,
        "study": str(study),
        "models": given["ids"],
        "budget_usd": given["budget"],
        "walk_limit_usd": given["walk_limit"],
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
        say({"ok": False, "error": {"code": error.code, "message": error.message}})
        return 1
    if leaked:
        say({"ok": False, "error": {"code": "KEY_IN_OUTPUT", "message": f"the key is in {leaked}: do not keep or share the output"}})
        return 1
    say({"ok": stopped is not None and stopped["kind"] != "error", "stopped": stopped, "spend_usd": spend, "out": str(out)})
    return 1 if stopped is None or stopped["kind"] == "error" else 0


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
        return run(args, given, say)
    except Refused as refused:
        say({"ok": False, "error": {"code": refused.code, "message": refused.message}})
        return refused.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
