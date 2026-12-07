import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import * as vm from "node:vm";
import { startChrome } from "./chrome";
import {
  KEPT_READS, SCREENS, excluding, hasClass, keptState, splitNumbers, tag, twin, value, type DomRecord, type Span,
} from "./parity-harness";
import { assertWhatifDifferences, observeT29Differences, whatifViews, type ObservedView } from "./parity-t29-accepted";
import { activate } from "../src/extension";
import { learnPage, project } from "./journey-learn";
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
        {value: "2400", n: 1, small_cell: true}]}], scatter: { n_rows: 2, n_shown: 2, points: [] }, largest: [] },
    ],
    residuals_by: { column: "model_year", groups: [{ value: "70", n_rows: 40, small_count: false,
      models: { linear: { mean_residual: 0 }, mean_baseline: { mean_residual: 0 } } }, { value: "71", n_rows: 2, small_count: true }] },
  } }]);
  await until(page.evaluate, `${drawer}?.querySelector('[data-errors] [data-delta-sentence]')`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-errors]').textContent`), /Paired difference of MAE/);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-figure="residual-by-feature"]').textContent`), /weight.*1800/);
  // A small group draws its label with the catalog's small-cell word (#584: it used to stop the drawer).
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("could not be read")`), false);
  assert.ok(await page.evaluate(`${drawer}.querySelector('[data-bias="model_year"] [data-small="true"] text')`));
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), false);
  await page.evaluate(`${drawer}.querySelector('[data-model-selector] input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-residuals]').textContent.includes("1.00")`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-errors]')?.textContent`), /Paired difference of MAE/);
  await page.evaluate(`${drawer}.querySelector('[data-model-selector] input[value="0"]').click()`);
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3] },
      { configuration: "linear", predicted: [2, 4], comparison: { id: "comparison-linear" },
        draft: { proposable: true, restatement: "Adopt the linear model.", rationale: "The development comparison.",
          note: "Draft only: nothing was recorded. Proposing creates a proposal, not a decision." } },
    ],
    residuals_by: { column: "model_year", groups: [{ value: "1975", n_rows: 40, small_count: false,
      models: { linear: { mean_residual: 0 }, mean_baseline: { mean_residual: 1 } } }] },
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
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-residuals]').textContent`), /0\.00/);
  await page.evaluate(`${drawer}.querySelector('[data-model-selector] input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-residuals]').textContent.includes("1.00")`);
  assert.equal(await page.evaluate("window.posted.length"), count);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-bias="model_year"]').textContent`), /1975.*\+1\.00 mpg/);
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
  await until(page.evaluate, `document.querySelector('[data-drawer=whatif] [data-residuals]')`);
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
  await until(page.evaluate, `${drawer}.querySelector('[data-residuals]')`);
  const reads = calls.filter(({ args }) => args.includes(`--study=${study}`) && args.includes("--part=whatif"));
  assert.equal(reads.length, 1);
  const shown = `${drawer}.querySelector('[data-residuals]').getAttribute('data-residuals')`;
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

test("the residual explorer redraws the chosen configuration locally and shows no value for a group under 30 rows", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = keptState("14-model_choice-pause");
  const page = await learnPage(t, address, study, { mount: false });
  const drawer = `document.querySelector('[data-drawer="whatif"]')`;
  await page.evaluate(`${drawer}.querySelector('summary').click()`);
  await until(page.evaluate, `window.posted.some(message => message.type === "load" && message.view === "whatif")`);
  const explored = (predicted: number[], mean: number) => ({
    predicted, scatter: { n_rows: 2, n_shown: 2, points: predicted.map((prediction, index) => ({ prediction, observed: [2, 4][index] })) },
    by_feature: [{ column: "weight", binned: true, groups: [{ value: "(1500, 1800]", n: 40, mean_residual: mean, mae: 1 },
      { value: "(1800, 2400]", n: 3, small_cell: true }] }],
    largest: [{ row_key: "row-7", observed: 4, prediction: predicted[1], residual: 4 - predicted[1], values: { weight: "1900" } }],
  });
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3] },
      { configuration: "linear", comparison: { id: "comparison-linear" }, ...explored([2, 3], 0.5) },
      { configuration: "ridge_nested_cv", comparison: { id: "comparison-ridge" }, ...explored([1, 3.5], -0.25) },
    ],
  } }]);
  await until(page.evaluate, `${drawer}.querySelector('[data-residuals]')`);
  const labels = `[...${drawer}.querySelectorAll('[data-tab-configuration] label')].map((label) => label.textContent)`;
  assert.deepEqual(await page.evaluate(labels), ["Linear model", "Ridge variant"]);
  const rows = `[...${drawer}.querySelectorAll('[data-figure="residual-by-feature"] [data-dot-row]')]`;
  // The group under the small-count bound keeps its label, with no point and no value.
  assert.deepEqual(await page.evaluate(`${rows}.map((row) => [row.querySelector('.ht-lab').textContent,
    row.querySelector('.ht-pt') !== null, row.querySelector('.ht-val').textContent])`),
  [["(1500, 1800]", true, "+0.50 mpg"], ["(1800, 2400]", false, ""]]);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-largest]').textContent`), /linear model.*row-7.*4\.00.*3\.00.*\+1\.00.*1900/);
  const count = await page.evaluate("window.posted.length");
  await page.evaluate(`${drawer}.querySelector('[data-tab-configuration] input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-figure="observed-predicted"]').getAttribute('data-model') === "ridge_nested_cv"`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-figure="residual-by-feature"]').textContent`), /ridge variant.*-0\.25 mpg/);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-largest]').textContent`), /ridge variant.*\+0\.50/);
  // The sandbox keeps the model it shows, and no read or process starts.
  assert.equal(await page.evaluate(`${drawer}.querySelector('[data-residuals]').getAttribute('data-residuals')`), "linear");
  assert.equal(await page.evaluate("window.posted.length"), count);
});

test("the residual explorer shows the binned columns before the categories, each in the read's order", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = keptState("14-model_choice-pause");
  const page = await learnPage(t, address, study, { mount: false });
  const drawer = `document.querySelector('[data-drawer="whatif"]')`;
  await page.evaluate(`${drawer}.querySelector('summary').click()`);
  await until(page.evaluate, `window.posted.some(message => message.type === "load" && message.view === "whatif")`);
  const feature = (column: string, binned: boolean) => ({ column, binned, groups: [{ value: "a", n: 40, mean_residual: 1, mae: 1 },
    { value: "b", n: 40, mean_residual: -1, mae: 1 }] });
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3] },
      { configuration: "linear", comparison: { id: "comparison-linear" }, predicted: [2, 3],
        scatter: { n_rows: 2, n_shown: 2, points: [] }, largest: [],
        by_feature: [feature("cylinders", false), feature("displacement", true), feature("origin", false), feature("weight", true)] },
    ],
  } }]);
  await until(page.evaluate, `${drawer}.querySelector('[data-figure="residual-by-feature"]')`);
  assert.deepEqual(await page.evaluate(`[...${drawer}.querySelectorAll('[data-figure="residual-by-feature"]')]
    .map((figure) => figure.getAttribute('data-column'))`), ["displacement", "weight", "cylinders", "origin"]);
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

// The open drawer's body against the twin's What if view, from the residual explorer's heading to its notion card (the twin's
// view also has the editor tab's own heading, and the page's live region after it). The parts each side draws from its own rows
// are cut from both lists: the points, bars and axes of each chart, and its values table. What remains is compared element by
// element, with the figures the walk's rows decide left aside where they appear, and the result ID of the draft's rationale:
// the kept read is the walk's synthetic Study, not the twin's Auto MPG rows. Each difference left must be a recorded product gap.
const DRAWN: Span[] = [
  { from: tag("svg"), until: hasClass("ht-figure-tools") },
  { from: value("data-chart"), until: hasClass("ht-figure-tools") },
  { from: hasClass("ht-values"), until: value("data-reading") },
];

// The box plot's conclusion ends with the sentence its own whiskers select (media/copy/lesson.ts `concl.boxTail`).
const WHISKERS = / (The upper whisker is longer: a tail of high values|The lower whisker is longer: a tail of low values|The two whiskers are of similar length)\.$/;

// The figures the rows decide, in the records that show them. Every other figure, such as the 150 points of the scatter or the
// bootstrap's 2,000 replicates at the 95% level, is compared.
const ROW_COUNT = /\d[\d,]*(?= (?:development |validation )?rows\b)/g;
const DATA_FIGURES: { where: (record: DomRecord) => boolean; figures: (text: string) => string }[] = [
  { where: (record) => record.classes.includes("ht-faint") || record.tag === "h3" || record.tag === "strong",
    figures: (text) => text.replace(ROW_COUNT, "#") },
  { where: (record) => ["data-concl-value", "data-draft-restatement", "data-here"].some((name) => record.data.includes(name)),
    figures: (text) => splitNumbers(text).skeleton },
];

// The largest errors' rows are the walk's own: each row's key and figures are left aside, and so is, in the twin's list only, a
// value its row lacks in a column after the residual. An empty cell of the build stays as it is. Every cell stays compared.
const RESIDUAL_CELL = 4;
function largestErrors(records: DomRecord[], twin: boolean): DomRecord[] {
  let table = false;
  let body = false;
  let cell = 0;
  return records.map((record) => {
    if (record.classes.includes("ht-largest")) table = true;
    else if (table && !["caption", "thead", "tbody", "tr", "th", "td", "data"].includes(record.tag)) table = body = false;
    if (record.tag === "tbody" && table) body = true;
    if (record.tag === "tr") cell = 0;
    if (record.tag === "td") cell += 1;
    if (!body || record.tag === "tbody" || record.tag === "tr") return record;
    if (record.classes.includes("ht-mono")) return { ...record, text: "(row)" };
    return { ...record, text: twin && cell > RESIDUAL_CELL && record.text === "" ? "#" : splitNumbers(record.text).skeleton };
  });
}

function comparable(records: DomRecord[], twin: boolean): DomRecord[] {
  // The bias by period names its highest and lowest group: a group's label is data, as a figure is.
  const bias = records.findIndex((record) => record.classes.includes("ht-wi-bias"));
  const section = bias < 0 ? [] : records.slice(bias, records.findIndex((record, index) => index > bias && record.data.includes("data-propose-area")));
  const labels = section.filter((record) => record.classes.includes("ht-label") || record.classes.includes("ht-lab"))
    .map((record) => record.text).filter(Boolean).sort((a, b) => b.length - a.length);
  const conclusion = section.find((record) => record.data.includes("data-concl"));
  return largestErrors(excluding(records, DRAWN), twin).map((record) => {
    let text = record === conclusion ? labels.reduce((shown, label) => shown.split(label).join("(group)"), record.text) : record.text;
    for (const { where, figures } of DATA_FIGURES) if (where(record)) text = figures(text);
    return { ...record, text: text.replace(/\(result (?:[0-9a-f]{8}|SHORT)\)/, "(result ID)").replace(WHISKERS, " (whiskers).") };
  });
}

test("the open drawer body is the twin's What if view element by element, beside the walk's own figures", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const references = path.join(__dirname, "../../../../tests/fixtures/parity/reference-en");
  const observed: Record<string, ObservedView> = {};
  for (const state of whatifViews) {
    const { elements }: { elements: DomRecord[] } = JSON.parse(fs.readFileSync(path.join(references, `${state}@whatif.json`), "utf8"));
    const reference = elements.slice(elements.findIndex((record) => record.tag === "h2"),
      elements.findIndex((record) => record.classes.includes("ht-live")));
    const read = keptState(state);
    const whatif = JSON.parse(fs.readFileSync(path.join(KEPT_READS, `${state}.whatif.out`), "utf8")).whatif;
    const page = await learnPage(t, address, read, { mount: false });
    await page.evaluate(`document.querySelector('[data-drawer="whatif"] summary').click()`);
    await until(page.evaluate, `window.posted.some(message => message.type === 'load' && message.view === 'whatif')`);
    await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: read.write_sequence, model: whatif }]);
    await until(page.evaluate, `document.querySelector('[data-drawer="whatif"] [data-residuals]')`);
    const drawn: DomRecord[] = await page.evaluate(project('[data-drawer="whatif"]'));
    const body = drawn.slice(drawn.findIndex((record) => record.tag === "h2"));
    observed[state] = observeT29Differences("now", comparable(body, false), comparable(reference, true));
    // The largest errors name the row, its observed and predicted values and its residual, then the columns the model used.
    const linear = whatif.models.find((model: { configuration: string }) => model.configuration === "linear");
    const headings = (records: DomRecord[]) => {
      const table = records.slice(records.findIndex((record) => record.classes.includes("ht-largest")));
      return table.slice(0, table.findIndex((record) => record.tag === "tbody")).filter((record) => record.tag === "th").map((record) => record.text);
    };
    assert.deepEqual(headings(body), headings(reference), state);
    assert.equal(body.filter((record) => record.tag === "td" && record.classes.includes("ht-mono")).length, linear.largest.length);
  }
  assertWhatifDifferences(observed);
});
