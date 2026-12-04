import { test } from "node:test";
import assert from "node:assert/strict";
import { activate } from "../src/extension";
import { startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { keptState } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

test("the live charts request the current aggregate Evidence and bind its registered target summary", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const state = structuredClone(keptState("10-train_eda-read"));
  const card = state.cards.steps.find((step: any) => step.step === "train_eda");
  const summary = card.questions.find((question: any) => question.id === "explore.target");
  const id = "exploration-target-summary";
  summary.result_id = id;
  const reply = { ok: true, schema_version: "journey/1", write_sequence: state.write_sequence, values: {
    byId: {
      [id]: { analysis: "target_summary", partition: "dev", values: { min: 4, q25: 8, median: 10, q75: 12, max: 20, n: 6, unit: "mpg" } },
      "unrelated-comparison": { metadata: "do-not-forward-the-unrelated-comparison" },
    },
    bySlot: { "eda.target_summary": id, "final_test.evaluation": "unrelated-comparison" },
  } };
  const calls = recorder(t, success(keptObject("status-success")), success(state), success(reply));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 500, 900);
  // The summary first draws the read's chart data, then the registered values once the Evidence is read.
  const summaryText = `(document.querySelector('[data-target-summary="${id}"]')?.textContent ?? "")`;
  await until(page.evaluate, `${summaryText}.includes("median 10")`);
  assert.equal(calls.filter(({args}) => args.includes(`--study=${study}`) && args.includes("--part=evidence")).length, 1);
  assert.equal(JSON.stringify(panel.updates).includes("do-not-forward-the-unrelated-comparison"), false);
  assert.match(await page.evaluate(summaryText), /· 6 rows$/);
});
