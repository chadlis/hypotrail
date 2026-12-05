// T34: the path (C-4). Each review view of the twin opens one step of the path; the build's path has the twin's rows on
// those 14 views, and the opened step shows its review form, with the step's Decision history as the twin draws it.
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import { startChrome } from "./chrome";
import { BLOCKS, SCREENS, keptState, label, region, renderScreen, twin, type DomRecord, type JourneyState } from "./parity-harness";
import { assertT29AcceptedDifferences, observeT29ScopedDifferences, t29PreOpeningViews, t29ReplayLoader, type ObservedView } from "./parity-t29-accepted";
import { pageModel } from "../src/journey/models/page";
import { openStudyRoute } from "../src/panel";
import { livePage, until } from "./journey-live";
import { keptObject, panelOf, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

// The twin's words for how an answer reached the study, after its basis.
const CHANNELS: Record<string, string> = { chat_choice: " chosen as an option in the chat", chat_relayed: " in the chat" };
// The twin's history value of each decided step whose value does not depend on the rows (the conclusion quotes them).
const VALUES: Record<string, string> = {
  prediction_time: "When technical characteristics are fixed, before measuring fuel efficiency",
  feature_availability: "5 available · 1 uncertain, left out (acceleration) · 0 excluded",
  split: "Cross-validation in 5 folds: every row is predicted once by a model that did not see it",
  error_metric: "The mean absolute error (MAE)",
  success_criterion: "Adopt only if the validation error is at least 10% below the reference (predict the mean)",
  preprocessing: "No indicator column of missing values, no capping, log scale for horsepower",
  model_variant: "Compare with the penalty tuned by nested cross-validation and an Explainable Boosting Machine",
  model_choice: "Adopt the linear model",
  final_test: "Open the final test once for the linear model",
};

async function studyPage(t: TestContext, address: string, state: JourneyState) {
  const [study] = workspace(t, ["auto_mpg"]);
  recorder(t, success(keptObject("status-success")), success(state));
  await openStudyRoute({ study });
  await settle();
  const panel = panelOf();
  const page = await livePage(t, address, panel, panel.documents[0], 800, 850);
  // The loading skeleton also holds a "path" section, busy until the snapshot is drawn.
  await until(page.evaluate, `document.querySelector('[data-block="path"]:not([aria-busy])')`);
  return page;
}

// The path's rows: the ledger, the moments and each step's line, without the body of an opened review form.
function rows(records: DomRecord[]): string[] {
  const kept: string[] = [];
  let body = false;
  for (const record of region(records, BLOCKS.path)) {
    if (record.classes.includes("sc-st") || record.classes.includes("sc-phl")) body = false;
    if (record.classes.includes("sc-rv")) body = true;
    if (!body) kept.push(label(record));
  }
  return kept;
}

test("on the review view of each of the 14 steps, the path has the twin's rows and the step opens its review form", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const screens = SCREENS.filter(({ id }) => id !== "15-done");
  assert.equal(screens.length, 14);
  for (const screen of screens) {
    const build = await renderScreen(t, address, screen, "review", keptState);
    const reference = twin(screen.id).review;
    assert.deepEqual(rows(build), rows(reference), screen.id);
    const path = region(build, BLOCKS.path);
    const opened = path.findIndex((record) => record.values["data-anchor"] === `path:${screen.step}`);
    assert.ok(opened >= 0, screen.id);
    const form = path.slice(opened + 1).findIndex((record) => record.classes.includes("sc-rv"));
    const next = path.slice(opened + 1).findIndex((record) => record.classes.includes("sc-st") || record.classes.includes("sc-phl"));
    assert.ok(form >= 0 && (next < 0 || form < next), `${screen.id}: the step's review form is open`);
  }
});

test("on each sealed review view, the Path region with its opened review form is the twin's but for the recorded product gaps", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const views: Record<string, ObservedView> = {};
  for (const screen of SCREENS) {
    const key = `${screen.id} review`;
    if (!t29PreOpeningViews.path.includes(key)) continue;
    const build = region(await renderScreen(t, address, screen, "review", t29ReplayLoader("path", key)), BLOCKS.path);
    views[key] = observeT29ScopedDifferences("path", key, build, region(twin(screen.id).review, BLOCKS.path));
  }
  assert.equal(Object.keys(views).length, 12);
  assertT29AcceptedDifferences("path", views);
});

test("every decided step of the done study shows the twin's Decision history: value, words, basis, channel, and no signature", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const done = keptState("18-done");
  const decided = Object.entries(done.path_records).filter(([, records]: [string, any]) => records.history.length)
    .map(([step]) => step);
  assert.deepEqual(Object.keys(VALUES).filter((step) => !decided.includes(step)), []);
  const page = await studyPage(t, address, done);
  for (const step of decided) {
    const line = `document.querySelector('[data-anchor="path:${step}"]')`;
    await page.evaluate(`${line}.querySelector('summary').click()`);
    await until(page.evaluate, `${line}.querySelector('[data-step-history]')`);
    const [latest] = done.path_records[step].history;
    const text = (selector: string) => page.evaluate(`${line}.querySelector('${selector}')?.textContent ?? null`);
    if (step in VALUES) assert.equal(await text("[data-value-raw]"), VALUES[step], step);
    assert.equal(await text("[data-quoted]"), latest.words, step);
    assert.equal(await text("[data-basis]"), latest.basis, step);
    assert.equal(await text("[data-channel]"), CHANNELS[latest.channel], step);
    assert.equal(await text("[data-not-authenticated]"), "Recorded words, not an authenticated signature.", step);
  }
});

test("each decided step reads its own recorded words, though the kept read replaces the record IDs", () => {
  const read = keptState("18-done");
  const steps = pageModel.toPageModel(read, { stage: "v3" }).path.phases.flatMap((phase: any) => phase.steps);
  const words = Object.fromEntries(steps.filter((line: any) => line.history.length).map((line: any) => [line.id, line.history[0].words]));
  assert.equal(words.error_metric, "I adopt this decision");
  assert.equal(words.model_choice, "Yes, I adopt the linear model, because it is the simplest within one standard error of the best.");
  assert.equal(words.conclusion, "Yes, I adopt the linear model, because the criterion fixed in advance is met on the final test, with its limits.");
  // A Continue records no answer to a question, so the Data step has no history.
  assert.equal(words.discover_data, undefined);
});

test("while Models runs without a pause, the path marks the Exploration current and Models to come, as the core's cards place them", () => {
  const read = keptState("10-train_eda-read");
  const steps = pageModel.toPageModel(read, { stage: "v3" }).path.phases.flatMap((phase: any) => phase.steps);
  // The companion's path (lib/models/page.js stepLine) marks current the step its next action names, here the Exploration.
  assert.deepEqual(steps.filter((line: any) => ["train_eda", "models"].includes(line.id)).map((line: any) => [line.id, line.state]),
    [["train_eda", "current"], ["models", "later"]]);
  const places: Record<string, string> = { current: "current", upcoming: "later" };
  for (const card of read.cards.steps) {
    const line = steps.find((each: any) => each.id === card.step);
    if (card.state in places) assert.equal(line.state, places[card.state], card.step);
  }
});

test("a delegated step and a held condition are marked on their path line and shown in its review form", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = structuredClone(keptState("06-success_criterion-pause"));
  const row = (step: string) => study.steps.list.find((each: any) => each.step === step);
  row("prediction_time").decision.basis = "delegated";
  row("error_metric").holds = [{ declared_deviation_id: "condition-0", text: "Keep the original reporting cutoff." }];
  const page = await studyPage(t, address, study);
  assert.equal(await page.evaluate(`document.querySelectorAll('[data-block="path"]').length`), 1);
  const badge = (step: string) => page.evaluate(`document.querySelector('[data-anchor="path:${step}"] summary [data-badge]')?.textContent ?? null`);
  assert.equal(await badge("prediction_time"), "delegated");
  assert.equal(await badge("error_metric"), "on hold");
  const line = `document.querySelector('[data-anchor="path:error_metric"]')`;
  await page.evaluate(`${line}.querySelector('summary').click()`);
  await until(page.evaluate, `${line}.querySelector('[data-condition] blockquote')`);
  assert.deepEqual(await page.evaluate(`[...${line}.querySelectorAll('[data-condition] span, [data-condition] blockquote')].map((node) => node.textContent)`),
    ["your condition on hold", "Keep the original reporting cutoff."]);
});

test("a criterion revision stays before the path, where the page drew it before the path joined", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = structuredClone(keptState("18-done"));
  study.criterion_revision = { note: "criterion revised after the final test was opened", status: "exploratory" };
  const page = await studyPage(t, address, study);
  await until(page.evaluate, `document.querySelector('table[data-block="criterion-revision"]')`);
  assert.deepEqual(await page.evaluate(`Array.from(document.querySelectorAll('main > [data-block]'), (node) => node.getAttribute('data-block'))
    .filter((block) => ['criterion-revision', 'path'].includes(block))`), ["criterion-revision", "path"]);
});
