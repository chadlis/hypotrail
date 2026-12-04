// T34: the path (C-4). Each review view of the twin opens one step of the path; the build's path has the twin's rows on
// those 14 views, and the opened step shows its review form. Every decided step shows its Decision level (G-3).
import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";
import { startChrome } from "./chrome";
import { BLOCKS, SCREENS, keptState, label, region, renderScreen, twin, type DomRecord, type JourneyState } from "./parity-harness";
import { pageModel } from "../src/journey/models/page";
import { openStudyRoute } from "../src/panel";
import { livePage, until } from "./journey-live";
import { keptObject, panelOf, settle, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

const LEVELS: Record<string, string> = {
  chat_choice: "picked in the chat, relayed by the guide · not authenticated",
  chat_relayed: "typed in the chat, relayed by the guide · not authenticated",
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

test("every decided step of the done study shows its Decision level, basis and words in its review form", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const done = keptState("18-done");
  const decided = done.steps.list.filter((row: any) => row.decision?.level).map((row: any) => row.step);
  assert.ok(decided.length >= 10, decided.join());
  const page = await studyPage(t, address, done);
  for (const step of decided) {
    const line = `document.querySelector('[data-anchor="path:${step}"]')`;
    await page.evaluate(`${line}.querySelector('summary').click()`);
    await until(page.evaluate, `${line}.querySelector('[data-decision-level]')`);
    const records = done.path_records[step].decision;
    assert.equal(await page.evaluate(`${line}.querySelector('[data-decision-level]').textContent`), LEVELS[records.channel], step);
    assert.equal(await page.evaluate(`${line}.querySelector('[data-user-words]').textContent`), records.words, step);
    const basis = await page.evaluate(`${line}.querySelector('[data-basis]')?.getAttribute('data-basis') ?? null`);
    assert.equal(basis, records.basis, step);
  }
});

test("each decided step reads its own recorded words, though the kept read replaces the record IDs", () => {
  const read = keptState("14-model_choice-pause");
  const steps = pageModel.toPageModel(read, { stage: "v3" }).path.phases.flatMap((phase: any) => phase.steps);
  const words = Object.fromEntries(steps.filter((line: any) => line.decision).map((line: any) => [line.id, line.decision.words]));
  assert.equal(words.discover_data, "Let's continue");
  assert.equal(words.error_metric, "I adopt this decision");
});

test("while Models runs without a pause and Now stays on the Exploration, the path keeps Models to come", () => {
  const steps = pageModel.toPageModel(keptState("10-train_eda-read"), { stage: "v3" }).path.phases.flatMap((phase: any) => phase.steps);
  assert.deepEqual(steps.filter((line: any) => ["train_eda", "models"].includes(line.id)).map((line: any) => [line.id, line.state]),
    [["train_eda", "done"], ["models", "later"]]);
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
