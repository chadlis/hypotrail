import { test } from "node:test";
import assert from "node:assert/strict";
import { startChrome } from "./chrome";
import { keptState } from "./parity-harness";
import { learnPage } from "./journey-learn";
import { until } from "./journey-live";

test("the What if drawer reads once and changing models redraws saved predictions locally", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = keptState("12-model_variant-pause");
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
  await page.deliver([{ v: 2, type: "view_data", view: "whatif", revision: study.write_sequence, model: {
    partition: "dev", unit: "mpg", observed: [2, 4], models: [
      { configuration: "mean_baseline", predicted: [3, 3] },
      { configuration: "linear", predicted: [2, 4], comparison: {
        id: "comparison-linear", level: 0.95, mae: {point: 0, low: 0, high: 0.5},
        difference: {point: -1, low: -1, high: -0.5},
      }, by_feature: [{column: "weight", groups: [{value: "1800", n: 2, mean_residual: 0, mae: 0}]}] },
    ],
  } }]);
  await until(page.evaluate, `${drawer}?.querySelector('[data-paired-mae]')`);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-paired-mae]').textContent`), /Paired difference of MAE/);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-grouped-residuals]').textContent`), /weight.*1800/);
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), false);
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
  const count = await page.evaluate("window.posted.length");
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-replay-summary]').textContent`), /0\.00/);
  await page.evaluate(`${drawer}.querySelector('input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-replay-summary]').textContent.includes("1.00")`);
  assert.equal(await page.evaluate("window.posted.length"), count);
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-grouped-residuals]').textContent`), /1750/);
  assert.equal(await page.evaluate(`${drawer}.textContent.includes("Ask the agent to propose this model")`), false);
});
