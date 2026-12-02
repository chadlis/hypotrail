import { test } from "node:test";
import assert from "node:assert/strict";
import { recorder } from "./recorder";
import { CALLERS, keptAnswer, workspace, WRITE_INPUT, WRITE_TOOL } from "./tools-harness";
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
