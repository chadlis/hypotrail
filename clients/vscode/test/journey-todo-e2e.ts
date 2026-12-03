import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import * as stub from "./vscode-stub";
import { activate } from "../src/extension";
import { startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

// The Python suite supplies summaries returned by the real CLI on three synthetic Studies.
const { read, before, expected } = JSON.parse(readFileSync(0, "utf8"));

test("the Journey panel renders the real T19d producer's items", async (t) => {
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const status = success(keptObject("status-success"));
  const calls = before === null
    ? recorder(t, status, success(read))
    : recorder(t, status, success(before), status, success(read));
  await runCommand();
  const panel = panelOf();
  const chrome = await startChrome(t);
  assert.ok(chrome);
  const page = await livePage(t, chrome, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-block="progress"]')`);

  if (expected.kind === "since") {
    assert.equal(await page.evaluate(`Boolean(document.querySelector('[data-block="since"]'))`), false);
    panel.send({ v: 2, type: "refresh" });
    const fold = `document.querySelector('[data-block="since"] > summary')`;
    await until(page.evaluate, fold);
    assert.equal(await page.evaluate(`${fold}.textContent`), "Since your last visit1 change");
    await page.evaluate(`${fold}.click()`);
    const line = `document.querySelector('[data-digest] li')`;
    await until(page.evaluate, line);
    assert.equal(await page.evaluate(`${line}.getAttribute('data-group')`), expected.group);
    assert.equal(await page.evaluate(`${line}.querySelector('[data-chip]').textContent`), expected.chip);
    assert.equal(await page.evaluate(`${line}.querySelector('[data-digest-text]').textContent`), expected.text);
    assert.equal(await page.evaluate(`${line}.textContent`), `${expected.chip} ${expected.text}`);
    assert.ok(calls.at(-1)?.args.includes(`--since=${before.write_sequence}`));
  } else if (expected.kind === "execution") {
    const attempt = `document.querySelector('[data-anchor="todo:execution"]')`;
    await until(page.evaluate, attempt);
    assert.equal(await page.evaluate(`${attempt}.querySelector('b').textContent`), "Interrupted run · Models");
    await page.evaluate(`${attempt}.querySelector('summary').click()`);
    assert.equal(await page.evaluate(`${attempt}.querySelector('details > p').textContent`), expected.text);
    const copy = `${attempt}.querySelector('[data-copy-question]')`;
    assert.ok(await page.evaluate(`${copy}.checkVisibility()`));
    await page.evaluate(`${copy}.click()`);
    await until(page.evaluate, `document.querySelector('[data-copied]')`);
    const [written] = stub.callsOf("clipboard.writeText");
    const id = read.todo[0].runs[0].execution_id;
    assert.equal(String(written.args[0]).split("\n")[1], `About: execution ${id} (outcome unknown).`);
  } else {
    const reopened = `document.querySelector('[data-anchor="todo:reopened"]')`;
    await until(page.evaluate, reopened);
    assert.deepEqual(await page.evaluate(`[...${reopened}.querySelectorAll('p')].map((p) => p.textContent)`), expected.text);
  }
});
