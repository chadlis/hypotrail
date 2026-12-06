import { test } from "node:test";
import assert from "node:assert/strict";
import { exit, recorder } from "./recorder";
import { CALLERS, FIRST, invoke, invokeAlone, keptAnswer, workspace, WRITE_INPUT, WRITE_TOOL } from "./tools-harness";
import * as stub from "./vscode-stub";

// A Decision recorded as the person's at a step they answer alone goes through the extension's own modal, which VS Code's
// "Always Allow" for the tool does not skip: called by `invoke` alone, the tool still asks it.
const TOOL = "hypotrail_answer";
const CHOSEN = "You choose the linear model: it is the simplest configuration within one standard error of the best one.";
const CONCLUDED = "You adopt the linear model: the criterion fixed in advance is met, with its limits.";
const TYPED_LEVEL = "Recorded as: your decision, typed in the chat and relayed by the guide · not authenticated";
const UNDECLARED_LEVEL = "Recorded as: your decision, with no words of yours, at the level \"undeclared\" · not authenticated";
const PICKED_LEVEL = "Recorded as: your decision, picked in the chat and relayed by the guide · not authenticated";
const options = [
  { id: "adopt", label: "I adopt this decision" }, { id: "change", label: "Change something" }, { id: "explain", label: "Explain first" },
];
const PAUSES = [
  ["model_choice", "Model choice", 12, CHOSEN],
  ["conclusion", "Conclusion", 14, CONCLUDED],
] as const;

function pauseRead(step: string, name: string, n: number, words: string, overrides: Record<string, unknown> = {}) {
  return exit(0, JSON.stringify({
    ok: true, write_sequence: 72, steps: { list: [{ step, name }] },
    pause: {
      id: step, kind: "decision", position: { step_id: step, n, total: 14 }, options,
      question: [{ text: words }, { text: "\n\nDo you adopt this decision?" }], value: { id: "linear", words: [{ text: words }] },
      ...overrides,
    },
  }));
}

const recorded = exit(0, JSON.stringify({
  ok: true, recorded: "Recorded", pause: { id: "next", kind: "action" }, then: { text: [], commands: [] }, panel_line: [], write_sequence: 74,
}));
const typed = ["Yes, I adopt it, because it is the simplest."];

for (const [step, name, n, words] of PAUSES) {
  for (const [how, call] of [["through prepareInvocation", invoke], ["by invoke alone", invokeAlone]] as const) {
    test(`the answer tool called ${how} at ${name} sends nothing unless the person records it in the modal`, async (t) => {
      const { studies: [study] } = workspace(t, ["study"]);
      for (const choice of [undefined, "Cancel"]) {
        stub.state.warningChoice = choice;
        const calls = recorder(t, pauseRead(step, name, n, words));
        const text = await call(TOOL, { study, pause_id: step, option_id: "adopt", words: typed, read_sequence: 72 });
        assert.equal(text, "Refused (DECISION_NOT_CONFIRMED): The Decision was not confirmed.");
        assert.ok(calls.every(({ args }) => !args.includes("answer")), JSON.stringify(calls.map(({ args }) => args)));
      }
      assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), Array(2).fill([
        `Record your Decision at Step ${n}/14 · ${name}?`, { modal: true, detail: [words, typed[0], TYPED_LEVEL].join("\n") }, "Record",
      ]));
    });
  }

  test(`the answer tool records ${name} once when the person records it in the modal`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    stub.state.warningChoice = "Record";
    const calls = recorder(t, pauseRead(step, name, n, words), recorded);
    await invokeAlone(TOOL, { study, pause_id: step, option_id: "adopt", read_sequence: 72 });
    assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), [
      [`Record your Decision at Step ${n}/14 · ${name}?`, { modal: true, detail: [words, "I adopt this decision", PICKED_LEVEL].join("\n") }, "Record"],
    ]);
    const answers = calls.filter(({ args }) => args.slice(FIRST.length, FIRST.length + 2).join(" ") === "journey answer");
    assert.equal(answers.length, 1);
    assert.ok(answers[0].args.includes(`--pause=${step}`));
  });
}

test("the modal marks a value the guide restated as the guide's, as the VS Code confirmation does", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const sentence = "You choose the ridge model with its penalty chosen by nested cross-validation.";
  stub.state.warningChoice = "Record";
  const guided = pauseRead("model_choice", "Model choice", 12, CHOSEN, {
    restatement_by: "guide", question: "Do you adopt this decision?", value: { id: "ridge_nested_cv", words: [] },
  });
  const calls = recorder(t, guided, recorded);
  await invokeAlone(TOOL, { study, pause_id: "model_choice", option_id: "adopt", restatement: sentence, words: typed, read_sequence: 72 });
  assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), [[
    "Record your Decision at Step 12/14 · Model choice?",
    { modal: true, detail: [sentence, "Restatement written by the guide in the chat, shown to you", typed[0], TYPED_LEVEL].join("\n") },
    "Record",
  ]]);
  assert.ok(calls[1].args.includes(`--restatement=${sentence}`));
});

// The write tool reads the journey's path for the step's place and name, then asks the same modal before a human Decision there.
function pathRead() {
  return exit(0, JSON.stringify({ ok: true, write_sequence: 12, steps: { total: 14, list: [
    { step: "model_choice", name: "Model choice", n: 12 }, { step: "final_test", name: "Final test", n: 13 }, { step: "conclusion", name: "Conclusion", n: 14 },
  ] } }));
}

const CHOICE = {
  ...WRITE_INPUT,
  question: "Which model do you choose?",
  option: "The linear model",
  question_id: "journey:model_choice",
  option_id: "linear",
  words: ["Yes, the linear model."],
};

// The modal shows what the record holds, in the write tool's own confirmation lines, then the level the core gives it.
const QUESTION_LINE = 'Question: "Which model do you choose?"';
const OPTION_LINE = 'Option: "The linear model"';
const PR_LEVEL = 'Recorded as: your decision, at the level "pr": its source cites a pull request at a commit · not authenticated';
const PULL = `https://github.com/chadlis/hypotrail/pull/640@${"a".repeat(40)}`;

function wordsLines(...words: string[]): string[] {
  return [
    "Words, each as Copilot relays it:", ...words.map((word) => JSON.stringify(word)),
    "These words are recorded as relayed by Copilot (channel chat_relayed); they are not checked against the chat.",
  ];
}

for (const [source, words, level] of [
  [PULL, ["Yes, the linear model."], PR_LEVEL],
  [PULL, undefined, PR_LEVEL],
  ["the one-standard-error rule", ["Yes, the linear model."], TYPED_LEVEL],
  ["the one-standard-error rule", undefined, UNDECLARED_LEVEL],
] as const) {
  test(`the write tool's modal states the level ${JSON.stringify(level.slice(0, 40))} of a human Decision with the source ${JSON.stringify(source.slice(0, 20))} and ${words ? "words" : "no words"}`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    stub.state.warningChoice = "Record";
    const calls = recorder(t, pathRead(), keptAnswer("decide-success"));
    await invokeAlone(WRITE_TOOL, { ...CHOICE, source, words, by: words ? "the person" : undefined, study: studies[0] });
    assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), [[
      "Record your Decision at Step 12/14 · Model choice?",
      { modal: true, detail: [
        QUESTION_LINE, OPTION_LINE, `Source: ${JSON.stringify(source)}`,
        ...(words ? [...wordsLines(...words).slice(0, -1), 'By: "the person"', ...wordsLines().slice(-1)] : []), level,
      ].join("\n") },
      "Record",
    ]]);
    assert.equal(calls.filter(({ args }) => args.includes("decide")).length, 1);
  });
}

for (const [how, call] of CALLERS) {
  test(`the write tool called ${how} for a human model choice sends nothing unless the person records it in the modal`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    for (const choice of [undefined, "Cancel"]) {
      stub.state.warningChoice = choice;
      const calls = recorder(t, pathRead(), keptAnswer("decide-success"));
      const text = await call(WRITE_TOOL, { ...CHOICE, study: studies[0] });
      assert.equal(text, "Refused (DECISION_NOT_CONFIRMED): The Decision was not confirmed.");
      assert.ok(calls.every(({ args }) => !args.includes("decide")), JSON.stringify(calls.map(({ args }) => args)));
    }
    assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), Array(2).fill([
      "Record your Decision at Step 12/14 · Model choice?",
      { modal: true, detail: [QUESTION_LINE, OPTION_LINE, ...wordsLines("Yes, the linear model."), TYPED_LEVEL].join("\n") }, "Record",
    ]));
  });

  test(`the write tool called ${how} for a human conclusion starts decide once after the person records it in the modal`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    stub.state.warningChoice = "Record";
    const calls = recorder(t, pathRead(), keptAnswer("decide-success"));
    await call(WRITE_TOOL, { ...CHOICE, question_id: "journey:conclusion", option_id: "adopt_model", words: undefined, study: studies[0] });
    assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), [[
      "Record your Decision at Step 14/14 · Conclusion?",
      { modal: true, detail: [QUESTION_LINE, OPTION_LINE, UNDECLARED_LEVEL].join("\n") }, "Record",
    ]]);
    const decided = calls.filter(({ args }) => args.includes("decide"));
    assert.equal(decided.length, 1);
    assert.ok(decided[0].args.includes("--question-id=journey:conclusion"));
    // With no words the record carries no channel: the core gives it the level "undeclared", which the modal states.
    assert.ok(!decided[0].args.some((argument) => argument.startsWith("--words") || argument.startsWith("--channel")));
  });

  test(`the write tool called ${how} refuses a proxy Decision at Model choice or Conclusion and starts nothing`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    for (const question_id of ["journey:model_choice", "journey:conclusion"]) {
      const calls = recorder(t, keptAnswer("decide-success"));
      const text = await call(WRITE_TOOL, {
        ...CHOICE, question_id, author: "proxy", words: undefined, source: "the one-standard-error rule", study: studies[0],
      });
      assert.match(text, /^Refused \(PERSON_ONLY_STEP\): /);
      assert.equal(calls.length, 0);
    }
    assert.equal(stub.callsOf("showWarningMessage").length, 0);
  });
}

test("at Conclusion the modal shows the conclusion text the Decision records as its option, whole", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const recordedText = "On the 40 rows of the final test, set aside before any look, the linear model is off by 5.80 mpg on average.";
  stub.state.warningChoice = "Record";
  const calls = recorder(t, pauseRead("conclusion", "Conclusion", 14, CONCLUDED, { conclusion_text: recordedText }), recorded);
  await invokeAlone(TOOL, { study, pause_id: "conclusion", option_id: "adopt", words: typed, read_sequence: 72 });
  assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), [[
    "Record your Decision at Step 14/14 · Conclusion?",
    { modal: true, detail: [CONCLUDED, recordedText, typed[0], TYPED_LEVEL].join("\n") }, "Record",
  ]]);
  assert.equal(calls.length, 2);
});
