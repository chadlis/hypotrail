import { test } from "node:test";
import assert from "node:assert/strict";
import { modalAnswers } from "./modal-answers";

test("a scripted walk answers only the final test's and the person-only steps' modals, and fails on any other", () => {
  const answer = modalAnswers(undefined);
  assert.equal(answer("Open the final test once, for linear?", { modal: true }, "Open the final test"), undefined);
  assert.equal(modalAnswers("Open the final test")("Open the final test once, for ebm?", { modal: true }, "Open the final test"),
    "Open the final test");
  for (const step of ["12/14 · Model choice", "14/14 · Conclusion"]) {
    assert.equal(answer(`Record your Decision at Step ${step}?`, { modal: true, detail: "" }, "Record"), "Record");
  }
  for (const other of [
    ["Record your Decision at Step 4/14 · Split?", { modal: true }, "Record"],
    ["Record this Decision as yours?", { modal: true }, "Record"],
    ["Record your Decision at Step 12/14 · Model choice?", { modal: true }, "Record", "Cancel"],
    ["Open the final test once, for linear?", { modal: true }, "Record"],
  ]) {
    assert.throws(() => answer(...other), /An unexpected modal/);
  }
});
