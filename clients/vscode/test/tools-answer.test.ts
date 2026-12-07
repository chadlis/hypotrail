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

test("the chat tool records delegation only for an offered default with the person's words", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const words = ["Please use the Journey default."];
  const calls = recorder(t, read({ delegable: true }), success);
  const result = await invokeAlone(TOOL, { study, ...input, words, delegated: true });
  assert.deepEqual(JSON.parse(result), answered);
  assert.ok(calls[0].args.includes("--delegation"));
  assert.ok(calls[1].args.includes("--delegated"));
  assert.ok(calls[1].args.includes(`--words=${words[0]}`));
});

test("the chat tool refuses to delegate Model choice before it starts a writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, read({ id: "model_choice", delegable: false }));
  const result = await invokeAlone(TOOL, {
    study, ...input, pause_id: "model_choice", words: ["Pick for me."], delegated: true,
  });
  assert.match(result, /DELEGATION_REFUSED/);
  assert.equal(calls.length, 1);
});

test("the chat tool confirms and records a person's change to an automatic choice", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const review = read({
    id: "model_choice", automatic_review: true,
    position: { step_id: "model_choice", n: 12, total: 14 },
    value: { id: "linear", words: [{ text: "Linear regression" }] },
    choice_options: [{ id: "mean_baseline", label: "Keep the baseline", review_restatement: "Choose the mean baseline." }],
  });
  const proposal = read({
    id: "model_choice", automatic_review: true,
    position: { step_id: "model_choice", n: 12, total: 14 },
    value: { id: "mean_baseline", words: [{ text: "Choose the mean baseline." }] },
  });
  const calls = recorder(t, review, review, proposal, review, proposal, success);
  const words = ["I want to keep the baseline."];
  const args = { study, pause_id: "model_choice", option_id: "adopt", value_id: "mean_baseline", read_sequence: 8, words };
  assert.match(await invokeAlone(TOOL, { ...args, option_id: "change" }), /OPTION_RECORDS_NOTHING/);
  assert.equal(calls.length, 1);
  const prepared = await toolOf(TOOL).prepareInvocation!({ input: args }, {}) as { confirmationMessages: { message: string } };
  assert.match(prepared.confirmationMessages.message, /Choose the mean baseline\./);
  // Model choice is the person's alone: they record it in the extension's modal.
  stub.state.warningChoice = "Record";
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, args)), answered);
  assert.equal(calls.length, 6);
  for (const index of [2, 4]) {
    assert.ok(calls[index].args.includes("--step=current"));
    assert.ok(calls[index].args.includes("--value=mean_baseline"));
  }
  assert.ok(calls[5].args.includes("--option=adopt"));
  assert.ok(calls[5].args.includes("--value=mean_baseline"));
  assert.ok(calls[5].args.includes(`--words=${words[0]}`));
});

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

// "Change something" at the Variants: the person composes a set from the declared kinds, at most `choice_max`.
const kinds = ["ridge_nested_cv", "ridge_stronger", "ebm", "hgb"].map((id) => ({ id, label: id, value: id }));
const variants = read({
  id: "model_variant", position: { step_id: "model_variant", n: 11, total: 14 }, choice_max: 3, choice_options: kinds,
  value: { id: 'variants:["ridge_nested_cv","ebm"]', words: [{ text: restatement }] },
});
const composedSet = 'variants:["ridge_stronger","hgb"]';
const composedPause = read({ id: "model_variant", ...guided, value: { id: composedSet, words: [] } });

test("a variant set composed from the offered kinds is read again with its value and recorded with the guide's restatement", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, variants, composedPause, success);
  const answer = { study, ...input, pause_id: "model_variant", value_id: composedSet, restatement: sentence };
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, answer)), answered);
  assert.deepEqual(calls[1].args.slice(FIRST.length), [
    "journey", `--study=${study}`, "--part=pause", "--step=model_variant", `--value=${composedSet}`, "--json",
  ]);
  assert.ok(calls[2].args.includes(`--value=${composedSet}`) && calls[2].args.includes(`--restatement=${sentence}`));
});

for (const [name, value] of [
  ["more than choice_max kinds", 'variants:["ridge_nested_cv","ridge_stronger","ebm","hgb"]'],
  ["a kind that is not offered", 'variants:["random_forest"]'],
  ["kinds out of the offered order", 'variants:["hgb","ridge_stronger"]'],
  ["a kind twice", 'variants:["hgb","hgb"]'],
  ["an empty set", "variants:[]"],
] as const) {
  test(`a variant set with ${name} is refused before any read again`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, variants);
    const answer = { study, ...input, pause_id: "model_variant", value_id: value, restatement: sentence };
    assert.match(await invokeAlone(TOOL, answer), /OPTION_NOT_OFFERED/);
    assert.equal(calls.length, 1);
  });
}

test("without choice_max a pause takes one offered alternative only", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const single = read({ id: "model_variant", choice_options: kinds, value: { id: 'variants:["ridge_nested_cv","ebm"]', words: [] } });
  const calls = recorder(t, single);
  const answer = { study, ...input, pause_id: "model_variant", value_id: composedSet, restatement: sentence };
  assert.match(await invokeAlone(TOOL, answer), /OPTION_NOT_OFFERED/);
  assert.equal(calls.length, 1);
});

// "Change something" at the prediction moment: the person's change message, whole, is proposed back and is the restatement.
const moment = "when the dealer orders the car, before it is built";
const message = `  \u201c${moment}\u201d\n`;
const predictionTime = read({ id: "prediction_time", position: { step_id: "prediction_time", n: 2, total: 14 } });

for (const [name, words] of [["picked", undefined], ["typed", ["Yes, that is the moment."]]] as const) {
  test(`a restated prediction moment with a ${name} adoption is confirmed as the person's, without the guide's provenance`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, predictionTime, predictionTime, success);
    const args = { study, ...input, pause_id: "prediction_time", restatement: moment, moment_message: message, words };
    const prepared = await toolOf(TOOL).prepareInvocation!({ input: args }, {}) as { confirmationMessages: { message: string } };
    assert.deepEqual(prepared.confirmationMessages.message.split("\n"), [
      "Current step", moment, ...(words ?? ["I adopt this decision"]),
      `Recorded as: your decision, ${name} in the chat and relayed by the guide · not authenticated`,
    ]);
    assert.deepEqual(JSON.parse(await invokeAlone(TOOL, args)), answered);
    const argv = calls[2].args;
    assert.ok(argv.includes(`--restatement=${moment}`) && argv.includes(`--moment-message=${message}`));
    assert.ok(argv.includes(`--channel=${words === undefined ? "chat_choice" : "chat_relayed"}`));
  });
}

for (const [name, overrides, reply] of [
  ["for a fragment of the person's message", { restatement: moment, moment_message: `not ${moment}` }, predictionTime],
  ["for a sentence that holds it", { restatement: moment, moment_message: `I would say ${moment}.` }, predictionTime],
  ["without the person's message", { restatement: moment }, predictionTime],
  ["without the restatement", { moment_message: message }, predictionTime],
  ["at any other step", { pause_id: "split", restatement: moment, moment_message: message }, read()],
] as const) {
  test(`a restated moment is refused ${name} before a writer starts`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, reply);
    assert.match(await invokeAlone(TOOL, { study, ...input, pause_id: "prediction_time", ...overrides }), /RESTATEMENT_NOT_ACCEPTED/);
    assert.equal(calls.length, 1);
  });
}

// "Change something" at the Preparation: the default, without transformation, is read again and restated by the guide.
test("the default preparation is an offered alternative, read again and recorded with the guide's restatement", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const drafted = read({
    id: "preprocessing", position: { step_id: "preprocessing", n: 8, total: 14 },
    choice_options: [{ id: "default", label: "Without transformation", value: "default" }],
    value: { id: "draft", words: [{ text: restatement }] },
  });
  const restated = read({ id: "preprocessing", ...guided, value: { id: "default", words: [] } });
  const calls = recorder(t, drafted, restated, success);
  const answer = { study, ...input, pause_id: "preprocessing", value_id: "default", restatement: sentence };
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, answer)), answered);
  assert.deepEqual(calls[1].args.slice(FIRST.length), [
    "journey", `--study=${study}`, "--part=pause", "--step=preprocessing", "--value=default", "--json",
  ]);
  assert.ok(calls[2].args.includes("--value=default") && calls[2].args.includes(`--restatement=${sentence}`));
});

// The CLI and the tool trim a change message alike: the cases are shared with `tests/test_journey_change_something.py`.
const trimCases = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "test", "moment-trim-cases.json"), "utf8")).cases as
  { message: string; moment: string }[];

for (const { message: typed, moment: kept } of trimCases) {
  test(`the change message ${JSON.stringify(typed)} restates the moment ${JSON.stringify(kept)}`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, predictionTime, success);
    const args = { study, ...input, pause_id: "prediction_time", restatement: kept, moment_message: typed };
    assert.deepEqual(JSON.parse(await invokeAlone(TOOL, args)), answered);
    assert.ok(calls[1].args.includes(`--restatement=${kept}`) && calls[1].args.includes(`--moment-message=${typed}`));
  });
}

test("a part of a message with quotes inside is refused: the message is kept whole", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, predictionTime);
  const args = {
    study, ...input, pause_id: "prediction_time", moment_message: '"after delivery" or "before delivery"',
    restatement: 'after delivery" or "before delivery',
  };
  assert.match(await invokeAlone(TOOL, args), /RESTATEMENT_NOT_ACCEPTED/);
  assert.equal(calls.length, 1);
});

for (const typed of [message, moment, ` ${moment}\t`]) {
  test(`a typed adoption ${JSON.stringify(typed)} that repeats the moment message is refused`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, predictionTime);
    const args = { study, ...input, pause_id: "prediction_time", restatement: moment, moment_message: message, words: [typed] };
    assert.match(await invokeAlone(TOOL, args), /not their moment message again/);
    assert.equal(calls.length, 1);
  });
}

test("a late criterion answer reads the named choice before asking the writer", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const named = exit(0, JSON.stringify({
    ok: true, write_sequence: 8, revisable_criterion: "mae_reduction:0.1",
    pause: { ...pause, id: "success_criterion", kind: "choice", value: null,
      choice_options: [{ id: "0.1" }, { id: "0.2" }] },
  }));
  const selected = read({ id: "success_criterion", value: { id: "mae_reduction:0.2", words: [{ text: restatement }] } });
  const calls = recorder(t, read({ id: "conclusion" }), named, selected, success);
  const answer = { study, ...input, pause_id: "success_criterion", value_id: "0.2" };
  assert.deepEqual(JSON.parse(await invokeAlone(TOOL, answer)), answered);
  assert.deepEqual(calls[1].args.slice(FIRST.length), [
    "journey", `--study=${study}`, "--part=pause", "--step=success_criterion", "--json",
  ]);
  assert.ok(calls[2].args.includes("--value=0.2"));
  assert.ok(calls[3].args.includes("--pause=success_criterion"));
});

const axisAnswer = {
  recorded: 'Recorded · Decision authority: automatic · your words: "Take the decisions from here." · typed in the chat, relayed, not authenticated',
  pause: { id: "split", kind: "decision" },
  then: null,
  panel_line: [{ text: "the path, Split" }],
  write_sequence: 9,
};

for (const [axis, value] of [["decision_authority", "automatic"], ["guidance_depth", "senior"]] as const) {
  test(`a change of the ${axis.replace("_", " ")} is relayed with the person's words alone, without a pause read`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t, exit(0, JSON.stringify({ ok: true, ...axisAnswer, decision: {} })));
    const words = ["Take the decisions from here."];
    const args = { study, pause_id: axis, option_id: value, words, read_sequence: 8 };
    const prepared = await toolOf(TOOL).prepareInvocation!({ input: args }, {}) as { confirmationMessages: { message: string } };
    assert.match(prepared.confirmationMessages.message, new RegExp(`${axis === "decision_authority" ? "Decision authority" : "Guidance depth"}: ${value}`));
    assert.match(prepared.confirmationMessages.message, /Take the decisions from here\./);
    assert.deepEqual(JSON.parse(await invokeAlone(TOOL, args)), axisAnswer);
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].args.filter((word) => !word.startsWith("--request-id=")), [
      ...FIRST, "journey", "answer", `--study=${study}`, `--pause=${axis}`, `--option=${value}`, `--words=${words[0]}`,
      "--channel=chat_relayed", "--read-sequence=8", "--json",
    ]);
  });
}

for (const [name, input] of [
  ["without the person's words", { pause_id: "decision_authority", option_id: "automatic" }],
  ["with only blank words", { pause_id: "decision_authority", option_id: "automatic", words: ["   "] }],
  ["to a value the axis does not offer", { pause_id: "guidance_depth", option_id: "automatic", words: ["Go."] }],
  ["with a value of a pause", { pause_id: "decision_authority", option_id: "accompanied", value_id: "declared", words: ["Mine."] }],
  ["delegated", { pause_id: "decision_authority", option_id: "accompanied", delegated: true, words: ["Mine."] }],
] as const) {
  test(`a change of an axis ${name} is refused before any CLI call`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    const calls = recorder(t);
    assert.match(await invokeAlone(TOOL, { study, read_sequence: 8, ...input }), /Refused \((ARGUMENTS_NOT_VALID|OPTION_NOT_OFFERED)\)/);
    assert.equal(calls.length, 0);
  });
}
