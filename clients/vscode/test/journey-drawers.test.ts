import assert from "node:assert/strict";
import { test } from "node:test";
import { renderHtml } from "../src/journey/html";
import { openDocument, startChrome } from "./chrome";

test("the end's Tools drawer shows delivery state and opens only a locatable file", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const page = await openDocument(t, address, renderHtml(), 1100, 900, `
    window.posted = [];
    window.acquireVsCodeApi = () => ({postMessage(message) { window.posted.push(message); }, getState: () => undefined, setState() {}});
  `);
  const model = {
    schema_version: "journey/1", write_sequence: 8, steps: { current: null, total: 14, list: [] },
    deliverables: [
      { name: "lesson", status: "current", completed_sequence: 8, locator: "a".repeat(64), files: [{ name: "lesson\t{path}.html" }] },
      { name: "handoff", status: "stale", stale_since_sequence: 5, files: [{ name: "handoff.md" }] },
    ],
  };
  const opened = await page.send("Runtime.evaluate", {
    expression: `
      const receive = (data) => window.dispatchEvent(new MessageEvent("message", { data: { v: 2, ...data } }));
      receive({type: "init", stage: "v3", reviewer: false, learningLayer: true, chatInsert: false, task: "regression"});
      receive({type: "snapshot", revision: 8, model: ${JSON.stringify(model)}});
      const drawer = () => document.querySelector('[data-block="tools"] [data-drawer="deliverables"]');
      drawer().querySelector('summary').click();
    `, returnByValue: true,
  });
  assert.equal(opened.exceptionDetails, undefined);
  const result = await page.send("Runtime.evaluate", {
    expression: `
      const buttons = drawer().querySelectorAll('button');
      buttons[0].click();
      ({ count: buttons.length, title: drawer().querySelector('summary').textContent,
        status: [...drawer().querySelectorAll('p')].map(node => node.textContent),
        messages: window.posted.filter(message => message.type === "open_delivery") });
    `, returnByValue: true,
  });
  assert.equal(result.exceptionDetails, undefined);
  assert.deepEqual(result.result.value, {
    count: 1, title: "Deliverables", status: [
      "lesson\t{path}.html", "up to date", "Ask for it in the chat.", "handoff.md", "out of date since write 5", "Ask for it in the chat.",
    ],
    messages: [{ v: 2, type: "open_delivery", receipt: "a".repeat(64), fileName: "lesson\t{path}.html" }],
  });
  const empty = await page.send("Runtime.evaluate", {
    expression: `
      receive({type: "snapshot", revision: 9, model: {...${JSON.stringify(model)}, write_sequence: 9, deliverables: [],
        deliverables_empty: "Not generated yet: the study produces them later in the journey."}});
      drawer().textContent;
    `, returnByValue: true,
  });
  assert.equal(empty.exceptionDetails, undefined);
  assert.match(String(empty.result.value), /Not generated yet: the study produces them later in the journey\./);
});
