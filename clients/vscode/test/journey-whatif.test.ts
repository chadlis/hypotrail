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
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-experiment]').textContent`), /Computed from saved predictions/);
  const count = await page.evaluate("window.posted.length");
  assert.match(await page.evaluate(`${drawer}.querySelector('[data-replay-summary]').textContent`), /0\.00/);
  await page.evaluate(`${drawer}.querySelector('input[value="1"]').click()`);
  await until(page.evaluate, `${drawer}.querySelector('[data-replay-summary]').textContent.includes("1.00")`);
  assert.equal(await page.evaluate("window.posted.length"), count);
});
