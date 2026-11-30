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

function read(overrides: Record<string, unknown> = {}, sequence = 8, modelDecision = "model-choice") {
  return exit(0, JSON.stringify({
    ok: true,
    write_sequence: sequence,
    steps: { list: [
      { step: "split", name: "Split" },
      { step: "final_test", name: "Final test" },
      { step: "model_choice", decision: { option_id: "linear", decision_id: modelDecision } },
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

const finalPause = {
  id: "final_test",
  position: { step_id: "final_test", n: 13, total: 14 },
  proposal: [{ text: "Opening proposal" }],
};

test("the selected read cannot discard the current read's final-test marker", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const current = read({
    kind: "choice",
    position: finalPause.position,
    choice_options: [{ id: "declared" }],
    value: null,
  });
  const calls = recorder(t, current, read());
  const result = await invokeAlone(TOOL, { study, ...input, value_id: "declared" });
  assert.match(result, /FINAL_TEST_NOT_CONFIRMED/);
  assert.equal(stub.callsOf("showWarningMessage").length, 1);
  assert.equal(calls.length, 2);
  assert.ok(calls.every(({ args }) => !args.includes("answer")));
});

test("a stale final test answer refuses before showing the modal", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, read(finalPause, 9));
  assert.match(await invokeAlone(TOOL, { study, ...input, pause_id: "final_test" }), /STUDY_CHANGED/);
  assert.equal(calls.length, 1);
  assert.deepEqual(stub.callsOf("showWarningMessage"), []);
});

for (const [option_id, expected] of [
  ["change", "OPTION_RECORDS_NOTHING"],
  ["explain", "OPTION_RECORDS_NOTHING"],
  ["unknown", "OPTION_NOT_OFFERED"],
] as const) {
  test(`the final-test ${expected} refusal precedes a stale sequence for ${option_id}`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, read(finalPause, 9));
    const result = await invokeAlone(TOOL, { study, ...input, pause_id: "final_test", option_id });
    assert.match(result, new RegExp(expected));
    assert.equal(calls.length, 1);
    assert.deepEqual(stub.callsOf("showWarningMessage"), []);
  });
}

for (const [name, refreshed, writes] of [
  ["matching", read(finalPause), true],
  ["changed sequence", read(finalPause, 9), false],
  ["changed model Decision", read(finalPause, 8, "different-choice"), false],
  ["changed opening text", read({ ...finalPause, question: "Different opening proposal" }), false],
  ["changed adoption label", read({ ...finalPause, options: [{ ...option, label: "Different choice" }] }), false],
  ["changed proposal body", read({ ...finalPause, proposal: [{ text: "Different proposal" }] }), false],
  ["changed question citation at the same words", read({
    ...finalPause,
    question: [{ text: restatement, record_id: "synthetic-other-record" }, pause.question[1]],
  }), false],
  ["changed option description", read({ ...finalPause, options: [{ ...option, description: "Changed" }] }), false],
] as const) {
  test(`the final-test modal accepts only the ${name} preview before writing`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    stub.state.warningChoice = "Open the final test";
    const calls = recorder(t, read(finalPause), refreshed, success);
    const result = await invokeAlone(TOOL, { study, ...input, pause_id: "final_test" });
    assert.equal(stub.callsOf("showWarningMessage").length, 1);
    assert.equal(calls.length, writes ? 3 : 2);
    assert.ok(calls.slice(0, 2).every(({ args }) => !args.includes("answer")));
    if (writes) {
      assert.deepEqual(JSON.parse(result), answered);
      assert.ok(calls[2].args.includes("--read-sequence=8"));
    } else {
      assert.match(result, /STUDY_CHANGED/);
    }
  });
}

test("a stale write is relayed and never retried", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const error = { code: "STUDY_CHANGED", message: "The Study changed.", stage: "write_sequence" };
  const calls = recorder(t, read(), exit(6, JSON.stringify({ ok: false, error })));
  const answer = await invokeAlone(TOOL, { study, ...input });
  assert.match(answer, /Read the Study again/);
  assert.match(answer, /STUDY_CHANGED/);
  assert.equal(calls.length, 2);
});
