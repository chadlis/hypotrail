import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import { CHROME, startChrome } from "./chrome";
import { BLOCKS, SCREENS, compare, keptState, region, renderScreen, renderState, twin } from "./parity-harness";

// Header parity is exercised with the real kept reads on the current and review captures.
test("the header matches the English twin on all 18 kept reads", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The Journey DOM check requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the header's DOM check.");
  for (const screen of SCREENS) {
    const reference = twin(screen.id);
    for (const view of ["current", "review"] as const) {
      const build = region(await renderScreen(t, address, screen, view, keptState), BLOCKS.header);
      const expected = region(reference[view], BLOCKS.header);
      assert.ok(expected.length > 20, `${screen.id} ${view}`);
      assert.deepEqual(compare(build, expected), [], `${screen.id} ${view}`);
    }
  }
  // The old engine leaves Now on Train EDA while Models runs (T01 states 10 and 11).
  const runningModels = await renderState(t, address, keptState("11-models-run"));
  assert.deepEqual(compare(region(runningModels, BLOCKS.header), region(twin("09-train_eda").current, BLOCKS.header)), [], "11-models-run");
});
