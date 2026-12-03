import { test } from "node:test";
import assert from "node:assert/strict";
import { activate } from "../src/extension";
import { hasChrome, startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { keptState } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

test("the Journey panel warns when automatic Decisions still need review", async (t) => {
  if (!hasChrome(t, "Automatic Journey warning")) return;
  workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const warning = "Automatic study: not defensible until reviewed.";
  const study = { ...keptState("14-model_choice-pause"), automation: {
    mode: "until_final_test", to_review: [{ step: "success_criterion", decision_id: "proxy-criterion" }], message: warning,
  } };
  recorder(t, success(keptObject("status-success")), success(study));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  await until(page.evaluate, `document.querySelector('[data-block="progress"]')`);
  assert.equal(await page.evaluate(`document.querySelector('[data-block="header"] [role="status"][data-automation-review]')?.textContent`), warning);
  assert.equal(await page.evaluate(`document.querySelector('main [data-automation-review], main [data-block="automation-review"]') === null`), true);
  page.stop();
});
