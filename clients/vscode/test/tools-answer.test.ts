import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { test } from "node:test";
import { exit, recorder } from "./recorder";
import { FIRST, invokeAlone, toolOf, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";

const TOOL = "hypotrail_answer";
const input = { pause_id: "split", option_id: "adopt", read_sequence: 8 };
const restatement = "Keep the declared split.";
const option = { id: "adopt", label: "I adopt this decision" };
const pause = {
  id: "split",
  kind: "decision",
  position: { step_id: "split", n: 4, total: 14 },
  options: [option, { id: "change", label: "Change something" }, { id: "explain", label: "Explain first" }],
  question: [ { text: restatement }, { text: "\n\nDo you adopt this decision?" } ],
  value: { id: "declared", words: [{ text: restatement }] },
};

function read(overrides: Record<string, unknown> = {}) {
  return exit(0, JSON.stringify({
    ok: true,
    write_sequence: 8,
    steps: { list: [
      { step: "split", name: "Split" },
      { step: "final_test", name: "Final test" },
      { step: "model_choice", decision: { option_id: "linear" } },
    ] },
    pause: { ...pause, ...overrides },
  }));
}

const answered = {
  recorded: 'Recorded · Split · your words: "I adopt this decision"',
  pause: { id: "quality", kind: "action" },
  then: { text: [{ text: "Next: check the data." }], commands: [] },
  panel_line: [{ text: "the path, Split" }],
  write_sequence: 10,
};
const success = exit(0, JSON.stringify({ ok: true, ...answered, decision: { signature: "omitted from the answer" } }));

for (const words of [undefined, ["  Yes, keep that exact split.\n", "--A second message 🚲."]] as const) {
  const channel = words === undefined ? "chat_choice" : "chat_relayed";
  test(`the journey answer gives the writer unchanged words on ${channel} and relays the core receipt`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, read(), success);
    const result = JSON.parse(await invokeAlone(TOOL, { study, ...input, value_id: "declared", words }));
    assert.deepEqual(result, answered);
    assert.equal(calls.length, 2);
    assert.deepEqual(calls[0].args, [...FIRST, "journey", `--study=${study}`, "--part=pause", "--step=current", "--json"]);
    const args = calls[1].args;
    assert.match(args.find((word) => word.startsWith("--request-id=")) ?? "", /^--request-id=[0-9a-f-]{36}$/);
    assert.deepEqual(args.filter((word) => !word.startsWith("--request-id=")), [
      ...FIRST, "journey", "answer", `--study=${study}`, "--pause=split", "--option=adopt", "--value=declared",
      ...(words ?? []).map((word) => `--words=${word}`), `--channel=${channel}`, "--read-sequence=8", "--json",
    ]);
  });
}

for (const [name, words] of [
  ["picked", undefined],
  ["typed", ["Yes, keep this split."]],
] as const) {
  test(`the ${name} confirmation relays the current step, restatement and recording level`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, read());
    const tool = toolOf(TOOL);
    const prepared = await tool.prepareInvocation!({ input: { study, ...input, words } }, {}) as {
      confirmationMessages: { title: string; message: string };
    };
    const expected = fs.readFileSync(path.join(__dirname, "..", "..", "test", "confirmations", `journey-answer-${name}.txt`), "utf8");
    assert.equal(prepared.confirmationMessages.title, "Record this Decision in the Hypotrail Study?");
    assert.equal(prepared.confirmationMessages.message + "\n", expected);
    assert.equal(calls.length, 1);
  });
}

const cases = [
  ["STUDY_NOT_FOUND", { study: "relative", pause_id: false }, read(), 0],
  ["NO_JOURNEY", { pause_id: false }, exit(2, JSON.stringify({ ok: false, error: { code: "UNSUPPORTED_CAPABILITY" } })), 1],
  ["ARGUMENTS_NOT_VALID", { words: ["🚲".repeat(16001)], pause_id: "stale", option_id: "change" }, read(), 1],
  ["PAUSE_NOT_WAITING", { pause_id: "stale", option_id: "change" }, read(), 1],
  ["OPTION_RECORDS_NOTHING", { option_id: "change" }, read(), 1],
  ["OPTION_NOT_OFFERED", { value_id: "unoffered", pause_id: "split" }, read(), 1],
  ["OPTION_NOT_OFFERED", { option_id: "continue" }, read(), 1],
] as const;

for (const [code, overrides, reply, reads] of cases) {
  test(`the journey answer refuses ${code} before a writer starts`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, reply);
    const args = { study, ...input, ...overrides };
    assert.match(await invokeAlone(TOOL, args), new RegExp(code));
    assert.equal(calls.length, reads);
    assert.deepEqual(stub.callsOf("showWarningMessage"), []);
  });
}

test("the final test requires its own modal on invocation and dismissal writes nothing", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const final = read({ id: "final_test", position: { step_id: "final_test", n: 13, total: 14 } });
  const calls = recorder(t, final);
  const args = { study, ...input, pause_id: "final_test" };
  await toolOf(TOOL).prepareInvocation!({ input: args }, {});
  assert.equal(stub.callsOf("showWarningMessage").length, 0);
  assert.match(await invokeAlone(TOOL, args), /FINAL_TEST_NOT_CONFIRMED/);
  assert.equal(calls.length, 2);
  assert.ok(calls.every(({ args: argv }) => !argv.includes("answer")));
  assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args: argv }) => argv), [
    ["Open the final test once, for linear?", { modal: true }, "Open the final test"],
  ]);
});

test("a stale write is relayed and never retried", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const error = { code: "STUDY_CHANGED", message: "The Study changed.", stage: "write_sequence" };
  const calls = recorder(t, read(), exit(6, JSON.stringify({ ok: false, error })));
  const answer = await invokeAlone(TOOL, { study, ...input });
  assert.match(answer, /Read the Study again/);
  assert.match(answer, /STUDY_CHANGED/);
  assert.equal(calls.length, 2);
});

test("the final test confirmed in its modal starts the writer once", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const final = read({ id: "final_test", position: { step_id: "final_test", n: 13, total: 14 } });
  const calls = recorder(t, final, success);
  stub.state.warningChoice = "Open the final test";
  const result = JSON.parse(await invokeAlone(TOOL, { study, ...input, pause_id: "final_test" }));
  assert.deepEqual(result, answered);
  assert.equal(stub.callsOf("showWarningMessage").length, 1);
  assert.deepEqual(calls.map(({ args: argv }) => argv.slice(FIRST.length, FIRST.length + 2)), [
    ["journey", `--study=${study}`], ["journey", "answer"],
  ]);
});

test("a write with no usable answer is not reported as refused: the Decision may have been recorded", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, read(), exit(0, "not JSON"));
  const answer = await invokeAlone(TOOL, { study, ...input });
  assert.doesNotMatch(answer, /Refused/);
  assert.match(answer, /no usable answer \(no_json\): outcome unknown\. The Decision may have been recorded\. Read the Study again\./);
  assert.equal(calls.length, 2);
});

// T25: the real CLI names a picked choice's decision value by its own id (`mae_reduction:0.1` for the pick `0.1`).
test("a picked choice is adopted though the core names the selected value by its own id", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const choice = read({
    id: "success_criterion", kind: "choice", value: null, position: { step_id: "success_criterion", n: 6, total: 14 },
    choice_options: [{ id: "0.05" }, { id: "0.1" }], options: [{ id: "0.05", label: "5%" }, { id: "0.1", label: "10%" }],
  });
  const selected = read({ id: "success_criterion", value: { id: "mae_reduction:0.1", words: [{ text: restatement }] } });
  const calls = recorder(t, choice, selected, success, choice);
  const answer = { study, ...input, pause_id: "success_criterion", value_id: "0.1" };
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, answer)), answered);
  assert.deepEqual(calls[1].args.slice(FIRST.length), [
    "journey", `--study=${study}`, "--part=pause", "--step=success_criterion", "--value=0.1", "--json",
  ]);
  assert.ok(calls[2].args.includes("--value=0.1"));
  assert.match(await invokeAlone(TOOL, { ...answer, value_id: "0.5" }), /OPTION_NOT_OFFERED/);
});

// T25: the real pause read lists only the current step; the modal names the chosen Configuration from the path read.
test("the final test's modal names the chosen Configuration read from the path when the pause read lists only its step", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const only = exit(0, JSON.stringify({
    ok: true, write_sequence: 8, steps: { list: [{ step: "final_test", name: "Final test" }] },
    pause: { ...pause, id: "final_test", position: { step_id: "final_test", n: 13, total: 14 } },
  }));
  const path = exit(0, JSON.stringify({ ok: true, write_sequence: 8, steps: { list: [
    { step: "model_choice", decision: { option_id: "linear" } }, { step: "final_test" },
  ] } }));
  const calls = recorder(t, only, path, success);
  stub.state.warningChoice = "Open the final test";
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, { study, ...input, pause_id: "final_test" })), answered);
  assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args: argv }) => argv[0]), ["Open the final test once, for linear?"]);
  assert.deepEqual(calls.map(({ args: argv }) => argv.slice(FIRST.length, FIRST.length + 3)), [
    ["journey", `--study=${study}`, "--part=pause"], ["journey", `--study=${study}`, "--part=path"], ["journey", "answer", `--study=${study}`],
  ]);
});

// Owner decision "A" (chadlis/hypotrail#75, comment 7282959254): a value with no fixed text is restated by the guide.
const guided = { restatement_by: "guide", question: "Do you adopt this decision?", value: { id: "declared", words: [] } };
const sentence = "You keep the split the Workload declares, as the guide says it here.";

test("a guide restatement is shown in the confirmation with its provenance and passed to the writer verbatim", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, read(guided), read(guided), success);
  const args = { study, ...input, restatement: sentence };
  const prepared = await toolOf(TOOL).prepareInvocation!({ input: args }, {}) as {
    confirmationMessages: { message: string };
  };
  assert.deepEqual(prepared.confirmationMessages.message.split("\n"), [
    "Step 4/14 · Split", sentence, "Restatement written by the guide in the chat, shown to you", "I adopt this decision",
    "Recorded as: your decision, picked in the chat and relayed by the guide · not authenticated",
  ]);
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, args)), answered);
  assert.ok(calls[2].args.includes(`--restatement=${sentence}`));
});

for (const [code, overrides, reply] of [
  ["RESTATEMENT_REQUIRED", {}, read(guided)],
  ["RESTATEMENT_NOT_ACCEPTED", { restatement: sentence }, read()],
  ["ARGUMENTS_NOT_VALID", { restatement: "   " }, read(guided)],
] as const) {
  test(`the journey answer refuses ${code} for a restatement before a writer starts`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, reply);
    assert.match(await invokeAlone(TOOL, { study, ...input, ...overrides }), new RegExp(code));
    assert.equal(calls.length, 1);
  });
}
