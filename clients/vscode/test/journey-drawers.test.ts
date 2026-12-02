import { test } from "node:test";
import assert from "node:assert/strict";
import { startChrome } from "./chrome";
import { keptState } from "./parity-harness";
import { learnPage } from "./journey-learn";
import { until } from "./journey-live";

test("the end uses the recorded conclusion and cited aggregate cells, with read-only deliverables", async (t) => {
  const address = await startChrome(t);
  assert.ok(address);
  const study = structuredClone(keptState("18-done"));
  study.claims = {
    conclusion: { text: "The study supports a limited use.", status: "exploratory" },
    metric: "mae", unit: "mpg",
    criterion: {
      development: { status: "met", bound: { text: "4.00", value: 4, minimum: 0.2, reference: 5,
        path: "tabular.models.control.mae", record_id: "development-cmp" } },
      final: { status: "not_met", bound: null },
    },
    configurations: [{
      configuration: "linear", chosen: true,
      development: { text: "3.69 [2.78 ; 4.12]", record_id: "development-cmp", path: "tabular.models.candidate.mae", value: 3.69 },
      final: null,
    }],
  };
  study.criterion_revision = { note: "criterion revised after the final test was opened", status: "exploratory", criterion: "20% less error" };
  study.deliverables = [{
    name: "lesson", status: "stale", completed_sequence: 4, files: [{ name: "lesson.html", sha256: "a".repeat(64) }],
  }];
  study.after = { text: "What comes next: the handoff pack collects your decisions, the cited results and the limits for a reviewer." };
  const page = await learnPage(t, address, study, { mount: false });
  assert.match(await page.evaluate(`document.querySelector('[data-block="now"]')?.textContent ?? ""`), /What the study can claim/);
  assert.equal(await page.evaluate(`document.querySelector('[data-conclusion-words]').textContent`), "The study supports a limited use.");
  assert.equal(await page.evaluate(`document.querySelector('[data-claim-status]').textContent`), "exploratory");
  assert.match(await page.evaluate(`document.querySelector('[data-block="now"] table').textContent`), /criterion revised after the final test was opened/);
  assert.ok(await page.evaluate(`document.querySelector('[data-result-id="development-cmp"]')`));
  assert.match(await page.evaluate(`document.querySelector('[data-block="now"] table caption').textContent`), /MAE.*mpg/);
  assert.match(await page.evaluate(`document.querySelector('[data-chosen-configuration] th').textContent`), /linear.*[Cc]hosen/);
  assert.match(await page.evaluate(`document.querySelector('[data-claim-criterion]').textContent`), /met.*4\.00.*not met/i);
  assert.doesNotMatch(await page.evaluate(`document.querySelector('[data-block="now"]').textContent`), /Azure ML/);
  const drawer = `document.querySelector('[data-drawer="deliverables"]')`;
  await page.evaluate(`${drawer}.querySelector('summary').click()`);
  await until(page.evaluate, `${drawer}.textContent.includes("lesson.html")`);
  assert.equal(await page.evaluate(`${drawer}.querySelectorAll('button, a').length`), 0);
});
