import assert from "node:assert/strict";
import { test } from "node:test";
import { exit, recorder } from "./recorder";
import { invokeAlone, workspace } from "./tools-harness";
import * as stub from "./vscode-stub";

const TOOL = "hypotrail_answer";
const opening = "You open the final test once, for the linear model and the criterion fixed in advance.";
const review = {
  id: "final_test", kind: "decision", automatic_review: true,
  position: { step_id: "final_test", n: 13, total: 14 },
  options: [{ id: "adopt", label: "I adopt this decision" }, { id: "change", label: "Change something" }],
  question: "The decision on the opening of the final test was made by the automatic mode, without your words.\n\nDo you adopt this decision?",
  value: { id: "open", words: [{ text: opening }] },
};
const read = (pause: Record<string, unknown>) => exit(0, JSON.stringify({
  ok: true, write_sequence: 8, steps: { list: [{ step: pause.id, name: "Final test" }] }, pause,
}));
const answered = { recorded: "Recorded · Final test", pause: null, then: null, panel_line: null, write_sequence: 10 };

test("the review of the automation's opening is recorded in the person's modal that says it opens nothing", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const calls = recorder(t, read(review), exit(0, JSON.stringify({ ok: true, ...answered })));
  stub.state.warningChoice = "Record";
  const words = ["I keep the opening."];
  const result = await invokeAlone(TOOL, { study, pause_id: "final_test", option_id: "adopt", read_sequence: 8, words });
  const shown = stub.callsOf("showWarningMessage").map(({ args }) => args);
  assert.deepEqual(shown.map((args) => args[0]), ["Record your Decision at Step 13/14 · Final test?"]);
  assert.match((shown[0][1] as { detail: string }).detail, /opens nothing\. The opening cannot be undone\./);
  assert.deepEqual(JSON.parse(result), answered);
  assert.equal(calls.length, 2);
  assert.ok(calls[1].args.includes("answer") && calls[1].args.includes(`--words=${words[0]}`));
});

test("a change of a default relays the steps that no longer apply and the offer to redo them", async (t) => {
  const { studies: [study] } = workspace(t, ["study"]);
  const pause = { ...review, id: "error_metric", position: { step_id: "error_metric", n: 5, total: 14 }, value: { id: "mae", words: [] },
    choice_options: [{ id: "rmse", label: "RMSE" }] };
  const selected = { ...pause, value: { id: "rmse", words: [{ text: "You measure the error with the RMSE." }] } };
  const gone = { steps: [{ step: "success_criterion", name: "Success criterion", decisions: ["d"], results: [] }],
    line: "After this change, these no longer apply: Success criterion.", redo: "Ask to continue." };
  recorder(t, read(pause), read(selected), exit(0, JSON.stringify({ ok: true, ...answered, no_longer_apply: gone })));
  const result = JSON.parse(await invokeAlone(TOOL, {
    study, pause_id: "error_metric", option_id: "adopt", value_id: "rmse", read_sequence: 8, words: ["Use the RMSE."],
  }));
  assert.deepEqual(result.no_longer_apply, gone);
});
