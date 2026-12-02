import { test } from "node:test";
import assert from "node:assert/strict";
import { activate } from "../src/extension";
import { startChrome } from "./chrome";
import { livePage, until } from "./journey-live";
import { keptState } from "./parity-harness";
import { keptObject, panelOf, runCommand, success, workspace } from "./panel-harness";
import { recorder } from "./recorder";

test("the Study panel reads the counted Data preview through the host", async (t) => {
  const [study] = workspace(t, ["study-mpg"]);
  activate({ subscriptions: [] } as never);
  const journey = keptState("01-discover_data");
  const calls = recorder(t, success(keptObject("status-success")), success(journey), success({
    ok: true, write_sequence: journey.write_sequence, schema_version: "journey/1",
    target: { column: "mpg" }, development: { rows: 6 },
    columns: [{name: "mpg", description: "Fuel efficiency", n_missing: null}, {name: "weight", n_missing: null}],
    sample: { columns: ["mpg", "weight", "unlisted"], result_id: `exploration-${"a".repeat(64)}`,
      items: [{ row_key: "dev-1", values: {mpg: 24, weight: 1800, unlisted: "do-not-draw"} }] },
  }));
  await runCommand();
  const panel = panelOf();
  const address = await startChrome(t);
  assert.ok(address);
  const page = await livePage(t, address, panel, panel.documents[0], 420, 700);
  panel.send({ v: 2, type: "load", view: "data" });
  await until(page.evaluate, `document.querySelector('.sc-sample tbody tr')`);
  assert.ok(calls.some(({args}) => args.includes(`--study=${study}`) && args.includes("--part=data")));
  assert.match(await page.evaluate(`document.querySelector('.sc-sample tbody').textContent`), /dev-1.*24.*1800/);
  assert.doesNotMatch(await page.evaluate(`document.querySelector('.sc-sample').textContent`), /do-not-draw|unlisted/);
});
