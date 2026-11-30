import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import { CHROME, startChrome } from "./chrome";
import {
  BLOCKS, CHARTS, SCREENS, compare, renderScreen, excluding, keptState, region, renderState, splitNumbers, syntheticState, tableRows, twin,
  type DomRecord,
} from "./parity-harness";

const node = (tag: string, text = "", values: Record<string, string> = {}, classes: string[] = []): DomRecord => ({
  tag, classes, data: Object.keys(values).sort(), values, text,
});

test("the fifteen screens name their states and every state and twin loads", () => {
  assert.equal(SCREENS.length, 15);
  assert.deepEqual(SCREENS[3], { id: "04-split", step: "split", state: "04-split-pause", review: "05-error_metric-pause", navigate: false });
  assert.deepEqual(SCREENS[9], { id: "10-models", step: "models", state: "12-model_variant-pause", review: null, navigate: true });
  assert.deepEqual(SCREENS[14], { id: "15-done", step: "done", state: "18-done", review: null, navigate: false });
  assert.deepEqual(SCREENS.filter((screen) => screen.navigate).map((screen) => screen.id), ["10-models"]);
  for (const screen of SCREENS) {
    const reference = twin(screen.id);
    assert.ok(reference.current.length > 0 && reference.review.length > 0 && reference.chat.length > 0, screen.id);
    assert.equal(syntheticState(screen.state).schema_version, "journey/1", screen.state);
  }
  assert.throws(() => keptState("04-split-pause"), /No kept read .*04-split-pause.*T19b/);
  assert.throws(() => twin("../package"), /Unknown screen/);
});

test("numbers split from their text keep the displayed precision", () => {
  assert.deepEqual(splitNumbers("MAE 3.69 mpg, -0.15, 56.6% of 1,234 rows (318)"), {
    skeleton: "MAE # mpg, #, # of # rows (#)", numbers: ["3.69", "-0.15", "56.6%", "1,234", "318"],
  });
  assert.deepEqual(splitNumbers("Step 4/14 · Q1"), { skeleton: "Step #/# · Q#", numbers: ["4", "14", "1"] });
  assert.deepEqual(splitNumbers("No figure"), { skeleton: "No figure", numbers: [] });
});

test("the three checks report structure, text and number differences in that order", () => {
  const reference = [node("section", "", { "data-anchor": "now" }), node("p", "Error 3.69 mpg"), node("p", "Next: the split")];
  assert.deepEqual(compare(reference, reference), []);
  assert.deepEqual(compare([reference[0], node("p", "Error 3.70 mpg"), node("p", "Next: a split")], reference), [
    { check: "number", index: 1, anchor: "now", reference: "3.69", build: "3.70" },
    { check: "text", index: 2, anchor: "now", reference: "Next: the split", build: "Next: a split" },
  ]);
  assert.deepEqual(compare([reference[0], node("p", "Error 3.69 mpg", {}, ["x"]), reference[2]], reference), [
    { check: "structure", index: 1, anchor: "now", reference: "p", build: "p.x" },
  ]);
  assert.deepEqual(compare(reference.slice(0, 2), reference), [
    { check: "structure", index: 2, anchor: "now", reference: "p", build: "(none)" },
  ]);
  assert.deepEqual(compare([reference[0], node("p", "Error 3.69")], [reference[0], node("p", "Error 3.69 mpg")]), [
    { check: "text", index: 1, anchor: "now", reference: "Error 3.69 mpg", build: "Error 3.69" },
  ]);
});

test("an exception names a row of the parity table, an anchor, the reference figure and a bounded tolerance", () => {
  assert.ok(tableRows().includes("G-1"));
  const anchor = "path:model_choice";
  const reference = [node("li", "", { "data-anchor": anchor }), node("span", "EBM 3.40 mpg, linear 3.69 mpg, 56.6%")];
  const ebm = { row: "G-1", anchor, check: "number" as const, reference: "3.40", tolerance: 0.15 };
  assert.deepEqual(compare([reference[0], node("span", "EBM 3.52 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [ebm] }), []);
  // The exception names one figure: the linear model's figure under the same anchor stays checked.
  assert.deepEqual(compare([reference[0], node("span", "EBM 3.40 mpg, linear 3.70 mpg, 56.6%")], reference, { exceptions: [ebm] }), [
    { check: "number", index: 1, anchor, reference: "3.69", build: "3.70" },
  ]);
  assert.equal(compare([reference[0], node("span", "EBM 3.56 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [ebm] }).length, 1);
  assert.equal(compare([reference[0], node("span", "EBM 3.5 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [ebm] }).length, 1);
  assert.equal(compare([reference[0], node("span", "EBM 3.52 mpg, linear 3.69 mpg, 56.6%")], reference, { exceptions: [{ ...ebm, anchor: "now" }] }).length, 1);
  const percent = { ...ebm, reference: "56.6%" };
  assert.equal(compare([reference[0], node("span", "EBM 3.40 mpg, linear 3.69 mpg, 56.7%")], reference, { exceptions: [percent] }).length, 1);
  const text = { row: "G-1", anchor, check: "text" as const, reference: "EBM 3.40 mpg, linear 3.69 mpg, 56.6%" };
  assert.deepEqual(compare([reference[0], node("span", "EBM 3.40 mpg")], reference, { exceptions: [text] }), []);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...ebm, tolerance: 0.2 }] }), /at most 0.15/);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...text, tolerance: 0.1 }] }), /at most 0.15/);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...text, check: "structure" } as never] }), /not an exception/);
  assert.throws(() => compare(reference, reference, { exceptions: [{ ...text, row: "G-99" }] }), /G-99 is not a row/);
});

test("regions and chart spans are cut the same way on the twin's flat element list", () => {
  const { current } = twin("04-split");
  const header = region(current, BLOCKS.header);
  assert.equal(header[0].values["data-block"], "header");
  assert.ok(header.some((record) => record.values["data-block"] === "progress"));
  assert.ok(!header.some((record) => record.tag === "main"));
  const now = region(current, BLOCKS.now);
  assert.equal(now[0].values["data-anchor"], "now");
  assert.ok(!now.some((record) => record.values["data-block"] === "path"));
  assert.ok(now.some((record) => record.values["data-chart"] === "folds"));
  const withoutCharts = excluding(now, [CHARTS]);
  assert.ok(!withoutCharts.some((record) => record.values["data-chart"] !== undefined));
  assert.ok(!withoutCharts.some((record) => record.classes.includes("sc-svg") && !record.classes.includes("sc-pic")));
  assert.ok(withoutCharts.some((record) => record.classes.includes("sc-pic")));
  assert.ok(withoutCharts.some((record) => record.data.includes("data-reading")));
  assert.equal(region(current, BLOCKS.path)[0].values["data-block"], "path");
  assert.equal(region(current, BLOCKS.tools).at(-1), current.at(-1));
  assert.deepEqual(region(current, BLOCKS.todo), []);
});

test("a synthetic state renders through the real host and document and is compared with its twin", async (t) => {
  assert.ok(fs.existsSync(CHROME), "The parity harness requires Chromium.");
  const address = await startChrome(t);
  assert.ok(address, "Chromium must start for the parity harness.");
  const screen = SCREENS[3];
  const build = await renderState(t, address, syntheticState(screen.state));
  const reference = twin(screen.id).current;
  // T27 draws the sticky region: it matches the twin's, and the first difference comes after it, inside `main`.
  assert.deepEqual(compare(region(build, BLOCKS.header), region(reference, BLOCKS.header)), []);
  const [first] = compare(build, reference);
  const main = reference.findIndex((record) => record.tag === "main");
  assert.equal(first.check, "structure");
  assert.ok(first.index > main, JSON.stringify(first));
  const review = await renderScreen(t, address, screen, "review", syntheticState);
  assert.deepEqual(compare(region(review, BLOCKS.header), region(twin(screen.id).review, BLOCKS.header)), []);
  await assert.rejects(renderScreen(t, address, screen, "current"), /No kept read/);
});
