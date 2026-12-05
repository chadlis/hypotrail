// The final walk of Parity v1 (spec 6.5, T41): "both walks green; the DOM check green on every screen and state; no unsigned row in
// the parity table". The sealed screens are compared record by record in journey-now, journey-path and journey-drawers; this file
// draws every kept read of the walk once more, and closes the walk on the final scope: no region left out of the strict comparison
// and no provisional product gap. While the owner has not decided a provisional set, its last test fails and names each set.
import { test } from "node:test";
import assert from "node:assert/strict";
import { startChrome } from "./chrome";
import { STATES } from "./journey-learn";
import { assertT29FinalScope } from "./parity-t29-accepted";
import { keptState, renderState } from "./parity-harness";

// The blocks of the page in the old order (spec 5.1). "To handle" and "Since your last visit" are drawn only when they hold something.
const ORDER = ["header", "progress", "todo", "since", "now", "path", "tools"];
const ALWAYS = ["header", "progress", "now", "path", "tools"];

test("every kept read of the walk draws its blocks in the old order through the real host and document", async (t) => {
  assert.equal(STATES.length, 18);
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the final walk.");
  for (const state of STATES) {
    const blocks: string[] = (await renderState(t, address, keptState(state))).flatMap((record) => record.values["data-block"] ?? []);
    const drawn: string[] = blocks.filter((block) => ORDER.includes(block));
    assert.deepEqual(drawn, ORDER.filter((block) => drawn.includes(block)), `${state}: ${drawn.join(", ")}`);
    assert.deepEqual(ALWAYS.filter((block) => !drawn.includes(block)), [], state);
    assert.equal(new Set(drawn).size, drawn.length, state);
  }
});

test("the final walk has no region left out of the strict comparison and no provisional product gap", () => {
  assertT29FinalScope();
});
