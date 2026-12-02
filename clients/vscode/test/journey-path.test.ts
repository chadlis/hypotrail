import { test } from "node:test";
import assert from "node:assert/strict";
import { startChrome } from "./chrome";
import { keptState } from "./parity-harness";
import { learnPage } from "./journey-learn";
import { until } from "./journey-live";

test("the path groups the steps and shows the recorded Decision level in its review fold", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = structuredClone(keptState("04-split-pause"));
  const row = study.steps.list.find((step: any) => step.step === "prediction_time");
  const card = study.cards.steps.find((step: any) => step.step === "prediction_time");
  row.decision = { ...row.decision, decision_id: "prediction", level: "relayed" };
  card.decision = { ...card.decision, decision_id: "prediction" };
  study.path_records = {
    decisions: { prediction: { level: "relayed", words: "Before fuel use is measured.\nI adopt this.", basis: "restated" } },
    results: {},
  };
  const page = await learnPage(t, address, study, { mount: false });
  assert.equal(await page.evaluate(`document.querySelectorAll('[data-block="path"] [data-phase]').length`), 4);
  assert.equal(await page.evaluate(`document.querySelectorAll('[data-block="path"] [data-step]').length`), 14);
  const step = `document.querySelector('[data-anchor="path:prediction_time"]')`;
  assert.equal(await page.evaluate(`${step}.querySelector('[data-decision-level]').textContent`), "relayed");
  await page.evaluate(`${step}.querySelector('summary').click()`);
  await until(page.evaluate, `${step}.querySelector('[data-user-words]')`);
  assert.equal(await page.evaluate(`${step}.querySelector('[data-user-words]').textContent`), "Before fuel use is measured.\nI adopt this.");
  assert.equal(await page.evaluate(`${step}.querySelector('[data-basis]').textContent`), "in your words, restated");
});

test("the pending Variants Decision can be reviewed where it appears in the Path", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = structuredClone(keptState("12-model_variant-pause"));
  const row = study.steps.list.find((step: any) => step.step === "model_variant");
  row.decision = { decision_id: "variants", option_id: "keep", level: "relayed" };
  study.path_records = {
    decisions: { variants: { words: "I would keep the current models.", basis: "restated" } },
    results: {},
  };
  const page = await learnPage(t, address, study, { mount: false });
  const step = `document.querySelector('[data-anchor="path:model_variant"]')`;
  await page.evaluate(`${step}.querySelector('summary').click()`);
  await until(page.evaluate, `${step}.querySelector('[data-user-words]')`);
  assert.equal(await page.evaluate(`${step}.querySelector('[data-user-words]').textContent`), "I would keep the current models.");
});
