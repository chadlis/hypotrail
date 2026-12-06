import { test } from "node:test";
import assert from "node:assert/strict";
import { exit, recorder } from "./recorder";
import { CALLERS, FIRST, invoke, invokeAlone, keptAnswer, workspace, WRITE_INPUT, WRITE_TOOL } from "./tools-harness";
import * as stub from "./vscode-stub";

// A Decision recorded as the person's at a step they answer alone goes through the extension's own modal, which VS Code's
// "Always Allow" for the tool does not skip: called by `invoke` alone, the tool still asks it.
const ANSWER_TOOL = "hypotrail_answer";
const CHOSEN = "You choose the linear model: it is the simplest configuration within one standard error of the best one.";
const CONCLUDED = "You adopt the linear model: the criterion fixed in advance is met, with its limits.";
const options = [
  { id: "adopt", label: "I adopt this decision" }, { id: "change", label: "Change something" }, { id: "explain", label: "Explain first" },
];
const PAUSES = [
  ["model_choice", "Model choice", 12, CHOSEN],
  ["conclusion", "Conclusion", 14, CONCLUDED],
] as const;

function pauseRead(step: string, name: string, n: number, words: string) {
  return exit(0, JSON.stringify({
    ok: true, write_sequence: 72, steps: { list: [{ step, name }] },
    pause: {
      id: step, kind: "decision", position: { step_id: step, n, total: 14 }, options,
      question: [{ text: words }, { text: "\n\nDo you adopt this decision?" }], value: { id: "linear", words: [{ text: words }] },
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
        const text = await call(ANSWER_TOOL, { study, pause_id: step, option_id: "adopt", words: typed, read_sequence: 72 });
        assert.equal(text, "Refused (DECISION_NOT_CONFIRMED): The decision was not confirmed.");
        assert.ok(calls.every(({ args }) => !args.includes("answer")), JSON.stringify(calls.map(({ args }) => args)));
      }
      assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), Array(2).fill([
        `Record your decision at Step ${n}/14 · ${name}?`, { modal: true, detail: `${words}\n${typed[0]}` }, "Record",
      ]));
    });
  }

  test(`the answer tool records ${name} once when the person records it in the modal`, async (t) => {
    const { studies: [study] } = workspace(t, ["study"]);
    stub.state.warningChoice = "Record";
    const calls = recorder(t, pauseRead(step, name, n, words), recorded);
    await invokeAlone(ANSWER_TOOL, { study, pause_id: step, option_id: "adopt", read_sequence: 72 });
    assert.deepEqual(stub.callsOf("showWarningMessage").map(({ args }) => args), [
      [`Record your decision at Step ${n}/14 · ${name}?`, { modal: true, detail: `${words}\nI adopt this decision` }, "Record"],
    ]);
    const answers = calls.filter(({ args }) => args.slice(FIRST.length, FIRST.length + 2).join(" ") === "journey answer");
    assert.equal(answers.length, 1);
    assert.ok(answers[0].args.includes(`--pause=${step}`));
  });
}

const CHOICE = {
  ...WRITE_INPUT,
  question: "Which model do you choose?",
  option: "The linear model",
  question_id: "journey:model_choice",
  option_id: "linear",
  words: ["Yes, the linear model."],
};

for (const [how, call] of CALLERS) {
  test(`the write tool called ${how} for a human model choice sends nothing unless the person records it in the modal`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    for (const choice of [undefined, "Cancel"]) {
      stub.state.warningChoice = choice;
      const calls = recorder(t, keptAnswer("decide-success"));
      const text = await call(WRITE_TOOL, { ...CHOICE, study: studies[0] });
      assert.equal(calls.length, 0);
      assert.match(text, /^Nothing was sent to the CLI: the user did not confirm the Decision in the extension's dialog\./);
    }
    const modals = stub.callsOf("showWarningMessage");
    assert.equal(modals.length, 2);
    const [message, shown, button] = modals[0].args as [string, { modal: boolean; detail: string }, string];
    assert.equal(message, "Record this Decision as yours?");
    assert.equal(shown.modal, true);
    assert.match(shown.detail, /^Question id: "journey:model_choice"$/m);
    assert.match(shown.detail, /^Option: "The linear model"$/m);
    assert.equal(button, "Record");
  });

  test(`the write tool called ${how} for a human conclusion starts decide once after the person records it in the modal`, async (t) => {
    const { studies } = workspace(t, ["bike"]);
    stub.state.warningChoice = "Record";
    const calls = recorder(t, keptAnswer("decide-success"));
    await call(WRITE_TOOL, { ...CHOICE, question_id: "journey:conclusion", option_id: "adopt_model", study: studies[0] });
    assert.equal(calls.length, 1);
    assert.ok(calls[0].args.includes("--question-id=journey:conclusion"));
    assert.equal(stub.callsOf("showWarningMessage").length, 1);
  });
}

test("the write tool asks no modal for a proxy's model choice, which is not the person's", async (t) => {
  const { studies } = workspace(t, ["bike"]);
  const calls = recorder(t, keptAnswer("decide-success"));
  await invokeAlone(WRITE_TOOL, { ...CHOICE, author: "proxy", words: undefined, source: "the one-standard-error rule", study: studies[0] });
  assert.equal(calls.length, 1);
  assert.equal(stub.callsOf("showWarningMessage").length, 0);
});
