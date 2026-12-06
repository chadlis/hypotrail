import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import * as vm from "node:vm";
import { startChrome } from "./chrome";
import { SCREENS, keptState, twin } from "./parity-harness";
import { activate } from "../src/extension";
import { learnPage } from "./journey-learn";
import { livePage, until } from "./journey-live";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

test("the What if drawer reads once and changing models redraws saved predictions locally", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = keptState("14-model_choice-pause");
  const page = await learnPage(t, address, study, { mount: false });
  const drawer = `document.querySelector('[data-drawer="whatif"]')`;
  assert.equal(await page.evaluate(`${drawer}?.open`), false);
  await page.evaluate(`${drawer}.querySelector('summary').click()`);
  await until(page.evaluate, `window.posted.some(message => message.type === "load" && message.view === "whatif")`);
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3] },
      { configuration: "linear", predicted: [2, 4] },
    ],
  } }]);
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), false);
  assert.equal(await page.evaluate(`${drawer}.querySelector('[data-no-evaluation]') !== null`), true);
  assert.equal(await page.evaluate(`${drawer}.querySelector('[data-model-selector]') === null`), true);
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3] },
      { configuration: "linear", predicted: [2, 4], comparison: {
        id: "comparison-linear", level: 0.95, mae: {point: 0, low: 0, high: 0.5},
        difference: {point: -1, low: -1, high: -0.5},
      }, by_feature: [{column: "weight", groups: [{value: "1800", n: 2, mean_residual: 0, mae: 0},
        {value: "2400", n: 1, small_cell: true}]}] },
    ],
  } }]);
  await until(page.evaluate, `${drawer}?.querySelector('[data-paired-mae]')`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-paired-mae]').textContent`), /Paired difference of MAE/);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-grouped-residuals]').textContent`), /weight.*1800/);
  // A small group draws its label with the catalog's small-cell word (#584: it used to stop the drawer).
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("could not be read")`), false);
  assert.ok(await page.evaluate(`${drawer}.querySelector('[data-bias="weight"] [data-small="true"] text')`));
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), false);
  await page.evaluate(`${drawer}.querySelector('input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-replay-summary]').textContent.includes("1.00")`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-paired-mae]')?.textContent`), /Paired difference of MAE/);
  await page.evaluate(`${drawer}.querySelector('input[value="0"]').click()`);
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3],
        by_feature: [{column: "weight", groups: [{value: "1750", n: 2, mean_residual: 0, mae: 1}]}] },
      { configuration: "linear", predicted: [2, 4], comparison: { id: "comparison-linear" },
        draft: { proposable: true, restatement: "Adopt the linear model.", rationale: "The development comparison.",
          note: "Draft only: nothing was recorded. Proposing creates a proposal, not a decision." } },
    ],
  } }]);
  await until(page.evaluate, `${drawer}?.querySelector('[data-draft-restatement]')`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-draft-restatement]').textContent`), /Adopt the linear model/);
  assert.ok(await page.evaluate(`${drawer}.querySelector('[data-ask-direct="true"]')`));
  assert.ok(await page.evaluate(`${drawer}.querySelector('.ht-boxplot')`));
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), true);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-experiment]').textContent`), /Computed from saved predictions/);
  // The companion's media/css/whatif.css lays out the banner and the model selector as flexible rows.
  for (const selector of [".ht-wi-banner", ".ht-wi-models"]) {
    assert.equal(await page.evaluate(`getComputedStyle(${drawer}.querySelector('${selector}')).display`), "flex", selector);
  }
  assert.equal(await page.evaluate(`getComputedStyle(${drawer}.querySelector('.ht-wi-icon')).fontWeight`), "600");
  const count = await page.evaluate("window.posted.length");
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-replay-summary]').textContent`), /0\.00/);
  await page.evaluate(`${drawer}.querySelector('input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-replay-summary]').textContent.includes("1.00")`);
  assert.equal(await page.evaluate("window.posted.length"), count);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-grouped-residuals]').textContent`), /1750/);
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), false);
});

test("a refused What if read can be retried inside the open drawer", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = keptState("14-model_choice-pause");
  const page = await learnPage(t, address, study, { mount: false });
  await page.evaluate(`document.querySelector('[data-drawer=whatif] summary').click()`);
  const requests = `window.posted.filter(message => message.type === "load" && message.view === "whatif").length`;
  await until(page.evaluate, `${requests} === 1`);
  await page.deliver([{ v: 2, type: "load_error", view: "whatif", message: "The What if? data could not be read.", detail: "" }]);
  await page.evaluate(`document.querySelector('[data-retry-whatif]').click()`);
  await until(page.evaluate, `${requests} === 2`);
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4],
    models: [
      { configuration: "linear", predicted: [2, 4], comparison: { id: "comparison-linear" } },
      { configuration: "ridge_nested_cv", predicted: [3, 4], comparison: { id: "comparison-ridge" } },
    ],
  } }]);
  await until(page.evaluate, `document.querySelector('[data-drawer=whatif] [data-replay-summary]')`);
  assert.equal(await page.evaluate(`document.querySelector('[data-retry-whatif]') === null`), true);
  assert.match(await page.evaluate(`document.querySelector('[data-model-selector]').textContent`), /ridge variant/);
});

test("the What if drawer is listed exactly on the twin's documents that list it", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const listed = new Map<string, boolean>();
  for (const { id, state, review } of SCREENS) {
    const { current, review: reviewed } = twin(id);
    const views: [string, { values: Record<string, string> }[]][] = [[state, current]];
    if (review) views.push([review, reviewed]);
    for (const [name, records] of views) {
      const expected = records.some((record) => record.values["data-anchor"] === "tools:whatif");
      assert.equal(listed.get(name) ?? expected, expected, name);
      listed.set(name, expected);
    }
  }
  for (const [state, expected] of listed) {
    const page = await learnPage(t, address, keptState(state), { mount: false });
    assert.equal(await page.evaluate(`document.querySelector('[data-drawer="whatif"]') !== null`), expected, state);
  }
});

test("both pinned What if surfaces after the Comparisons show the registered comparison regions", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const references = path.join(__dirname, "../../../../tests/fixtures/parity/reference-en");
  const regions = ["data-no-evaluation", "data-model-selector", "data-errors", "data-delta-sentence", "data-bootstrap", "data-residuals"];
  for (const state of ["14-model_choice-pause", "18-done"]) {
    const { elements }: { elements: { data: string[] }[] } =
      JSON.parse(fs.readFileSync(path.join(references, `${state}@whatif.json`), "utf8"));
    const expected = regions.map((attribute) => elements.some((record) => record.data.includes(attribute)));
    const read = keptState(state);
    const page = await learnPage(t, address, read, { mount: false });
    const drawer = '[data-drawer="whatif"]';
    await page.evaluate(`document.querySelector('${drawer} summary').click()`);
    await until(page.evaluate, `window.posted.some(message => message.type === 'load' && message.view === 'whatif')`);
    const comparison = { id: "synthetic-development-comparison", replicates: 20, level: 0.95,
      mae: { point: 1, low: 0.5, high: 1.5 }, difference: { point: -1, low: -1.5, high: -0.5 } };
    await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: read.write_sequence, model: {
      partition: "dev", unit: "mpg", observed: [2, 4],
      models: [{ configuration: "linear", predicted: [1, 3], comparison }, { configuration: "mean_baseline", predicted: [3, 3] }],
    } }]);
    const actual = await page.evaluate(
      `(${JSON.stringify(regions)}).map((attribute) => Boolean(document.querySelector('${drawer} [' + attribute + ']')))`,
    );
    // These compare stage-dependent DOM regions. The supplied synthetic Development values are different from the archived values.
    assert.deepEqual(actual, expected, state);
  }
});

test("the open drawer reads the What if part through the host, and changing models starts no process", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const journey = keptState("14-model_choice-pause");
  const comparison = { id: "comparison-linear", replicates: 20, level: 0.95,
    mae: { point: 1, low: 0.5, high: 1.5 }, difference: { point: -1, low: -1.5, high: -0.5 } };
  const calls = recorder(t, success(keptObject("status-success")), success(journey), success({
    ok: true, write_sequence: journey.write_sequence, schema_version: "journey/1", language: "en",
    whatif: { partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 2] },
      { configuration: "linear", predicted: [1, 3], comparison },
    ] },
  }));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 600, 900);
  const drawer = `document.querySelector('[data-drawer="whatif"]')`;
  await until(page.evaluate, `${drawer}?.querySelector('summary')`);
  await page.evaluate(`${drawer}.querySelector('summary').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-replay-summary]')`);
  const reads = calls.filter(({ args }) => args.includes(`--study=${study}`) && args.includes("--part=whatif"));
  assert.equal(reads.length, 1);
  const shown = `${drawer}.querySelector('[data-replay-summary]').getAttribute('data-residuals')`;
  assert.equal(await page.evaluate(shown), "linear");
  const started = calls.length;
  await page.evaluate(`${drawer}.querySelector('input[value="1"]').click()`);
  await until(page.evaluate, `${shown} === "mean_baseline"`);
  await new Promise((resolve) => setTimeout(resolve, 200));
  assert.equal(calls.length, started);
});

test("the What if copy is the Track catalog's panel.whatif, word for word", () => {
  const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, "../../../../src/hypotrail/ml/tabular/journey/texts.json"), "utf8"));
  const Hypotrail: Record<string, any> = { copy: {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../journey-media/copy/whatif.js"), "utf8"), { Hypotrail });
  assert.deepEqual(JSON.parse(JSON.stringify(Hypotrail.copy.whatif)), catalog.data.panel.whatif);
});

test("the open drawer names the models with the catalog's fits, as the twin's What if surface does", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const state = "14-model_choice-pause";
  const { elements }: { elements: { tag: string; classes: string[]; data: string[]; text: string }[] } = JSON.parse(fs.readFileSync(
    path.join(__dirname, "../../../../tests/fixtures/parity/reference-en", `${state}@whatif.json`), "utf8"));
  const start = elements.findIndex((record) => record.data.includes("data-model-selector"));
  const expected = elements.slice(start + 1).filter((record) => record.tag === "label").slice(0, 4).map((record) => record.text);
  const read = keptState(state);
  const page = await learnPage(t, address, read, { mount: false });
  await page.evaluate(`document.querySelector('[data-drawer="whatif"] summary').click()`);
  await until(page.evaluate, `window.posted.some(message => message.type === 'load' && message.view === 'whatif')`);
  const comparison = { id: "synthetic-development-comparison" };
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: read.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: ["mean_baseline", "linear", "ridge_nested_cv", "ebm"]
      .map((configuration) => ({ configuration, predicted: [3, 3], comparison })),
  } }]);
  await until(page.evaluate, `document.querySelector('[data-drawer="whatif"] [data-model-selector]')`);
  const labels = await page.evaluate(`[...document.querySelectorAll('[data-drawer="whatif"] [data-model-selector] label')].map((label) => label.textContent)`);
  assert.deepEqual(labels, expected);
});
