// #589 (owner decision of 2026-12-05, point 3): while the chat's planned work runs, the chat side and the open panel show the
// step and "command n of N". The CLI tells each command on stderr before it starts (cli.py `_advance_progress`); stderr
// still decides nothing.
import { test } from "node:test";
import assert from "node:assert/strict";
import childProcess = require("node:child_process");
import { EventEmitter } from "node:events";
import { progressLine } from "../src/journey-advance-tool";
import { withEvaluatorEnvironment } from "./recorder";
import { invokeAlone, toolOf, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";

const ADVANCE = "hypotrail_advance";
const line = (fields: Record<string, unknown>) => `hypotrail-progress ${JSON.stringify(fields)}\n`;

test("the progress line names the step, the command's rank and the command", () => {
  assert.equal(progressLine({ index: 3, total: 14, step: "train_eda", stepN: 9, stepsTotal: 14, stepName: "Exploration",
    command: "explore --analysis=mean_by --column=cylinders" }),
  "Step 9/14 · Exploration · command 3 of 14: explore --analysis=mean_by --column=cylinders");
  assert.equal(progressLine({ index: 1, total: 2, step: null, stepN: null, stepsTotal: null, stepName: null, command: "run ml" }),
    "command 1 of 2: run ml");
});

test("the advance's confirmation names the step and its count of planned commands while they run", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  const read = { ok: true, write_sequence: 8, pause: null, steps: { total: 14, current: { n: 10, step: "models",
    work: { text: "Fit.\nAssess.", commands: [{ command: "run", arguments: ["ml"] }, { command: "assess", arguments: [] }] } },
  list: [{ step: "models", n: 10, name: "Models" }] } };
  t.mock.method(childProcess, "execFile", (_program: string, _args: string[], _options: unknown, callback: (e: unknown, out: string) => void) => {
    setImmediate(() => callback(null, JSON.stringify(read)));
    return {};
  });
  const prepared = await toolOf(ADVANCE).prepareInvocation!({ input: { study: studies[0], read_sequence: 8 } }, {}) as { invocationMessage: string };
  assert.equal(prepared.invocationMessage, "Step 10/14 · Models: running 2 planned commands…");
});

test("each progress line on stderr is shown beside the chat, a line that does not read is dropped, and the outcome is stdout's", async (t) => {
  const { studies } = workspace(t, ["auto-mpg"]);
  withEvaluatorEnvironment(t);
  const output = { ok: true, ran: [{ command: "run", line: "Fit." }, { command: "assess", line: "Assess." }], not_run: [], pause: null,
    panel_line: null, details_line: null, write_sequence: 12 };
  t.mock.method(childProcess, "execFile", (_program: string, _args: string[], _options: unknown, callback: (e: unknown, out: string) => void) => {
    const stderr = Object.assign(new EventEmitter(), { setEncoding: () => stderr });
    setImmediate(() => {
      const first = line({ index: 1, total: 2, step: "models", step_n: 10, steps_total: 14, step_name: "Models", command: "run ml --config=linear" });
      // A line cut in two chunks still reads once whole; other stderr text is ignored.
      stderr.emit("data", first.slice(0, 20));
      stderr.emit("data", `${first.slice(20)}a warning\nhypotrail-progress {not json}\n`);
      stderr.emit("data", line({ index: 2, total: 2, step: "models", step_n: 10, steps_total: 14, step_name: "Models", command: "assess" }));
      callback(null, JSON.stringify(output));
    });
    return { stderr };
  });
  const text = await invokeAlone(ADVANCE, { study: studies[0], read_sequence: 8 });
  assert.deepEqual(JSON.parse(text.split("\n").at(-1)!), output);
  const reports = stub.calls.filter(({ name }) => name === "progress.report").map(({ args }) => (args[0] as { message: string }).message);
  assert.deepEqual(reports, ["Step 10/14 · Models · command 1 of 2: run ml --config=linear", "Step 10/14 · Models · command 2 of 2: assess"]);
});
