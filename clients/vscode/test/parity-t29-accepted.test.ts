import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { assertT29AcceptedDifferences, observeT29Differences, type ObservedView } from "./parity-t29-accepted";
import { type DomRecord } from "./parity-harness";

const empty = { differences: [] };
const baseline = JSON.parse(readFileSync(join(__dirname, "..", "..", "..", "..", "docs", "parity", "t29-accepted-differences.json"), "utf8"))
  .scopes.now as Record<string, ObservedView>;
const record = (tag: string, text: string, values: Record<string, string> = {}): DomRecord =>
  ({ tag, text, values, classes: [], data: Object.keys(values) });

test("the approved list rejects a planted difference on a previously matching view", () => {
  const build = [record("p", "One more difference.", { "data-anchor": "now" })];
  const reference = [record("p", "One sentence.", { "data-anchor": "now" })];
  const planted = observeT29Differences("now", build, reference);
  assert.deepEqual(planted.differences, [
    { check: "text", index: 0, anchor: "now", build: "One more difference.", reference: "One sentence." },
  ]);
  assertT29AcceptedDifferences("now", baseline);
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, "02-prediction_time review": planted }));
});

test("the approved list still rejects a changed or removed exact difference", () => {
  const key = "01-discover_data current";
  const original = baseline[key];
  const [first, ...rest] = original.differences;
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, [key]: empty }));
  const changed = { ...original, differences: [{ ...first, build: "401" }, ...rest] };
  assert.throws(() => assertT29AcceptedDifferences("now", { ...baseline, [key]: changed }));
});

test("a later mismatch changes the lock even after the same structural error", () => {
  const reference = [record("span", ""), record("p", "The established sentence.")];
  const build = [record("div", ""), reference[1]];
  const planted = [build[0], record("p", "A planted later mismatch.")];
  const before = observeT29Differences("now", build, reference);
  const after = observeT29Differences("now", planted, reference);
  assert.deepEqual(before.differences, after.differences);
  assert.notDeepEqual(before.projection, after.projection);
});

test("the document comparison stops at Path", () => {
  const before = record("p", "Before.");
  const path = record("section", "", { "data-block": "path" });
  const reference = [before, path, record("p", "Later.")];
  const build = [before, path, record("p", "Different later.")];
  assert.deepEqual(observeT29Differences("document", build, reference), empty);
});

test("the document comparison rejects an extra record immediately before Path", () => {
  const before = record("p", "Before.");
  const extra = record("p", "An unlisted entry.");
  const path = record("section", "", { "data-block": "path" });
  const observed = observeT29Differences("document", [before, extra, path], [before, path]);
  assert.deepEqual(observed.differences, [
    { check: "structure", index: 1, anchor: null, build: "p", reference: "(none)" },
  ]);
});
