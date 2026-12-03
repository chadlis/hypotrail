import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { test } from "node:test";
import { journeyReceiver, type JourneyOptions } from "../src/journey/controller";
import { type PanelMessage } from "../src/journey/protocol";
import { type Outcome } from "../src/bridge";
import { renderHtml } from "../src/journey/html";
import { openDocument, startChrome } from "./chrome";

const study: Outcome = {
  outcome: "success",
  object: { ok: true, schema_version: "journey/1", write_sequence: 8, steps: { list: [{ step: "split", state: "done" }] } },
};

for (const op of ["W4", "W5", "W7"]) {
  test(`the panel routes ${op} with the shown Write sequence and relays the CLI refusal unchanged`, async () => {
    const calls: unknown[] = [];
    const messages: PanelMessage[] = [];
    const text = "the Study was written to after the write sequence read (7): it is at 8; nothing was written (read it again)";
    const options = {
      study: "/workspace/study",
      write: async (operation: string, revision: number): Promise<Outcome> => {
        calls.push([operation, revision]);
        return { outcome: "refusal", exit_code: 6, error: { code: "STUDY_CHANGED", message: text, stage: "sequence", details: {} } };
      },
    } as JourneyOptions;
    const receiver = journeyReceiver(study, async () => study, (message) => messages.push(message), options);
    receiver({ v: 2, type: "run_panel_write", op, revision: 7 });
    await setImmediate();
    assert.deepEqual(calls, [[op, 7]]);
    const outcome = messages.find((message) => message.type === "outcome");
    assert.equal(outcome?.op, op);
    assert.equal(outcome?.kind, "refused");
    assert.equal((outcome?.refusal as { engineMessage?: string } | undefined)?.engineMessage, text);
  });
}

test("a reopened split preserves the CLI's stale chart refusal", async () => {
  const reopened: Outcome = {
    outcome: "success",
    object: { ...study.object, write_sequence: 10, steps: { list: [{ step: "split", state: "current" }] } },
  };
  const writes: number[] = [];
  const messages: PanelMessage[] = [];
  const text = "the Study was written to after the write sequence read (8): it is at 10; nothing was written (read it again)";
  const receive = journeyReceiver(study, async () => reopened, (message) => messages.push(message), {
    write: async (_, revision) => {
      writes.push(revision);
      return { outcome: "refusal", exit_code: 6, error: { code: "STUDY_CHANGED", message: text, stage: "sequence", details: {} } };
    },
  });
  await receive.refresh();
  receive({ v: 2, type: "run_panel_write", op: "W4", revision: 10 });
  await setImmediate();
  assert.deepEqual(writes, []);
  assert.equal((messages.find(({ type }) => type === "outcome")?.refusal as { code: string }).code, "CHART_BEFORE_SPLIT");
  receive({ v: 2, type: "run_panel_write", op: "W4", revision: 12 });
  await setImmediate();
  assert.deepEqual(writes, [], "the panel has never shown Write sequence 12");
  messages.length = 0;
  receive({ v: 2, type: "run_panel_write", op: "W4", revision: 8 });
  await setImmediate();
  assert.deepEqual(writes, [8]);
  const refusal = messages.find(({ type }) => type === "outcome")?.refusal as { code: string; engineMessage: string };
  assert.equal(refusal.code, "STUDY_CHANGED");
  assert.equal(refusal.engineMessage, text);
});

test("the webview puts the chart and deliveries in their tools and shows each result once", async (t) => {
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
    const receive = (data) => window.dispatchEvent(new MessageEvent("message", { data: { v: 2, ...data } }));
    receive({ type: "init", stage: "v3", reviewer: false, writesAvailable: true, learningLayer: true, chatInsert: false, task: "regression" });
    receive({ type: "snapshot", revision: 8, model: ${JSON.stringify(study.object)} });
    document.querySelector('[data-anchor="tools:data"] summary').click();
  `);
  assert.equal(await evaluate(`document.querySelector('[data-anchor="tools:data"] [data-write="W4"]').textContent`), "Run another chart");
  await evaluate(`document.querySelector('[data-anchor="tools:deliverables"] summary').click()`);
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('[data-anchor="tools:deliverables"] [data-write]')].map(button => button.textContent)`),
    ["Regenerate", "Export the handoff pack"]);
  await evaluate(`
    document.querySelector('[data-write="W5"]').click();
    receive({ type: "outcome", op: "W5", target: "W5", kind: "ok" });
  `);
  assert.deepEqual(await evaluate(`window.posted.filter(message => message.type === "run_panel_write")`),
    [{ v: 2, type: "run_panel_write", op: "W5", revision: 8 }]);
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('[data-outcome][data-op="W5"]')].map(node => node.textContent)`),
    ["Regenerated the lesson."]);
});
