import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { test } from "node:test";
import * as vm from "node:vm";
import { renderHtml } from "../src/journey/html";
import { openDocument, startChrome } from "./chrome";
import { learnPage } from "./journey-learn";
import { until } from "./journey-live";
import { keptState, renderState, twin } from "./parity-harness";
import { assertEndDifferences, observeEndDifferences } from "./parity-t29-accepted";

const CATALOG = JSON.parse(fs.readFileSync(path.join(__dirname, "../../../../src/hypotrail/ml/tabular/journey/texts.json"), "utf8")).data.panel;

// The panel's copy of one file, as the document loads it.
function copyOf(...files: string[]): Record<string, any> {
  const Hypotrail: Record<string, any> = { copy: {} };
  for (const file of files) vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../journey-media/copy", file), "utf8"), { Hypotrail });
  return JSON.parse(JSON.stringify(Hypotrail.copy, (_, value) => (typeof value === "function" ? undefined : value)));
}

const filled = (entry: string, values: Record<string, string>) => entry.replace(/\{(\w+)\}/g, (_, key) => values[key]);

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

test("the end's figures copy and its names of fits and measures are the Track catalog's, word for word", () => {
  assert.deepEqual(copyOf("figures.js").figures, CATALOG.figures);
  const names = copyOf("evidence.js").evidence;
  assert.deepEqual(Object.keys(names).sort(), ["fits", "measures", "reference"]);
  for (const key of Object.keys(names)) assert.deepEqual(names[key], CATALOG.evidence[key]);
});

test("the page copy the end and the read-only drawers draw is the Track catalog's, word for word", () => {
  const Hypotrail: Record<string, any> = { copy: {} };
  for (const file of ["page.js", "learn.js"]) {
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../journey-media/copy", file), "utf8"), { Hypotrail });
  }
  const page = Hypotrail.copy.page;
  const catalog = CATALOG.page;
  for (const key of ["claim", "after", "dataDrawerAtStep1", "anotherChartLater", "anotherChartFiled", "notGeneratedYet", "askInChat"]) {
    assert.equal(page[key], catalog[key], key);
  }
  assert.deepEqual({ ...page.drawers }, catalog.drawers);
  assert.equal(page.askQuestions.done, catalog.askQuestions.done);
  assert.deepEqual(JSON.parse(JSON.stringify(page.basis)), catalog.basis);
  assert.equal(page.conclusion("{basis}"), catalog.conclusion.template);
  const values = { steps: "14", own: "10", looks: "9" };
  const variants = catalog.journey.variants;
  assert.equal(page.journey("14", "10", "9", 1), filled(variants.with_looks_opened_once, values));
  assert.equal(page.journey("14", "10", "9", 0), filled(variants.with_looks_not_opened, values));
  assert.equal(page.journey("14", "10", "9", null), filled(variants.with_looks_without_openings, values));
  assert.equal(page.journey("14", "10", null, 1), filled(variants.without_looks_opened_once, values));
  assert.equal(page.journey("14", "10", null, 0), filled(variants.without_looks_not_opened, values));
  assert.equal(page.journey("14", "10", null, null), filled(variants.without_looks_without_openings, values));
  assert.equal(Hypotrail.copy.learn.handoffTitle, CATALOG.learn.handoffTitle);
  assert.equal(Hypotrail.copy.learn.exportButton, CATALOG.learn.exportButton);
});

test("the completed Study's end differs from the twin's only by its recorded product gaps, without the Azure ML lines", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const build = await renderState(t, address, keptState("18-done"));
  assert.ok(!build.some((record) => /Azure/.test(record.text)), "the end draws an Azure ML line (G-6)");
  const observed = observeEndDifferences(build, twin("15-done").current);
  assertEndDifferences({ "15-done current": observed });
  assert.throws(() => assertEndDifferences({ "15-done current": { differences: observed.differences.slice(1) } }), /15-done current/);
});

test("the completed Study's end draws the read's criterion words, Exposure timeline, interval level and what comes next", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const read: any = keptState("18-done");
  const page = await learnPage(t, address, read, { mount: false });
  await until(page.evaluate, `document.querySelector('[data-now="done"] [data-figure="dev-final-dots"] figcaption')`);
  const drawn = await page.evaluate(`(() => {
    const now = document.querySelector('[data-now="done"]');
    const line = now.querySelector('p.ht-crit');
    return {
      line: line && [...line.childNodes].map((node) => [node.nodeName.toLowerCase(), node.textContent]),
      marks: [...now.querySelectorAll('[data-ledger-mark]')].map((mark) => [mark.className, mark.style.getPropertyValue('--x')]),
      legend: [...now.querySelectorAll('[data-method-diagram="ledger"] .ht-legend span')].map((span) => span.textContent),
      title: now.querySelector('[data-figure="dev-final-dots"] figcaption').textContent,
      after: document.querySelector('[data-after-study]').textContent,
    };
  })()`);
  const final = read.claims.criterion.final;
  assert.deepEqual(drawn.line, [
    ["#text", `Your criterion, ${final.words.map((segment: any) => segment.text).join("")} (`], ["data", `${final.bound.text} mpg`],
    ["#text", " or better): "], ["b", "met"], ["#text", "; the linear model reaches "], ["data", `${final.value.text} mpg`], ["#text", "."],
  ]);
  // Each mark sits on its write, from the first write to the read's.
  const at = (sequence: number) => (((sequence - 1) / (read.write_sequence - 1)) * 100).toFixed(2);
  assert.deepEqual(drawn.marks, read.ledger.marks.map((mark: any) => [`ht-tl-mark ht-tl-${mark.kind}`, at(mark.write_sequence)]));
  assert.equal(read.ledger.marks.filter((mark: any) => mark.kind === "look").length, 9);
  assert.deepEqual(drawn.legend, ["a look at the target", "the final test opened", ` · write ${read.write_sequence} (Write sequence) = now`]);
  assert.ok(drawn.title.endsWith(`on one scale (bootstrap interval, ${read.claims.level.text})`), drawn.title);
  assert.equal(read.claims.level.text, "95%");
  assert.equal(drawn.after, read.after.text);
  assert.equal(read.after.handoff, null);
});

test("the read-only data drawer says where the card is at step 1, then reads the Data view, and offers no write", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const first = await learnPage(t, address, keptState("01-discover_data"), { mount: false });
  await first.evaluate(`document.querySelector('[data-drawer="data"] summary').click()`);
  await until(first.evaluate, `document.querySelector('[data-drawer="data"] [data-card-in-now]')`);
  assert.equal(await first.evaluate(`document.querySelector('[data-drawer="data"] [data-card-in-now]').textContent`),
    CATALOG.page.dataDrawerAtStep1);
  assert.equal(await first.evaluate(`document.querySelector('[data-drawer="data"]').dataset.stage`), "v2");

  const later = await learnPage(t, address, keptState("04-split-pause"), { mount: false });
  await later.evaluate(`document.querySelector('[data-drawer="data"] summary').click()`);
  await until(later.evaluate, `window.posted.some((message) => message.type === "load" && message.view === "data")`);
  assert.equal(await later.evaluate(`document.querySelector('[data-drawer="data"] [data-chart-after-split]').textContent`),
    CATALOG.page.anotherChartLater);
  assert.equal(await later.evaluate(`document.querySelector('[data-drawer="data"] [data-card-in-now]')`), null);
  await later.evaluate(`document.querySelector('[data-drawer="deliverables"] summary').click()`);
  await until(later.evaluate, `document.querySelector('[data-drawer="deliverables"] [data-not-generated]')`);
  assert.equal(await later.evaluate(`document.querySelector('[data-drawer="deliverables"] [data-not-generated]').textContent`),
    CATALOG.page.notGeneratedYet);
  assert.equal(await later.evaluate(`document.querySelectorAll('[data-block="tools"] [data-write]').length`), 0);
});
