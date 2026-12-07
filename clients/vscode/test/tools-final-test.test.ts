import { test } from "node:test";
import assert from "node:assert/strict";
import childProcess = require("node:child_process");
import { DELIVER } from "../src/deliverable-tool";
import { recorder } from "./recorder";
import { CALLERS, FIRST, invoke, keptAnswer, workspace, WRITE_INPUT, WRITE_TOOL } from "./tools-harness";
import * as stub from "./vscode-stub";

// The final test opens in the extension's own modal (Parity v1 T18, OD-2), which "Always Allow" does not skip.
const OPENING = {
  ...WRITE_INPUT,
  question: "Do you open the holdout (final test) now, once?",
  option: "Open the final test once",
  question_id: "journey:final_test",
  option_id: "continue",
  words: ["Yes, I open the final test now, because my choices are fixed."],
};

for (const [how, call] of CALLERS) {
  test(`the write tool called ${how} for the final test starts nothing unless the user opens it in the modal`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    for (const choice of [undefined, "Cancel"]) {
      stub.state.warningChoice = choice;
      const calls = recorder(t, keptAnswer("decide-success"));
      const text = await call(WRITE_TOOL, { ...OPENING, study: studies[0] });
      assert.equal(calls.length, 0);
      assert.match(text, /^Nothing was sent to the CLI: the user did not open the final test/);
    }
    const modals = stub.callsOf("showWarningMessage");
    assert.equal(modals.length, 2);
    const [message, options, button] = modals[0].args as [string, { modal: boolean; detail: string }, string];
    assert.equal(message, "Open the final test once, for the Configuration this Decision cites?");
    assert.equal(options.modal, true);
    assert.match(options.detail, /817d7c96-0d5e-4a2b-9c55-1f0e3a6b7d21/);
    assert.equal(button, "Open the final test");
  });

  test(`the write tool called ${how} for the final test starts decide once after the user opens it in the modal`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    stub.state.warningChoice = "Open the final test";
    const calls = recorder(t, keptAnswer("decide-success"));
    await call(WRITE_TOOL, { ...OPENING, study: studies[0] });
    assert.equal(calls.length, 1);
    assert.ok(calls[0].args.includes("--question-id=journey:final_test"));
    assert.equal(stub.callsOf("showWarningMessage").length, 1);
  });
}

test("the write tool shows no modal for any other Decision", async (t) => {
  const { studies } = workspace(t, ["bike"]);
  const calls = recorder(t, keptAnswer("decide-success"));
  await CALLERS[0][1](WRITE_TOOL, { ...WRITE_INPUT, study: studies[0] });
  assert.equal(calls.length, 1);
  assert.equal(stub.callsOf("showWarningMessage").length, 0);
});

// A Study read after the opening of its final test: a development fit and the final test's fit on public_check, each with its Assessment.
const OPENED = {
  ok: true, write_sequence: 40,
  attempts: [
    { attempt_id: "a77e0000-0000-4000-8000-000000000001", observation_set_id: "0b5e0000-0000-4000-8000-000000000001", partition: "dev" },
    { attempt_id: "a77e0000-0000-4000-8000-000000000004", observation_set_id: "0b5e0000-0000-4000-8000-000000000003", partition: "public_check" },
  ],
  assessments: [
    { assessment_id: "a5e00000-0000-4000-8000-000000000001", observation_set_id: "0b5e0000-0000-4000-8000-000000000001" },
    { assessment_id: "a5e00000-0000-4000-8000-000000000003", observation_set_id: "0b5e0000-0000-4000-8000-000000000003" },
  ],
};

test("after the final test is opened, the chat delivers the lesson page, the notebook and the workbench, and the run tool still refuses public_check", async (t) => {
  const { studies: [study] } = workspace(t, ["bike"]);
  const started: string[][] = [];
  const markers: unknown[] = [];
  t.mock.method(childProcess, "execFile", (_program: string, args: string[], options: { env: Record<string, unknown> }, callback: (error: unknown, stdout: string, stderr: string) => void) => {
    const argv = args.slice(FIRST.length);
    // The deliver tool's reads of the current step and the data card's sample, before a notebook: past step 1, it records none.
    if (argv[0] === "journey") {
      const read = { ok: true, write_sequence: OPENED.write_sequence, steps: { current: { step: "final_test" } }, sample: null };
      setImmediate(() => callback(null, JSON.stringify(read), ""));
      return {};
    }
    if (argv[0] !== "status") started.push(argv);
    markers.push(options.env.HYPOTRAIL_DELIVER_TOOL);
    const stdout = argv[0] === "status" ? OPENED : { ok: true, report: { out: argv.find((each) => each.startsWith("--out="))?.slice(6), receipt: "r" } };
    setImmediate(() => callback(null, JSON.stringify(stdout), ""));
    return {};
  });
  for (const deliverable of ["lesson", "notebook", "workbench"]) {
    const text = await invoke(DELIVER, { study, deliverable, read_sequence: OPENED.write_sequence });
    assert.match(text, /is written at /, text);
    assert.equal(started.at(-1)?.[0], "report");
    assert.ok(started.at(-1)?.includes(`--${deliverable}`), JSON.stringify(started.at(-1)));
  }
  assert.equal(started.length, 3);
  // Only the deliver tool's report carries the marker that lets the CLI write after the opening; its status reads do not.
  assert.deepEqual(markers, Array(3).fill([undefined, undefined, "1"]).flat());
  // The run tool's own guard is unchanged: no assess, compare, run or report that touches public_check is started.
  const refusedByRunTool = [
    { command: "assess", arguments: ["--observations=0b5e0000-0000-4000-8000-000000000003", "--scorer=regression_mae_v1", "--references=r"] },
    { command: "compare", arguments: ["--control=a5e00000-0000-4000-8000-000000000001", "--candidate=a5e00000-0000-4000-8000-000000000003"] },
    { command: "run", arguments: ["ml", "--config=linear", "--partition=public_check", "--request-id=again"] },
    { command: "report", arguments: ["--out=/work/out/report.html"] },
    { command: "report", arguments: ["--lesson", "--out=/work/out/lesson.html"] },
  ];
  for (const input of refusedByRunTool) {
    const text = await invoke("hypotrail_run", { study, ...input, read_sequence: OPENED.write_sequence });
    assert.ok(text.startsWith("Refused (PUBLIC_CHECK_REFUSED):"), text);
  }
  assert.equal(started.length, 3);
  assert.ok(markers.slice(9).every((marker) => marker === undefined), JSON.stringify(markers));
});
