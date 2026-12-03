import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { test } from "node:test";
import { type Outcome } from "../src/bridge";
import { journeyReceiver, type JourneyOptions } from "../src/journey/controller";
import { type PanelMessage } from "../src/journey/protocol";
import { renderHtml } from "../src/journey/html";
import { openDocument, startChrome } from "./chrome";

const study: Outcome = {
  outcome: "success",
  object: { ok: true, schema_version: "journey/1", write_sequence: 8, steps: { list: [{ step: "split", state: "done" }] } },
};

test("the reviewer host refuses all three forged panel writers", async () => {
  const messages: PanelMessage[] = [];
  let writes = 0;
  const receiver = journeyReceiver(study, async () => study, (message) => messages.push(message), {
    reviewer: true,
    write: async () => {
      writes += 1;
      return study;
    },
  } as JourneyOptions);
  receiver({ v: 2, type: "ready" });
  assert.equal(messages[0].reviewer, true);
  for (const op of ["W4", "W5", "W7"]) {
    receiver({ v: 2, type: "run_panel_write", op, revision: 8 });
    await setImmediate();
  }
  assert.equal(writes, 0);
  assert.equal(messages.filter(({ type, kind }) => type === "outcome" && kind === "refused").length, 3);
});

test("the Study switch asks the host to choose a Study without accepting a path from the webview", async () => {
  const messages: PanelMessage[] = [];
  let switches = 0;
  const receiver = journeyReceiver(study, async () => study, (message) => messages.push(message), {
    reviewer: true,
    switchStudy: async () => { switches += 1; },
  });
  receiver({ v: 2, type: "ready" });
  assert.equal(messages[0].canSwitch, true);
  receiver({ v: 2, type: "switch_study", study: "/a/forged/path" });
  receiver({ v: 2, type: "switch_study" });
  await setImmediate();
  assert.equal(switches, 1);
});

test("the reviewer webview removes every writer and does not send write messages", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const page = await openDocument(t, address, renderHtml(), 1100, 900, `
    window.posted = [];
    window.acquireVsCodeApi = () => ({postMessage: (message) => window.posted.push(message), getState: () => undefined, setState() {}});
  `);
  const evaluate = async (expression: string): Promise<unknown> => {
    const result = await page.send("Runtime.evaluate", { expression, returnByValue: true });
    assert.equal(result.exceptionDetails, undefined, expression);
    return result.result.value;
  };
  await evaluate(`
    Hypotrail.register("export-probe", { stage: "v0", render: (snapshot, ctx) =>
      ctx.el("button", { "data-write": "export", text: "Export probe" }) });
    window.dispatchEvent(new MessageEvent("message", { data: { v: 2, type: "init", stage: "v3",
      reviewer: true, canSwitch: true, learningLayer: true, chatInsert: false, task: "regression" } }));
    window.dispatchEvent(new MessageEvent("message", { data: { v: 2, type: "snapshot", revision: 8,
      model: ${JSON.stringify({ ...study.object, study: "/workspace/selected-study" })} } }));
  `);
  assert.equal(await evaluate('document.querySelectorAll("[data-write]").length'), 0);
  for (const op of ["W4", "W5", "W7"]) {
    assert.equal(await evaluate(`Hypotrail.send({type: "run_panel_write", op: "${op}", revision: 8})`), false);
  }
  assert.equal(await evaluate('window.posted.filter(message => message.type === "run_panel_write").length'), 0);
  assert.equal(await evaluate(`document.querySelector('[data-study-name]').tagName`), "SPAN");
  assert.equal(await evaluate(`document.querySelector('[data-study-name]').textContent`), "selected-study");
  await evaluate(`document.querySelector("[data-more]").click()`);
  assert.equal(await evaluate(`document.querySelector('[data-more-menu] [data-switch-study][data-focus-id="more:switch"]')?.textContent`),
    "Change study: selected-study ▾");
  await evaluate(`document.querySelector('[data-more-menu] [data-switch-study]').click()`);
  assert.deepEqual(await evaluate(`window.posted.filter(message => message.type === "switch_study")`),
    [{ v: 2, type: "switch_study" }]);
  await evaluate(`document.querySelector("[data-how]").click()`);
  assert.deepEqual(await evaluate(`[...document.querySelectorAll(".ht-modal p")].map(node => node.textContent)`),
    await evaluate(`Hypotrail.copy.page.howIntro("v1", "v2", "v3")`));
});
