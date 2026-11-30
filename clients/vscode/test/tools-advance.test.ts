import { test } from "node:test";
import assert from "node:assert/strict";
import { exit, recorder, withEvaluatorEnvironment } from "./recorder";
import { FIRST, MANIFEST, invoke, invokeAlone, toolOf, workspace } from "./tools-harness";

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

function lastObject(text: string): Record<string, unknown> {
  return JSON.parse(text.split("\n").at(-1)!);
}

test("advance contributes only a Study and its Write sequence, without command inputs", (t) => {
  workspace(t, ["auto-mpg"]);
  const entry = MANIFEST.contributes.languageModelTools.find(({ name }: { name: string }) => name === ADVANCE);
  assert.ok(entry);
  assert.equal(entry.toolReferenceName, "hypotrailAdvance");
  assert.equal(entry.inputSchema.additionalProperties, false);
  assert.deepEqual(Object.keys(entry.inputSchema.properties).sort(), ["read_sequence", "study"]);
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

test("advance confirmation previews both parts of the core's pending Variant work", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const work = {
    commands: [{ command: "run", arguments: ["ml", "--config=synthetic"] }],
    text: "Fit the variant.",
    confirmation_text: "Fit the variant.\nAssess the variant.\nCompare it with the baseline.",
  };
  const calls = recorder(t, response({ ok: true, write_sequence: 8, pause: null, steps: { current: { work } } }));
  const prepared = await toolOf(ADVANCE).prepareInvocation!({ input: { study: studies[0], read_sequence: 8 } }, {});
  const message = (prepared as { confirmationMessages: { message: string } }).confirmationMessages.message;
  assert.equal(message, work.confirmation_text);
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

test("advance shows the completed Variants panel line before Model choice progress", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const panel = [{ text: "The path, Variants → the variants" }];
  const output = {
    ok: true,
    ran: [
      { command: "run", line: "Fit the variant." },
      { command: "assess", line: "Assess the variant." },
      { command: "compare", line: "Compare the variant." },
    ],
    panel_line: panel,
    panel_line_after: 2,
    write_sequence: 14,
  };
  const calls = recorder(t, response(output));
  const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8 });
  assert.deepEqual(text.split("\n").slice(0, -1), [
    "Fit the variant.", "Assess the variant.", panel[0].text, "Compare the variant.",
  ]);
  assert.deepEqual(lastObject(text), output);
  assert.equal(calls.length, 1);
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
