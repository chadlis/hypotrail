import { test } from "node:test";
import assert from "node:assert/strict";
import { exit, recorder, withEvaluatorEnvironment } from "./recorder";
import { FIRST, MANIFEST, invoke, invokeAlone, toolOf, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";

const ADVANCE = "hypotrail_advance";
const PROGRESS = "Next: Fit the baseline, run without asking you.";
const DETAIL = "Configuration mean_baseline · request synthetic-request · Observation set synthetic-observations";
const PANEL = [{ text: "the path, Models" }];
const PREVIEW = {
  ok: true,
  write_sequence: 8,
  pause: {
    kind: "action",
    then: {
      text: [{ text: "Fit the " }, { text: "baseline.\n" }, { text: "Assess the predictions." }],
      commands: [{ command: "run", arguments: ["ml", "--config=mean_baseline"] }, { command: "assess", arguments: [] }],
    },
  },
};

function response(object: Record<string, unknown>, code = 0) {
  return exit(code, JSON.stringify(object));
}

const CONTINUE_AUTOMATICALLY = "Continue automatically";
const AUTOMATIC_MODAL = "Let the automatic decision authority take every remaining Decision?";

function lastObject(text: string): Record<string, unknown> {
  return JSON.parse(text.split("\n").at(-1)!);
}

test("advance contributes only a Study and its Write sequence, without command inputs", (t) => {
  workspace(t, ["auto-mpg"]);
  const entry = MANIFEST.contributes.languageModelTools.find(({ name }: { name: string }) => name === ADVANCE);
  assert.ok(entry);
  assert.equal(entry.toolReferenceName, "hypotrailAdvance");
  assert.equal(entry.inputSchema.additionalProperties, false);
  assert.deepEqual(Object.keys(entry.inputSchema.properties).sort(), ["automatic", "read_sequence", "study"]);
  assert.equal(entry.inputSchema.properties.automatic.type, "boolean");
  assert.deepEqual([...entry.inputSchema.required].sort(), ["read_sequence", "study"]);
  assert.ok(toolOf(ADVANCE).prepareInvocation);
});

test("advance confirmation lists only the core's exact planned wording before any writer starts", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, response(PREVIEW));
  const prepared = await toolOf(ADVANCE).prepareInvocation!({ input: { study: studies[0], read_sequence: 8 } }, {});
  const message = (prepared as { confirmationMessages: { message: string } }).confirmationMessages.message;
  assert.ok(message.includes("Fit the baseline.\nAssess the predictions."));
  assert.doesNotMatch(message, /--config|mean_baseline|--read-sequence/);
  assert.deepEqual(calls.map(({ args }) => args.slice(FIRST.length)), [
    ["journey", `--study=${studies[0]}`, "--part=pause", "--step=current", "--json"],
  ]);
});

test("advance confirmation also serves the current step's work when there is no pause", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const work = { ...PREVIEW.pause.then, text: "Fit the baseline.\nAssess the predictions." };
  const calls = recorder(t, response({ ok: true, write_sequence: 8, pause: null, steps: { current: { work } } }));
  const prepared = await toolOf(ADVANCE).prepareInvocation!({ input: { study: studies[0], read_sequence: 8 } }, {});
  const message = (prepared as { confirmationMessages: { message: string } }).confirmationMessages.message;
  assert.ok(message.includes(work.text));
  assert.equal(calls.length, 1);
});

test("advance starts one guarded CLI writer and relays progress, pause, panel and details unchanged", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  withEvaluatorEnvironment(t);
  const output = {
    ok: true,
    ran: [{ command: "run", line: PROGRESS }],
    not_run: [],
    pause: { kind: "decision", id: "synthetic-next", question: "Review these models?" },
    panel_line: PANEL,
    details_line: DETAIL,
    write_sequence: 10,
  };
  const calls = recorder(t, response(output));
  const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8 });
  assert.deepEqual(text.split("\n").slice(0, -1), [PROGRESS]);
  assert.deepEqual(lastObject(text), output);
  const [advance] = calls;
  assert.equal(calls.length, 1);
  assert.deepEqual(advance.args.slice(FIRST.length).map((argument) => (
    /^--request-id=[a-f0-9-]{36}$/.test(argument) ? "--request-id=generated" : argument
  )), ["journey", "advance", `--study=${studies[0]}`, "--read-sequence=8", "--request-id=generated", "--json"]);
  assert.equal((advance.options.env as NodeJS.ProcessEnv).HYPOTRAIL_RUN_TOOL, "1");
  assert.equal((advance.options.env as NodeJS.ProcessEnv).GITHUB_ACTIONS, undefined);
  assert.equal((advance.options.env as NodeJS.ProcessEnv).GITHUB_WORKFLOW_REF, undefined);
});

test("advance returns the completed prefix and unstarted suffix after a CLI refusal without retry", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const error = { code: "SCORER_NOT_FOUND", message: "Unknown synthetic Scorer.", stage: "config", details: {} };
  const output = {
    ok: false,
    ran: [{ command: "run", line: PROGRESS }],
    refused: { command: "assess", started: true },
    not_run: [{ command: "compare", arguments: [] }],
    pause: { kind: "action", id: "synthetic-work" },
    panel_line: PANEL,
    details_line: DETAIL,
    write_sequence: 10,
    error,
  };
  const calls = recorder(t, response(output, 2));
  const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8 });
  assert.equal(text.split("\n")[0], PROGRESS);
  assert.deepEqual(lastObject(text), output);
  assert.equal(calls.length, 1);
});

test("advance refuses a stale preview and starts no writer", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, response({ ...PREVIEW, write_sequence: 10 }));
  const result = await invoke(ADVANCE, { study: studies[0], read_sequence: 8 });
  assert.match(result, /STUDY_CHANGED.*Read the Study again/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].args[FIRST.length + 1], `--study=${studies[0]}`);
});

test("advance refuses a waiting choice without asking for a confirmation or starting a writer", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, response({ ...PREVIEW, pause: { ...PREVIEW.pause, kind: "choice" } }));
  assert.match(await invoke(ADVANCE, { study: studies[0], read_sequence: 8 }), /NOTHING_TO_ADVANCE/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].args[FIRST.length], "journey");
});

test("advance refuses model-supplied commands and invalid inputs without any process", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, response(PREVIEW));
  for (const read_sequence of [undefined, -1, 1.5, Number.MAX_SAFE_INTEGER + 1, "8"]) {
    assert.match(await invokeAlone(ADVANCE, { study: studies[0], read_sequence }), /ARGUMENTS_NOT_VALID/);
  }
  assert.match(await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8, command: "run" }), /ARGUMENTS_NOT_VALID/);
  assert.match(await invoke(ADVANCE, { study: studies[0], read_sequence: 8, arguments: ["--config=other"] }), /ARGUMENTS_NOT_VALID/);
  assert.match(await invokeAlone(ADVANCE, { study: "elsewhere", read_sequence: 8 }), /STUDY_NOT_FOUND/);
  assert.deepEqual(calls, []);
});

test("advance relays a protected refusal from the core preview and starts no writer", async (t) => {
  const { studies } = workspace(t, ["ranking"]);
  const error = { code: "RANKING_HELD_OUT_REFUSED", message: "A protected Study cannot serve this read." };
  const calls = recorder(t, response({ ok: false, error }, 2));
  assert.deepEqual(lastObject(await invoke(ADVANCE, { study: studies[0], read_sequence: 8 })), { ok: false, error });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].args[FIRST.length + 1], `--study=${studies[0]}`);
});

test("advance does not retry an unusable writer response and tells the caller to read again", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const calls = recorder(t, exit(0, "not JSON"));
  assert.match(await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8 }), /no_json.*Read the Study again/);
  assert.equal(calls.length, 1);
});

test("advance with automatic starts the CLI's automatic advance, at a waiting Decision too, and relays each Decision, the stop and the count to review", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  withEvaluatorEnvironment(t);
  const decision = "the model choice: You choose the linear model. · Reason: The engine's default.";
  const output = {
    ok: true,
    decisions: [{ step: "model_choice", decision_id: "synthetic-decision", line: decision }],
    ran: [PROGRESS],
    stopped: { reason: "end", step: null, line: "I stopped where the automatic mode ends, as planned." },
    to_review: { count: 1, line: "Decisions to review (1): the model choice." },
    write_sequence: 12,
    pause: { kind: "complete" },
  };
  const waiting = { ok: true, write_sequence: 8, pause: { kind: "decision", id: "model_choice", then: null } };
  stub.state.warningChoice = CONTINUE_AUTOMATICALLY;
  const calls = recorder(t, response(waiting), response(waiting), response(output));
  const prepared = await toolOf(ADVANCE).prepareInvocation!({ input: { study: studies[0], read_sequence: 8, automatic: true } }, {});
  const confirmation = (prepared as { confirmationMessages: { title: string; message: string } }).confirmationMessages;
  assert.match(confirmation.message, /engine's default/);
  assert.match(confirmation.message, /final test/);
  assert.match(confirmation.message, /opened once, which cannot be undone/);
  assert.match(confirmation.message, /not the opening/);
  const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8, automatic: true });
  assert.deepEqual(text.split("\n").slice(0, -1), [decision, PROGRESS, output.stopped.line, output.to_review.line]);
  assert.deepEqual(lastObject(text), output);
  const automatic = calls.at(-1)!;
  assert.deepEqual(automatic.args.slice(FIRST.length), ["journey", "automatic", `--study=${studies[0]}`, "--read-sequence=8", "--json"]);
  assert.equal((automatic.options.env as NodeJS.ProcessEnv).HYPOTRAIL_RUN_TOOL, "1");
  assert.match(await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8, automatic: "yes" }), /ARGUMENTS_NOT_VALID/);
});

// Under the automatic decision authority the advance can open the final test, once and for good: while the Study's read says it is
// sealed, the extension's own modal asks first, which VS Code's "Always Allow" for the tool does not skip.
const OUTPUT = {
  ok: true, decisions: [], ran: [], stopped: { reason: "end", step: null, line: "I stopped where the automatic mode ends, as planned." },
  to_review: { count: 0, line: "Decisions to review (0): none." }, write_sequence: 8, pause: { kind: "complete" },
};

function readWithFinalTest(state: string) {
  return response({ ok: true, write_sequence: 8, pause: { kind: "decision", id: "model_choice", then: null }, pills: { final_test: { state } } });
}

for (const [how, call] of [["through prepareInvocation", invoke], ["by invoke alone", invokeAlone]] as const) {
  test(`advance with automatic called ${how} asks the extension's modal while the final test is sealed and runs nothing unless confirmed`, async (t) => {
    const { studies } = workspace(t, ["auto-mpg"]);
    withEvaluatorEnvironment(t);
    for (const choice of [undefined, "Cancel"]) {
      stub.state.warningChoice = choice;
      const before = stub.callsOf("showWarningMessage").length;
      const calls = recorder(t, readWithFinalTest("sealed"));
      const text = await call(ADVANCE, { study: studies[0], read_sequence: 8, automatic: true });
      assert.deepEqual(lastObject(text), {
        ok: false, error: { code: "AUTOMATIC_NOT_CONFIRMED", message: "The automatic advance was not confirmed; nothing was run." },
      });
      assert.ok(calls.every(({ args }) => !args.includes("automatic")), JSON.stringify(calls.map(({ args }) => args)));
      const asked = stub.callsOf("showWarningMessage").slice(before).map(({ args }) => args);
      assert.equal(asked.length, 1);
      assert.equal(asked[0][0], AUTOMATIC_MODAL);
      assert.equal((asked[0][1] as { modal: boolean }).modal, true);
      assert.match((asked[0][1] as { detail: string }).detail, /may open the final test once/);
      assert.match((asked[0][1] as { detail: string }).detail, /cannot be undone/);
      assert.equal(asked[0][2], CONTINUE_AUTOMATICALLY);
    }
  });
}

test("advance with automatic starts the CLI's automatic advance once the person confirms in the modal", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  withEvaluatorEnvironment(t);
  stub.state.warningChoice = CONTINUE_AUTOMATICALLY;
  const calls = recorder(t, readWithFinalTest("sealed"), response(OUTPUT));
  const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8, automatic: true });
  assert.deepEqual(lastObject(text), OUTPUT);
  assert.deepEqual(calls.at(-1)!.args.slice(FIRST.length), ["journey", "automatic", `--study=${studies[0]}`, "--read-sequence=8", "--json"]);
});

test("advance with automatic asks no modal once the Study's read says the final test is opened", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  withEvaluatorEnvironment(t);
  for (const state of ["opened", "changed"]) {
    stub.state.warningChoice = undefined;
    const before = stub.callsOf("showWarningMessage").length;
    const calls = recorder(t, readWithFinalTest(state), response(OUTPUT));
    const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8, automatic: true });
    assert.deepEqual(lastObject(text), OUTPUT);
    assert.equal(stub.callsOf("showWarningMessage").length, before);
    assert.deepEqual(calls.at(-1)!.args.slice(FIRST.length), ["journey", "automatic", `--study=${studies[0]}`, "--read-sequence=8", "--json"]);
  }
});
