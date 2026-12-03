import assert from "node:assert/strict";
import { test } from "node:test";
import { renderHtml } from "../src/journey/html";
import { openDocument, startChrome } from "./chrome";

test("the Journey path shows delegation and each condition in the person's words", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const page = await openDocument(t, address, renderHtml(), 1100, 900, `
    window.acquireVsCodeApi = () => ({postMessage() {}, getState: () => undefined, setState() {}});
  `);
  const text = ["Confirm the availability date.", "Keep the original reporting cutoff."];
  const model = {
    schema_version: "journey/1", write_sequence: 8,
    steps: { list: [{ step: "prediction_time", name: "Prediction moment",
      decision: { basis: "delegated" }, holds: text.map((words, index) => ({ declared_deviation_id: `condition-${index}`, text: words })) }] },
  };
  const result = await page.send("Runtime.evaluate", {
    expression: `
      const receive = (data) => window.dispatchEvent(new MessageEvent("message", { data: { v: 2, ...data } }));
      receive({type: "init", stage: "v3", reviewer: false, learningLayer: true, chatInsert: false, task: "regression"});
      receive({type: "snapshot", revision: 8, model: ${JSON.stringify(model)}});
      [...document.querySelectorAll('[data-block="path"] [data-basis], [data-block="path"] [data-condition] span, [data-block="path"] blockquote')]
        .map(node => node.textContent);
    `, returnByValue: true,
  });
  assert.equal(result.exceptionDetails, undefined);
  assert.deepEqual(result.result.value, ["delegated", "your condition on hold", text[0], "your condition on hold", text[1]]);
});
