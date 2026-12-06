// The owner's decisions on #589 of 2026-12-05 (row G-38 of docs/parity/table.md), in the real panel document:
// point 3, the chat's planned work in the header while it runs; point 4, "The chat waits for" before block 2;
// point 5, a chart's hover bar zooms it; point 7, facts that run on with ";" as a bulleted list.
import { test } from "node:test";
import assert from "node:assert/strict";
import { activate } from "../src/extension";
import { showAdvanceProgress } from "../src/panel";
import { hasChrome, startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { keptState } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

test("the header shows the chat's planned work while it runs, and Now puts the chat's question before block 2", async (t) => {
  assert.ok(hasChrome(t, "The #589 panel check"));
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 600, 900);
  await until(page.evaluate, `document.querySelector('[data-block="establish"]')`);

  // Point 4: the chat's question, then block 2.
  assert.deepEqual(await page.evaluate(`[...document.querySelectorAll('.sc-now > .sc-ask, .sc-now > [data-block]')].map((node) => node.dataset.block || 'ask')`),
    ["picture", "ask", "establish", "answer", "limit"]);

  // Point 7: the split caption announces its two facts with a colon; they are a list, in the same words.
  assert.deepEqual(await page.evaluate(`(() => {
    const list = [...document.querySelectorAll('[data-listed]')].find((node) => node.textContent.startsWith('Set rows aside before any look:'));
    return list ? [list.querySelector('.ht-listlead').textContent, ...[...list.querySelectorAll('li')].map((li) => li.textContent)] : null;
  })()`), ["Set rows aside before any look:", "40 sealed rows for the end", "the 400 others, cut into blocks, serve to compare."]);

  // Point 3: command n of N while the chat's work runs, then nothing.
  assert.equal(await page.evaluate(`document.querySelector('[data-running]')`), null);
  showAdvanceProgress(study, { index: 2, total: 3, step: "split", stepN: 4, stepsTotal: 14, stepName: "Split", command: "run ml --config=linear" });
  await until(page.evaluate, `document.querySelector('[data-running="2/3"]')`);
  assert.equal(await page.evaluate(`document.querySelector('[data-running] .ht-run-head').textContent`), "Computing, started from the chat. Step 4/14 · Split");
  assert.equal(await page.evaluate(`document.querySelector('[data-running] .ht-run-line').textContent`), "Command 2 of 3: run ml --config=linear");
  assert.deepEqual(await page.evaluate(`[document.querySelector('[data-running] progress').value, document.querySelector('[data-running] progress').max]`), [1, 3]);
  showAdvanceProgress(`${study}/other`, null);
  await new Promise((resolve) => setTimeout(resolve, 200));
  assert.ok(await page.evaluate(`document.querySelector('[data-running]') !== null`), "another Study's end leaves this one shown");
  showAdvanceProgress(study, null);
  await until(page.evaluate, `document.querySelector('[data-running]') === null`);
});

test("a chart's hover bar zooms it in place and Reset gives back its own size", async (t) => {
  assert.ok(hasChrome(t, "The #589 zoom check"));
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  recorder(t, success(keptObject("status-success")), success(keptState("04-split-pause")));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 600, 900);
  await until(page.evaluate, `document.querySelector('svg.sc-svg')`);
  const chart = `document.querySelector('svg.sc-svg')`;
  const width = await page.evaluate(`${chart}.getAttribute('width')`) as string;
  // At rest nothing is added to the page.
  assert.equal(await page.evaluate(`document.querySelector('.ht-chartbar')`), null);
  await page.evaluate(`${chart}.dispatchEvent(new PointerEvent('pointerover', { bubbles: true }))`);
  await until(page.evaluate, `document.querySelector('.ht-chartbar') && !document.querySelector('.ht-chartbar').hidden`);
  await page.evaluate(`(() => { const input = document.querySelector('.ht-chartbar input'); input.value = '200'; input.dispatchEvent(new Event('input')); })()`);
  assert.equal(await page.evaluate(`${chart}.getAttribute('width')`), String(Number(width) * 2));
  assert.equal(await page.evaluate(`document.querySelector('.ht-chartbar output').textContent`), "200%");
  await page.evaluate(`document.querySelector('.ht-chartbar button').click()`);
  assert.equal(await page.evaluate(`${chart}.getAttribute('width')`), width);
  // When the pointer leaves the chart, the bar is no longer drawn.
  await page.evaluate(`(() => { document.activeElement && document.activeElement.blur(); ${chart}.dispatchEvent(new PointerEvent('pointerout', { bubbles: true, relatedTarget: document.body })); })()`);
  await until(page.evaluate, `getComputedStyle(document.querySelector('.ht-chartbar')).display === 'none'`);
});
